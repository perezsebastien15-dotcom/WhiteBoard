# WhiteBoard

Jeu de dessin pour la plateforme de jeux : un joueur dessine sur son téléphone, la TV affiche le dessin en direct, la table devine à voix haute.

- TV : `/` (crée une salle) → `/tv/<code>`, QR vers `/play/<code>`.
- Dessinateur : choisit 1 carte sur 3, puis 60 s pour faire deviner. 8 couleurs, gomme, zoom à deux doigts, paysage.
- Mots : `whiteboard_app/mots.txt`, un par ligne.

```bash
cd whiteboard_app
pip install -r requirements.txt
python app.py            # port 5011
python test_whiteboard.py
```

VPS : `Dockerfile` (`PLATEFORME=vps`). Pi : zip avec `install.sh` à la racine.
