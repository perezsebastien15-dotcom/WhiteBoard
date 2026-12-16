"""WhiteBoard : un joueur dessine sur son téléphone, la TV montre le dessin en direct,
la table devine à voix haute. Une salle par TV (code de 4 caractères dans le QR)."""
import base64
import io
import json
import os
import random
import re
import socket
import string
import threading
import time
import uuid
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen

import qrcode
from flask import Flask, redirect, render_template, request, url_for
from flask_socketio import SocketIO, emit, join_room

PORT = 5011
DUREE = 60                      # secondes pour faire deviner, par défaut
DUREES = (0, 30, 45, 60, 90, 120, 180)   # choix du lobby TV ; 0 = sans chrono
LARGEUR, HAUTEUR = 1600, 900    # tableau logique 16:9, celui de la TV
COULEURS = ["#111111", "#e53935", "#fb8c00", "#fdd835", "#43a047", "#1e88e5", "#8e24aa", "#ec407a"]
GOMME = "#ffffff"
NB_CARTES = 3
POINTS_MAX_LOT = 200
POINTS_TROUVEUR, POINTS_DESSINATEUR = 1, 1   # mode cartes seulement
MODES = ("cartes", "libre")     # libre : ni carte ni chrono, pour les jeux de société qui ont les leurs

# Hub des comptes (VPS). Vide sur le Pi : tout le monde joue en invité.
HUB_URL = os.environ.get("HUB_URL", "").rstrip("/")
HUB_INTERNE = os.environ.get("HUB_INTERNE", HUB_URL).rstrip("/")   # le même hub, par le réseau Docker

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "mots.txt"), encoding="utf-8") as f:
    MOTS = list(dict.fromkeys(l.strip() for l in f if l.strip() and not l.startswith("#")))

app = Flask(__name__)
app.config["SECRET_KEY"] = "whiteboard"
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0


def meme_origine(origin, environ):
    """Socket.IO n'accepte que les pages de ce même hôte (ou celui qu'annonce le proxy) :
    None (défaut d'engineio) refuse en silence le passage en WebSocket sous Werkzeug."""
    hote = urlsplit(origin or "").netloc
    proxy = environ.get("HTTP_X_FORWARDED_HOST", "").split(",")[0].strip()
    return bool(hote) and hote in (environ.get("HTTP_HOST"), proxy)


socketio = SocketIO(app, async_mode="threading", cors_allowed_origins=meme_origine)

# shortcut: les salles ne sont jamais purgées, à nettoyer si le process tourne des semaines
salles = {}
# Ré-entrant : un emit fait sous le verrou peut déclencher on_disconnect dans le MÊME fil (engineio ferme
# sur-le-champ un client qui ne répond plus aux pings, téléphone en veille). Un Lock simple s'y bloquait
# pour toujours : plus personne ne pouvait rejoindre, TV comprise.
verrou = threading.RLock()


# ---------------------------------------------------------------------------
# État
# ---------------------------------------------------------------------------
def salle(code):
    if code not in salles:
        salles[code] = {"phase": "LOBBY", "joueurs": {}, "dessinateur": None, "cartes": [],
                        "mot": None, "fin": 0, "manche": 0, "traits": [], "deja": set(), "trouveur": None, "mode": "cartes", "duree": DUREE}
    return salles[code]


def etat_public(s):
    d = s["joueurs"].get(s["dessinateur"])
    t = s["joueurs"].get(s["trouveur"])
    n = s["joueurs"].get(prochain_dessinateur(s)) if s["phase"] == "REVELATION" else None
    return {
        "phase": s["phase"],
        "mode": s["mode"],
        "duree": s["duree"],
        "joueurs": [{"id": j["id"], "pseudo": j["pseudo"], "connecte": j["connecte"], "score": j["score"]}
                    for j in s["joueurs"].values()],
        "suivant": n and {"id": n["id"], "pseudo": n["pseudo"]},   # c'est son téléphone qui lance la manche
        "dessinateur": d and {"id": d["id"], "pseudo": d["pseudo"]},
        "reste": max(0, s["fin"] - time.time()) if s["phase"] == "DESSIN" and s["duree"] else None,
        "mot": s["mot"] if s["phase"] == "REVELATION" else None,
        "trouveur": t and {"id": t["id"], "pseudo": t["pseudo"]},
    }


