"""Application settings, read from environment variables / .env file.

All variables are prefixed with ``KERAMIK_``, e.g. ``KERAMIK_MQTT_HOST=192.168.1.10``.
"""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="KERAMIK_", env_file=".env", extra="ignore")

    # --- Web server -------------------------------------------------------
    host: str = "0.0.0.0"
    port: int = 8010  # 8000/8001 are used by GroundControl on the same Pi
    reload: bool = False

    # --- Database ---------------------------------------------------------
    database_url: str = f"sqlite:///{Path('data') / 'keramik.db'}"

    # --- Pottery wheels (Töpferscheiben) ----------------------------------
    wheel_count: int = 6

    # --- Scale ------------------------------------------------------------
    # "mqtt": read from broker, "simulator": fake values for development, "off": disabled
    scale_source: Literal["mqtt", "simulator", "off"] = "simulator"
    mqtt_host: str = "localhost"
    mqtt_port: int = 1883
    mqtt_username: str | None = None
    mqtt_password: str | None = None
    # Topic on which the scale publishes its weight (plain number or JSON).
    mqtt_scale_topic: str = "keramik/scale/weight"
    # If the payload is JSON, the key holding the weight in grams.
    mqtt_scale_json_key: str = "weight"
    # Multiplier to convert the payload to grams, e.g. 1000 if the scale reports kg (ESPHome).
    mqtt_scale_factor: float = 1.0
    # If set, "tare" is published to this topic (hardware tare) instead of software tare.
    mqtt_scale_tare_topic: str | None = None
    # Optional: NFC reader publishing scans via MQTT, e.g. a GroundControl PicoW
    # ("{device_id}/scan" with payload {"uid": "04AABBCCDD", ...}). Plain-text UIDs work too.
    mqtt_rfid_topic: str | None = None
    # Weight is considered "stable" if the last N readings differ by less than this (grams).
    scale_stable_window: int = 5
    scale_stable_tolerance_g: float = 2.0

    # --- Clay purchases (weigh + tap card -> Laufzettel) ------------------
    # Minimum net weight for a booking; the scale must drop below it again before
    # the next booking (prevents double bookings from repeated taps).
    clay_min_grams: float = 5.0

    # --- MakerPi GroundControl (Laufzettel / billing) ---------------------
    # e.g. http://192.168.4.2:8000 – unset: purchases are only stored locally.
    groundcontrol_url: str | None = None
    # Must be listed in GroundControl's "service_api_tokens".
    groundcontrol_token: str | None = None
    # Catalog MaterialVariante (pricing_model per_gram) used for clay.
    groundcontrol_clay_variante_id: int | None = None
    groundcontrol_source: str = "keramik"  # shown in the Laufzettel "nodes"


@lru_cache
def get_settings() -> Settings:
    return Settings()
