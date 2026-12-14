#!/usr/bin/env bash
set -e

APP_DIR="/home/pi/whiteboard_app"
VENV="/home/pi/venv"
SERVICE="whiteboard"

echo "==> Copie de l'application vers ${APP_DIR}"
mkdir -p "${APP_DIR}"
cp -r ./whiteboard_app/* "${APP_DIR}/"

echo "==> Installation des dépendances"
"${VENV}/bin/pip" install --prefer-binary -r "${APP_DIR}/requirements.txt"

echo "==> Écriture du service systemd"
sudo tee /etc/systemd/system/${SERVICE}.service > /dev/null <<UNIT
[Unit]
Description=WhiteBoard
After=network.target

[Service]
Type=simple
User=pi
WorkingDirectory=${APP_DIR}
ExecStart=${VENV}/bin/python ${APP_DIR}/app.py
Restart=on-failure

[Install]
WantedBy=multi-user.target
UNIT

echo "==> Activation du service"
sudo systemctl daemon-reload
sudo systemctl enable ${SERVICE}
sudo systemctl restart ${SERVICE}

echo "==> OK. Dispo sur le port 5011."
