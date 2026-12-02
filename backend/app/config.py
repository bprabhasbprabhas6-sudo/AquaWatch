"""Application configuration.

Environment variables can be supplied directly or via a .env file at the project root.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]


def _load_dotenv() -> None:
    """Minimal .env loader so the project does not require python-dotenv."""
    env_path = ROOT_DIR / ".env"
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


_load_dotenv()


def _as_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.lower() in {"1", "true", "yes", "on"}


def _default_database_url() -> str:
    configured = os.getenv("DATABASE_URL")
    if configured:
        return configured
    db_path = ROOT_DIR / "data" / "aquawatch.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{db_path.as_posix()}"


@dataclass(frozen=True)
class Settings:
    app_name: str = "AquaWatch"
    version: str = "1.0.0"
    database_url: str = _default_database_url()
    secret_key: str = os.getenv("SECRET_KEY", "aquawatch-development-secret-change-me")
    algorithm: str = "HS256"
    access_token_expire_minutes: int = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "1440"))

    # Explainable leakage thresholds (percent). Tune via environment in production.
    leak_low_pct: float = float(os.getenv("LEAK_LOW_PCT", "8"))
    leak_medium_pct: float = float(os.getenv("LEAK_MEDIUM_PCT", "15"))
    leak_high_pct: float = float(os.getenv("LEAK_HIGH_PCT", "25"))
    leak_critical_pct: float = float(os.getenv("LEAK_CRITICAL_PCT", "35"))
    leak_analysis_window_minutes: int = int(os.getenv("LEAK_ANALYSIS_WINDOW_MINUTES", "360"))

    auto_seed: bool = _as_bool(os.getenv("AQUAWATCH_AUTO_SEED"), True)
    auto_simulate: bool = _as_bool(os.getenv("AQUAWATCH_AUTO_SIMULATE"), False)
    simulation_interval_seconds: int = int(os.getenv("SIMULATION_INTERVAL_SECONDS", "10"))

    # Optional live monitoring over MQTT. REST ingestion works without these.
    mqtt_enabled: bool = _as_bool(os.getenv("MQTT_ENABLED"), False)
    mqtt_broker_host: str = os.getenv("MQTT_BROKER_HOST", "localhost")
    mqtt_broker_port: int = int(os.getenv("MQTT_BROKER_PORT", "1883"))
    mqtt_topic: str = os.getenv("MQTT_TOPIC", "aquawatch/sensors/+/readings")
    mqtt_username: str | None = os.getenv("MQTT_USERNAME") or None
    mqtt_password: str | None = os.getenv("MQTT_PASSWORD") or None
    mqtt_use_tls: bool = _as_bool(os.getenv("MQTT_USE_TLS"), False)

    cors_origins: tuple[str, ...] = tuple(
        origin.strip()
        for origin in os.getenv(
            "CORS_ORIGINS", "http://localhost,http://127.0.0.1,http://localhost:8000,http://127.0.0.1:8000"
        ).split(",")
        if origin.strip()
    )

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")


settings = Settings()

# Ensure a file-backed SQLite database always has a parent directory.
if settings.is_sqlite:
    _sqlite_target = settings.database_url.split("sqlite:///", 1)[1]
    if _sqlite_target and _sqlite_target != ":memory:":
        Path(_sqlite_target).parent.mkdir(parents=True, exist_ok=True)
