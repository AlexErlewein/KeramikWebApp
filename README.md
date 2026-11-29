# KeramikWebApp

Webapp für die Keramikwerkstatt.

Kiosk web app for the pottery workshop, shown on an iPad 4 (iOS 10 Safari) as a home-screen web app.

- **Waage**: live weight in grams from an MQTT scale, with a tare button
- **Töpferscheiben**: 6 wheels, free/in use; lock a wheel with an RFID token, release it with the same token
- **Ton kaufen**: put clay on the scale, wait until it's stable, tap your card → the weight is booked onto your
  GroundControl Laufzettel (independent of the wheels). The scale has to be emptied before the next booking.
- **Ton buchen** (per wheel): weigh clay before you start, weigh leftovers afterwards (local only for now)
- Wheel times and wheel clay bookings are stored in SQLite only

## Run

```bash
uv sync
cp .env.example .env               # optional
uv run keramik-app                 # uses host/port from settings
# or, for development with auto-reload:
uv run uvicorn keramik_app.main:app --host 0.0.0.0 --port 8010 --reload
```

Open `http://<server-ip>:8010/`. API docs: `/docs`.

By default `KERAMIK_SCALE_SOURCE=simulator` produces fake weights. With a real scale set it to `mqtt`.
Test with the local broker:

```bash
mosquitto_pub -t keramik/scale/weight -m '{"weight": 512.3}'   # or just: -m 512.3
```

Tests: `uv run pytest`

## Deployment / Update (Pi, like GroundControl)

The app runs as a systemd service and can auto-deploy from GitHub, the same way as
MakerPi GroundControl.

### One-time setup (on the Pi)

```bash
cd /home/h3cke/Code/keramik-app
uv sync
sudo bash scripts/install-service.sh       # creates/enables keramik.service
sudo bash scripts/install-autodeploy.sh    # 5-min timer, pulls origin/main
```

Prerequisite for auto-deploy: the Pi must be able to `git fetch` from GitHub without
interactive credentials (SSH deploy key or HTTPS with credentials). Auto-deploy only
acts on `main` and uses `git pull --ff-only`.

### Useful commands

```bash
sudo systemctl status keramik
sudo journalctl -u keramik -f
sudo systemctl restart keramik

# auto-deploy
sudo journalctl -u keramik-autodeploy -f
sudo systemctl start keramik-autodeploy.service   # trigger now
systemctl status keramik-autodeploy.timer
sudo systemctl disable --now keramik-autodeploy.timer
```

## Layout

```
src/keramik_app/
  main.py         FastAPI app, lifespan (DB init, scale task, sync loop)
  config.py       settings (env vars, prefix KERAMIK_)
  models.py       Wheel, WheelSession, ClayBooking, ClayPurchase
  wheels.py       lock / release / clay booking logic
  scale.py        MQTT client + simulator, stability detection, tare
  events.py       WebSocket broadcaster
  api.py          REST + WebSocket (/api/ws)
  integration.py  push clay purchases to GroundControl (+ retry loop)
  static/         frontend (plain ES5, no build step)
```

## iPad setup

1. Safari → `http://<server-ip>:8010/` → Share → "Zum Home-Bildschirm".
2. Start from the home screen icon (fullscreen, no browser bar).
3. Settings → General → Accessibility → **Guided Access** on; in the app, triple-click the home button to lock it.
4. Settings → Display → Auto-Lock: Never.

iOS 10 has no service workers, so there is no offline mode; the app reconnects on its own.
The frontend sticks to ES5 and XMLHttpRequest and avoids newer CSS (flex `gap`, CSS variables) so iOS 10 can run it.

## Look & feel

Styling follows MakerPi GroundControl (`static/css/style.css`, `kasse.css`): same color variables, header with
the H3cke logo, `.section` cards, `.status-badge`, buttons and the Kasse scan dialog. Keep the variable names
in sync when GroundControl's palette changes.

## RFID / NFC

Preferred: a GroundControl PicoW reader. Set `KERAMIK_MQTT_RFID_TOPIC=<device_id>/scan`; payloads like
`{"uid": "04AABBCCDD"}` are forwarded to the open dialog. UIDs are uppercased (GroundControl convention).

Alternative: a keyboard-emulating USB/Bluetooth reader. Set `RFID_AUTOFOCUS = true` in `static/app.js`.
For testing, type any UID into the dialog's field and press Enter.

## GroundControl integration

Clay purchases are saved locally first, then sent to GroundControl's service API
(`POST /api/service/booking`, see GroundControl `docs/08-backend-api`). GroundControl resolves the card,
finds or creates today's open Laufzettel and prices the clay from its catalog. If GroundControl can't be
reached, the purchase is retried every 60 s; a unique `ref` per purchase prevents double bookings.

Setup:

1. GroundControl `config/config.json`: add a token to `"service_api_tokens": ["..."]`
   (`python -c 'import secrets; print(secrets.token_urlsafe(32))'`) and restart.
2. GroundControl Katalog: create the clay as a Variante with pricing model **pro Gramm**; note its id.
3. Keramik `.env`: `KERAMIK_GROUNDCONTROL_URL`, `KERAMIK_GROUNDCONTROL_TOKEN`,
   `KERAMIK_GROUNDCONTROL_CLAY_VARIANTE_ID`, and `KERAMIK_MQTT_RFID_TOPIC=<reader>/scan`.

Unknown cards are rejected by GroundControl ("Karte unbekannt") and not booked.