def diffuser(code, s):
    socketio.emit("etat", etat_public(s), to=code)


def envoyer_prive(s):
    """Les cartes et le mot ne partent qu'au sid du dessinateur."""
    d = s["joueurs"].get(s["dessinateur"])
    if not d or not d["sid"]:
        return
    if s["phase"] == "CHOIX":
        socketio.emit("prive", {"cartes": s["cartes"]}, to=d["sid"])
    elif s["phase"] == "DESSIN":
        socketio.emit("prive", {"mot": s["mot"]}, to=d["sid"])


def tirer_cartes(s):
    libres = [m for m in MOTS if m not in s["deja"]]
    if len(libres) < NB_CARTES:
        s["deja"].clear()
        libres = MOTS
    cartes = random.sample(libres, NB_CARTES)
    s["deja"].update(cartes)    # même les cartes écartées : un mot vu ne revient pas dans la partie
    return cartes


def prochain_dessinateur(s):
    """Le suivant dans l'ordre d'arrivée, chacun son tour. Un téléphone en veille compte :
    il reçoit ses cartes au réveil (sauter les déconnectés redonnait toujours la main au même)."""
    tous = list(s["joueurs"])
    if not tous:
        return None
    depart = tous.index(s["dessinateur"]) + 1 if s["dessinateur"] in tous else 0
    return tous[depart % len(tous)]


def nouvelle_manche(code, s):
    s["dessinateur"] = prochain_dessinateur(s)
    s["trouveur"] = None
    s["phase"] = "CHOIX" if s["mode"] == "cartes" else "DESSIN"
    s["cartes"] = tirer_cartes(s) if s["mode"] == "cartes" else []
    s["mot"] = None
    s["traits"] = []
    s["manche"] += 1    # invalide le chrono de la manche précédente
    if s["phase"] == "DESSIN":
        lancer_chrono(code, s)
    socketio.emit("dessin", {"traits": []}, to=code)
    diffuser(code, s)
    envoyer_prive(s)


def lancer_chrono(code, s):
    if s["duree"]:
        s["fin"] = time.time() + s["duree"]
        socketio.start_background_task(chrono, code, s["manche"])


def reveler(code, s):
    s["phase"] = "REVELATION"
    diffuser(code, s)


def chrono(code, manche):
    s = salles[code]
    while True:
        time.sleep(0.25)
        with verrou:
            if s["manche"] != manche or s["phase"] != "DESSIN":
                return
            if time.time() >= s["fin"]:
                reveler(code, s)
                return


def joueur_du_sid(s):
    return next((j for j in s["joueurs"].values() if j["sid"] == request.sid), None)


def dessinateur_actif(s):
    j = joueur_du_sid(s)
    return j if j and j["id"] == s["dessinateur"] and s["phase"] == "DESSIN" else None


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
def nouveau_code():
    return "".join(random.choices(string.ascii_uppercase, k=4))


def qr_base64(url):
    buf = io.BytesIO()
    qrcode.make(url).save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def ip_locale():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def compte_hub(cookies):
    """Compte du hub d'après le cookie de session du navigateur ({id, pseudo}), ou None."""
    jeton = cookies.get("hub_session", "")
    if not HUB_INTERNE or not re.fullmatch(r"[0-9a-f]{64}", jeton):
        return None
    try:
        with urlopen(Request(HUB_INTERNE + "/api/me", headers={"Cookie": "hub_session=" + jeton}), timeout=4) as r:
            u = json.load(r)
        return {"id": int(u["id"]), "pseudo": str(u["pseudo"])[:16]}
    except Exception:
        return None     # pas connecté, ou hub injoignable : on joue en invité


@app.route("/")
def accueil():
    return redirect(url_for("tv", code=nouveau_code()))


@app.route("/tv/<code>")
def tv(code):
    if os.environ.get("PLATEFORME") == "vps":
        url = f"https://{request.host}/play/{code}"   # derrière Traefik, pas l'IP du conteneur
    else:
        url = f"http://{ip_locale()}:{PORT}/play/{code}"
    return render_template("tv.html", code=code, qr=qr_base64(url), url=url, durees=DUREES, duree=DUREE, hub=HUB_URL)


