"""Settings from .env at the app's root (real environment variables win)."""

import os
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent.parent


def load_settings():
    values = {"APP_PORT": "8770", "KUMO_PORT": "80", "VIDEOHUB_PORT": "9990", "BACKUP_DIR": "backups", "LOG_DIR": "logs"}
    env_file = APP_ROOT / ".env"
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            key, sep, value = line.partition("=")
            if sep and not key.strip().startswith("#"):
                values[key.strip()] = value.strip()
    values.update({k: os.environ[k] for k in values if k in os.environ})
    return {
        "app_port": int(values["APP_PORT"]),
        "kumo_port": int(values["KUMO_PORT"]),
        "videohub_port": int(values["VIDEOHUB_PORT"]),
        "backup_dir": APP_ROOT / values["BACKUP_DIR"],
        "log_dir": APP_ROOT / values["LOG_DIR"],
    }
