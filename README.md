# KeramikWebApp

Webapp für die Keramikwerkstatt.

Kiosk web app for the pottery workshop, shown on an iPad 4 (iOS 10 Safari) as a home-screen web app.

- **Waage**: live weight in grams from an MQTT scale, with a tare button
- **Töpferscheiben**: 6 wheels, free/in use; lock a wheel with an RFID token, release it with the same token
- **Ton buchen**: weigh clay before you start (charged), weigh leftovers afterwards (credited as negative)
- Wheel times and clay bookings are stored in SQLite and later synced to the external web app (`integration.py`, stub)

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

## Layout

```
src/keramik_app/
  main.py         FastAPI app, lifespan (DB init, scale task, sync loop)
  config.py       settings (env vars, prefix KERAMIK_)
  models.py       Wheel, WheelSession, ClayBooking
  wheels.py       lock / release / clay booking logic
  scale.py        MQTT client + simulator, stability detection, tare
  events.py       WebSocket broadcaster
  api.py          REST + WebSocket (/api/ws)
  integration.py  external web app sync (TODO)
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

See the plan in `src/keramik_app/integration.py`.