@app.route("/play/<code>")
def play(code):
    compte = compte_hub(request.cookies)
    retour = f"https://{request.host}/play/{code}"
    return render_template("player.html", code=code, couleurs=COULEURS, gomme=GOMME,
                           compte=compte and compte["pseudo"], hub=HUB_URL,
                           connexion=f"{HUB_URL}/#/connexion?retour={quote(retour, safe='')}" if HUB_URL else "")


# ---------------------------------------------------------------------------
# Socket.IO
# ---------------------------------------------------------------------------
@socketio.on("tv_join")
def on_tv_join(data):
    """La TV ne fait que rejoindre la salle : jamais de fiche joueur."""
    code = str(data.get("code", ""))[:8]
    join_room(code)
    with verrou:
        s = salle(code)
        emit("etat", etat_public(s))
        emit("dessin", {"traits": s["traits"]})


@socketio.on("join")
def on_join(data):
    code = str(data.get("code", ""))[:8]
    compte = compte_hub(request.cookies) if data.get("compte") else None   # hors verrou : appel réseau
    if data.get("compte") and not compte:
        emit("refus", {"raison": "Connexion au compte expirée : reconnecte-toi ou joue en invité."})
        return
    pseudo = compte["pseudo"] if compte else (str(data.get("pseudo") or "")).strip()[:16] or "Joueur"
    jid = data.get("player_id")
    join_room(code)
    with verrou:
        s = salle(code)
        j = s["joueurs"].get(jid)
        if compte and not (j and j.get("user") == compte["id"]):
            # même compte depuis un autre appareil, ou jeton perdu : on reprend sa place
            j = next((x for x in s["joueurs"].values() if x.get("user") == compte["id"]), None)
        elif j and j.get("user"):
            j = None    # une place de compte ne se reprend que par le compte
        elif not j and not compte and s["phase"] != "LOBBY":
            # jeton perdu (page rouverte depuis le QR, autre navigateur) : même pseudo en partie = même joueur
            j = next((x for x in s["joueurs"].values()
                      if not x.get("user") and x["pseudo"].lower() == pseudo.lower()), None)
        if j:   # reconnexion : on rattache l'état existant au nouveau sid
            jid = j["id"]
            j["sid"], j["connecte"] = request.sid, True
        else:
            jid = str(uuid.uuid4())
            j = s["joueurs"][jid] = {"id": jid, "pseudo": pseudo, "sid": request.sid, "connecte": True,
                                     "user": compte and compte["id"], "score": 0}
        emit("bienvenue", {"player_id": jid, "pseudo": j["pseudo"], "compte": bool(j.get("user"))})
        emit("dessin", {"traits": s["traits"]})
        diffuser(code, s)
        if jid == s["dessinateur"]:
            envoyer_prive(s)


@socketio.on("disconnect")
def on_disconnect():
    with verrou:
        for code, s in salles.items():
            for jid, j in list(s["joueurs"].items()):
                if j["sid"] == request.sid:
                    if s["phase"] == "LOBBY":
                        del s["joueurs"][jid]
                    else:   # en partie on garde la place, jamais d'éjection sur une coupure
                        j["sid"], j["connecte"] = None, False
                    diffuser(code, s)
                    return


@socketio.on("start")
def on_start(data):
    code = str(data.get("code", ""))[:8]
    with verrou:
        s = salle(code)
        if s["phase"] != "LOBBY":
            return
        if sum(j["connecte"] for j in s["joueurs"].values()) < 2:
            emit("refus", {"raison": "Il faut au moins 2 joueurs."})
            return
        s["mode"] = data.get("mode") if data.get("mode") in MODES else "cartes"
        defaut = DUREE if s["mode"] == "cartes" else 0     # libre : les jeux de société ont leur sablier
        s["duree"] = data.get("duree") if data.get("duree") in DUREES else defaut
        s["deja"].clear()
        for j in s["joueurs"].values():
            j["score"] = 0
        nouvelle_manche(code, s)


