"""Auto-vérification sans serveur réseau : python test_whiteboard.py"""
import app as wb

client = wb.app.test_client()
assert client.get("/").status_code == 302
assert client.get("/tv/ABCD").status_code == 200
assert client.get("/play/ABCD").status_code == 200


def sio():
    return wb.socketio.test_client(wb.app, flask_test_client=client)


def recu(c, nom):
    return [m["args"][0] for m in c.get_received() if m["name"] == nom]


tv, a, b = sio(), sio(), sio()
tv.emit("tv_join", {"code": "ABCD"})
a.emit("join", {"code": "ABCD", "pseudo": "Alice"})
ida = recu(a, "bienvenue")[0]["player_id"]
tv.emit("start", {"code": "ABCD"})
assert recu(tv, "refus"), "un seul joueur : refus"
b.emit("join", {"code": "ABCD", "pseudo": "Bob"})
tv.get_received(); b.get_received()

tv.emit("start", {"code": "ABCD"})
s = wb.salles["ABCD"]
assert s["phase"] == "CHOIX" and s["dessinateur"] == ida
cartes = recu(a, "prive")[-1]["cartes"]
assert len(cartes) == 3 and not recu(b, "prive"), "les cartes ne vont qu'au dessinateur"
assert all(e["mot"] is None for e in recu(tv, "etat"))

b.emit("choisir", {"code": "ABCD", "index": 0})
assert s["phase"] == "CHOIX", "seul le dessinateur choisit"
a.emit("choisir", {"code": "ABCD", "index": 1})
assert s["phase"] == "DESSIN" and s["mot"] == cartes[1]
assert recu(a, "prive")[-1]["mot"] == cartes[1]

tv.get_received()
a.emit("t_debut", {"code": "ABCD", "c": "#e53935", "w": 12, "p": [10, 20]})
a.emit("t_points", {"code": "ABCD", "pts": [[30, 40], [99999, -5]]})
b.emit("t_debut", {"code": "ABCD", "c": "#e53935", "w": 12, "p": [0, 0]})   # pas le dessinateur : ignoré
assert s["traits"] == [{"c": "#e53935", "w": 12.0, "p": [[10.0, 20.0], [30.0, 40.0], [1600, 0]]}]
assert recu(tv, "t_points")[0]["pts"][-1] == [1600, 0]

# Reconnexion en cours de partie : la place est gardée, le dessin et le mot reviennent.
a.disconnect()
assert not s["joueurs"][ida]["connecte"]
a = sio()
a.emit("join", {"code": "ABCD", "player_id": ida})
msgs = {m["name"]: m["args"][0] for m in a.get_received()}
assert msgs["dessin"]["traits"] == s["traits"] and msgs["prive"]["mot"] == cartes[1]

idb = next(i for i in s["joueurs"] if i != ida)
c = sio()
c.emit("join", {"code": "ABCD", "pseudo": "Chloé"})
idc = recu(c, "bienvenue")[0]["player_id"]
a.emit("trouve", {"code": "ABCD", "joueur": ida})
assert s["phase"] == "DESSIN", "on ne se désigne pas soi-même"
a.emit("trouve", {"code": "ABCD", "joueur": idc})
e = recu(tv, "etat")[-1]
assert s["phase"] == "REVELATION" and e["mot"] == cartes[1] and e["trouveur"]["pseudo"] == "Chloé"
assert {j["pseudo"]: j["score"] for j in e["joueurs"]} == {"Alice": 1, "Bob": 0, "Chloé": 1}
assert e["suivant"]["id"] == idb, "chacun son tour, pas celui qui a trouvé"
c.emit("pret", {"code": "ABCD"})
assert s["phase"] == "REVELATION", "seul le suivant lance la manche"
b.emit("pret", {"code": "ABCD"})
assert s["phase"] == "CHOIX" and s["dessinateur"] == idb and s["traits"] == []
assert not set(recu(b, "prive")[-1]["cartes"]) & set(cartes), "un mot vu ne revient pas"

# Effacer la feuille : seul le dessinateur.
b.emit("choisir", {"code": "ABCD", "index": 0})
b.emit("t_debut", {"code": "ABCD", "c": "#111111", "w": 12, "p": [5, 5]})
a.emit("effacer", {"code": "ABCD"})
assert s["traits"]
b.emit("effacer", {"code": "ABCD"})
assert s["traits"] == [] and recu(tv, "dessin")[-1] == {"traits": []}

