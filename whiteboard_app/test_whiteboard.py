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
tv.emit("suivant", {"code": "ABCD"})
assert s["phase"] == "CHOIX" and s["dessinateur"] == idc and s["traits"] == [], "celui qui a trouvé dessine"

# Personne n'a trouvé : rotation, même vers un téléphone en veille.
c.emit("choisir", {"code": "ABCD", "index": 0})
s["fin"] = 0
wb.chrono("ABCD", s["manche"])
assert s["phase"] == "REVELATION" and s["trouveur"] is None
b.disconnect()
tv.emit("suivant", {"code": "ABCD"})
assert s["dessinateur"] == ida, "après Chloé (dernière arrivée), on revient au premier"
tv.emit("suivant", {"code": "ABCD"})
assert s["dessinateur"] == idb, "Bob déconnecté reste dans la rotation"
print("OK")