@socketio.on("suivant")
def on_suivant(data):
    """TV : « Passer son tour » quand le joueur attendu a décroché (dessinateur, ou suivant à la révélation)."""
    code = str(data.get("code", ""))[:8]
    with verrou:
        s = salle(code)
        if s["phase"] == "REVELATION":
            s["dessinateur"] = prochain_dessinateur(s)   # on saute le suivant absent
        if s["phase"] != "LOBBY":
            nouvelle_manche(code, s)


@socketio.on("pret")
def on_pret(data):
    """Téléphone du joueur suivant : « Je suis prêt » lance sa manche."""
    code = str(data.get("code", ""))[:8]
    with verrou:
        s = salle(code)
        j = joueur_du_sid(s)
        if j and s["phase"] == "REVELATION" and j["id"] == prochain_dessinateur(s):
            nouvelle_manche(code, s)


@socketio.on("effacer")
def on_effacer(data):
    code = str(data.get("code", ""))[:8]
    with verrou:
        s = salle(code)
        if dessinateur_actif(s):
            s["traits"] = []
            socketio.emit("dessin", {"traits": []}, to=code)


@socketio.on("lobby")
def on_lobby(data):
    code = str(data.get("code", ""))[:8]
    with verrou:
        s = salle(code)
        s["phase"], s["dessinateur"], s["traits"], s["trouveur"] = "LOBBY", None, [], None
        s["manche"] += 1
        for jid in [i for i, j in s["joueurs"].items() if not j["connecte"]]:
            del s["joueurs"][jid]
        socketio.emit("dessin", {"traits": []}, to=code)
        diffuser(code, s)


@socketio.on("choisir")
def on_choisir(data):
    code = str(data.get("code", ""))[:8]
    with verrou:
        s = salle(code)
        j = joueur_du_sid(s)
        idx = data.get("index")
        if not j or j["id"] != s["dessinateur"] or s["phase"] != "CHOIX" or idx not in range(NB_CARTES):
            return
        s["mot"] = s["cartes"][idx]
        s["phase"] = "DESSIN"
        lancer_chrono(code, s)
        diffuser(code, s)
        envoyer_prive(s)


@socketio.on("trouve")
def on_trouve(data):
    """Le dessinateur désigne qui a trouvé : points pour les deux, puis le tour passe au suivant dans l'ordre.
    En libre, pas de mot ni de points : il passe directement la main au suivant."""
    code = str(data.get("code", ""))[:8]
    with verrou:
        s = salle(code)
        d = dessinateur_actif(s)
        qui = data.get("joueur")
        if not d:
            return
        if s["mode"] == "libre":
            nouvelle_manche(code, s)
        elif qui in s["joueurs"] and qui != d["id"]:
            s["trouveur"] = qui
            s["joueurs"][qui]["score"] += POINTS_TROUVEUR
            d["score"] += POINTS_DESSINATEUR
            reveler(code, s)


def point(p):
    x, y = float(p[0]), float(p[1])
    return [round(min(max(x, 0), LARGEUR), 1), round(min(max(y, 0), HAUTEUR), 1)]


@socketio.on("t_debut")
def on_trait_debut(data):
    code = str(data.get("code", ""))[:8]
    with verrou:
        s = salle(code)
        if not dessinateur_actif(s):
            return
        try:
            c = data["c"] if data["c"] in COULEURS or data["c"] == GOMME else COULEURS[0]
            trait = {"c": c, "w": round(min(max(float(data["w"]), 0.5), 150), 2), "p": [point(data["p"])]}
        except (KeyError, TypeError, ValueError, IndexError):
            return
        s["traits"].append(trait)
    emit("t_debut", trait, to=code, include_self=False)


@socketio.on("t_points")
def on_trait_points(data):
    code = str(data.get("code", ""))[:8]
    with verrou:
        s = salle(code)
        if not dessinateur_actif(s) or not s["traits"]:
            return
        try:
            pts = [point(p) for p in data["pts"][:POINTS_MAX_LOT]]
        except (KeyError, TypeError, ValueError, IndexError):
            return
        s["traits"][-1]["p"].extend(pts)
    emit("t_points", {"pts": pts}, to=code, include_self=False)


if __name__ == "__main__":
    socketio.run(app, host="0.0.0.0", port=PORT, allow_unsafe_werkzeug=True)
