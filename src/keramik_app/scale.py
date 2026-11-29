"""Scale service: receives weight readings via MQTT (or a simulator) and handles tare."""

import asyncio
import json
import logging
import random
import time
from collections import deque
from typing import Any

import aiomqtt

from .config import Settings
from .events import broadcaster

log = logging.getLogger(__name__)


def parse_uid(payload: bytes) -> str | None:
    """NFC UID from a GroundControl-style scan payload ({"uid": ...}) or plain text."""
    text = payload.decode(errors="replace").strip()
    try:
        data = json.loads(text)
    except ValueError:
        data = text
    if isinstance(data, dict):
        data = data.get("uid")
    if data is None or isinstance(data, (dict, list)):
        return None
    return str(data).strip().upper() or None


class ScaleService:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.gross: float | None = None  # raw value from the scale (grams)
        self.tare_offset: float = 0.0  # software tare (grams)
        self.connected = False
        self.last_update: float | None = None
        # False after a clay purchase until the scale was emptied (net < clay_min_grams).
        self.armed = True
        self._recent: deque[float] = deque(maxlen=settings.scale_stable_window)
        self._client: aiomqtt.Client | None = None
        self._task: asyncio.Task | None = None

    # --- state ------------------------------------------------------------
    @property
    def net(self) -> float | None:
        return None if self.gross is None else self.gross - self.tare_offset

    @property
    def stable(self) -> bool:
        r = self._recent
        return len(r) == r.maxlen and (max(r) - min(r)) <= self.settings.scale_stable_tolerance_g

    def snapshot(self) -> dict[str, Any]:
        net = self.net
        return {
            "type": "weight",
            "connected": self.connected,
            "net": None if net is None else round(net, 1),
            "gross": None if self.gross is None else round(self.gross, 1),
            "tare": round(self.tare_offset, 1),
            "stable": self.stable,
            "armed": self.armed,
            "min_g": self.settings.clay_min_grams,
        }

    async def _set_reading(self, grams: float) -> None:
        self.gross = grams
        self.last_update = time.time()
        self._recent.append(grams)
        net = self.net
        if not self.armed and net is not None and net < self.settings.clay_min_grams:
            self.armed = True
        await broadcaster.broadcast(self.snapshot())

    async def _set_connected(self, value: bool) -> None:
        if self.connected != value:
            self.connected = value
            await broadcaster.broadcast(self.snapshot())

    # --- actions ----------------------------------------------------------
    async def tare(self) -> None:
        if self.settings.scale_source == "mqtt" and self.settings.mqtt_scale_tare_topic:
            if self._client is None:
                raise RuntimeError("Waage nicht verbunden")
            await self._client.publish(self.settings.mqtt_scale_tare_topic, "tare")
            self.tare_offset = 0.0
        elif self.gross is not None:
            self.tare_offset = self.gross
        self._recent.clear()
        await broadcaster.broadcast(self.snapshot())

    # --- lifecycle --------------------------------------------------------
    def start(self) -> None:
        match self.settings.scale_source:
            case "mqtt":
                self._task = asyncio.create_task(self._run_mqtt())
            case "simulator":
                self._task = asyncio.create_task(self._run_simulator())
            case "off":
                pass

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    def _parse(self, payload: bytes) -> float | None:
        text = payload.decode(errors="replace").strip()
        try:
            value = json.loads(text)
        except ValueError:
            return None
        if isinstance(value, dict):
            value = value.get(self.settings.mqtt_scale_json_key)
        try:
            return float(value) * self.settings.mqtt_scale_factor
        except (TypeError, ValueError):
            return None

    async def _run_mqtt(self) -> None:
        s = self.settings
        while True:
            try:
                async with aiomqtt.Client(
                    s.mqtt_host, s.mqtt_port, username=s.mqtt_username, password=s.mqtt_password
                ) as client:
                    self._client = client
                    await client.subscribe(s.mqtt_scale_topic)
                    if s.mqtt_rfid_topic:
                        await client.subscribe(s.mqtt_rfid_topic)
                    await self._set_connected(True)
                    log.info("MQTT connected to %s:%s", s.mqtt_host, s.mqtt_port)
                    async for msg in client.messages:
                        if s.mqtt_rfid_topic and msg.topic.matches(s.mqtt_rfid_topic):
                            token = parse_uid(bytes(msg.payload))
                            if token:
                                await broadcaster.broadcast({"type": "rfid", "token": token})
                            continue
                        grams = self._parse(bytes(msg.payload))
                        if grams is None:
                            log.warning("Unparseable scale payload: %r", msg.payload)
                            continue
                        await self._set_reading(grams)
            except aiomqtt.MqttError as exc:
                log.warning("MQTT connection lost (%s), retrying in 5 s", exc)
            finally:
                self._client = None
                await self._set_connected(False)
            await asyncio.sleep(5)

    async def _run_simulator(self) -> None:
        """Fake scale for development: slowly drifting weight with occasional jumps."""
        await self._set_connected(True)
        target, value = 0.0, 0.0
        while True:
            if random.random() < 0.02:
                target = random.choice([0.0, 0.0, 350.0, 500.0, 1000.0, 1250.0])
            value += (target - value) * 0.3 + random.uniform(-0.4, 0.4)
            await self._set_reading(round(value, 1))
            await asyncio.sleep(0.25)