# Personne n'a trouvé : rotation, même vers un téléphone en veille.
s["fin"] = 0
wb.chrono("ABCD", s["manche"])
assert s["phase"] == "REVELATION" and s["trouveur"] is None
c.emit("pret", {"code": "ABCD"})
c.emit("choisir", {"code": "ABCD", "index": 0})
s["fin"] = 0
wb.chrono("ABCD", s["manche"])
a.emit("pret", {"code": "ABCD"})
assert s["dessinateur"] == ida, "après Chloé (dernière arrivée), on revient au premier"
a.emit("choisir", {"code": "ABCD", "index": 0})
s["fin"] = 0
wb.chrono("ABCD", s["manche"])
b.disconnect()
assert recu(tv, "etat")[-1]["suivant"]["id"] == idb, "Bob déconnecté reste dans la rotation"
tv.emit("suivant", {"code": "ABCD"})
assert s["dessinateur"] == idc, "la TV passe le tour du suivant absent"

# Jeton perdu (page rouverte depuis le QR) : même pseudo en partie = même place, pas de doublon.
b = sio()
b.emit("join", {"code": "ABCD", "pseudo": "bob"})
assert recu(b, "bienvenue")[0]["player_id"] == idb and len(s["joueurs"]) == 3
print("OK")

# Mode libre : ni carte ni chrono, « Passer la main » va au suivant dans l'ordre.
tv.emit("lobby", {"code": "ABCD"})
tv.emit("start", {"code": "ABCD", "mode": "libre"})
assert s["phase"] == "DESSIN" and s["mode"] == "libre" and s["cartes"] == []
assert recu(tv, "etat")[-1]["reste"] is None
dess = s["dessinateur"]
cli = {ida: a, idb: b, idc: c}[dess]
cli.emit("t_debut", {"code": "ABCD", "c": "#111111", "w": 12, "p": [5, 5]})
cli.emit("trouve", {"code": "ABCD"})
ordre = list(s["joueurs"])
assert s["phase"] == "DESSIN" and s["traits"] == [] and s["dessinateur"] == ordre[(ordre.index(dess) + 1) % 3]

# Compte du hub : même pseudo, et sa place se reprend depuis un autre appareil.
wb.compte_hub = lambda cookies: {"id": 7, "pseudo": "Sebin"}
h1 = sio()
h1.emit("join", {"code": "ABCD", "compte": True})
b1 = recu(h1, "bienvenue")[0]
assert b1["pseudo"] == "Sebin" and b1["compte"]
h2 = sio()
h2.emit("join", {"code": "ABCD", "compte": True})
assert recu(h2, "bienvenue")[0]["player_id"] == b1["player_id"]
h3 = sio()
h3.emit("join", {"code": "ABCD", "pseudo": "Pirate", "player_id": b1["player_id"]})
assert recu(h3, "bienvenue")[0]["player_id"] != b1["player_id"], "une place de compte ne se reprend que par le compte"

# Durée choisie au lobby : 30 s en cartes, chrono possible en libre, valeur hors liste refusée.
tv.emit("lobby", {"code": "ABCD"})
tv.emit("start", {"code": "ABCD", "mode": "cartes", "duree": 30})
assert s["duree"] == 30
for x in (a, c, h1, h2, h3):
    x.emit("choisir", {"code": "ABCD", "index": 0})
assert s["phase"] == "DESSIN" and 29 < s["fin"] - wb.time.time() <= 30
tv.emit("lobby", {"code": "ABCD"})
tv.emit("start", {"code": "ABCD", "mode": "libre", "duree": 45})
assert s["phase"] == "DESSIN" and 44 < s["fin"] - wb.time.time() <= 45
s["fin"] = 0
wb.chrono("ABCD", s["manche"])
assert s["phase"] == "REVELATION" and recu(tv, "etat")[-1]["mot"] is None
tv.emit("lobby", {"code": "ABCD"})
tv.emit("start", {"code": "ABCD", "mode": "libre", "duree": 0})
assert recu(tv, "etat")[-1]["reste"] is None
tv.emit("lobby", {"code": "ABCD"})
tv.emit("start", {"code": "ABCD", "mode": "cartes", "duree": 9999})
assert s["duree"] == wb.DUREE

# Un client parti (ping expiré) est déconnecté PENDANT un emit fait sous le verrou : pas d'interblocage.
emit_vrai = wb.socketio.emit
def emit_qui_deconnecte(*args, **kw):
    wb.socketio.emit = emit_vrai
    # ce que fait on_disconnect, appelé par engineio dans ce même fil
    assert wb.verrou.acquire(timeout=1), "verrou non ré-entrant : interblocage"
    wb.verrou.release()
    return emit_vrai(*args, **kw)
wb.socketio.emit = emit_qui_deconnecte
tv.emit("lobby", {"code": "ABCD"})
assert not wb.verrou._is_owned()
print("OK libre + compte + durée + verrou")
