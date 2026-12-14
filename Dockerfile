# Image WhiteBoard pour le VPS (le Pi, lui, passe par install.sh).
FROM python:3.12-slim

WORKDIR /app
COPY whiteboard_app/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY whiteboard_app/ .

# État en mémoire uniquement : pas de volume.
ENV PYTHONUNBUFFERED=1 \
    PLATEFORME=vps
RUN useradd --system app
USER app

EXPOSE 5011
# Un fichier statique : / crée une salle à chaque appel.
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:5011/static/js/tableau.js', timeout=4)"
CMD ["python", "app.py"]
