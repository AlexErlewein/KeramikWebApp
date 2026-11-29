#!/bin/bash
# Installs the Keramik app as a systemd service on the Raspberry Pi.
# Run once with: sudo bash scripts/install-service.sh

set -e

if [ "$EUID" -ne 0 ]; then
    echo "Please run as root:  sudo bash scripts/install-service.sh"
    exit 1
fi

SERVICE_USER=${SUDO_USER:-$USER}
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
VENV_UVICORN="$PROJECT_DIR/.venv/bin/uvicorn"

echo "Installing Keramik systemd service"
echo "  User:        $SERVICE_USER"
echo "  Project dir: $PROJECT_DIR"
echo ""

if [ ! -x "$VENV_UVICORN" ]; then
    echo "Missing $VENV_UVICORN"
    echo "Run 'uv sync' in $PROJECT_DIR first."
    exit 1
fi

cat > /etc/systemd/system/keramik.service << EOF
[Unit]
Description=Keramik Web App
After=network.target mosquitto.service
Wants=network-online.target

[Service]
Type=simple
User=$SERVICE_USER
WorkingDirectory=$PROJECT_DIR
ExecStart=$VENV_UVICORN keramik_app.main:app --host 0.0.0.0 --port 8010
Restart=always
RestartSec=10
Environment="PATH=/home/$SERVICE_USER/.local/bin:/usr/local/bin:/usr/bin:/bin"

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable keramik.service
systemctl restart keramik.service

echo ""
echo "Done! Keramik service is installed and running."
echo ""
echo "Useful commands:"
echo "  Status:   sudo systemctl status keramik"
echo "  Logs:     sudo journalctl -u keramik -f"
echo "  Restart:  sudo systemctl restart keramik"
