import os
from dataclasses import dataclass


def _normalize_db_url(raw: str) -> str:
    raw = raw.strip()
    if raw.startswith("postgres://"):
        return "postgresql://" + raw[len("postgres://") :]
    return raw


@dataclass(frozen=True)
class Settings:
    database_url: str
    sqlite_path: str
    check_interval_seconds: int
    admin_api_key: str
    default_webhook_url: str
    port: int
    request_timeout_seconds: float
    seed_defaults: bool

    @property
    def is_postgres(self) -> bool:
        return self.database_url.startswith("postgresql://")


def load_settings() -> Settings:
    db_url = _normalize_db_url(os.getenv("DATABASE_URL", ""))
    try:
        interval = max(15, int(os.getenv("CHECK_INTERVAL_SECONDS", "60")))
    except ValueError:
        interval = 60
    try:
        port = int(os.getenv("PORT", "8000"))
    except ValueError:
        port = 8000
    try:
        timeout = max(3.0, float(os.getenv("REQUEST_TIMEOUT_SECONDS", "12")))
    except ValueError:
        timeout = 12.0
    return Settings(
        database_url=db_url,
        sqlite_path=os.getenv("SQLITE_PATH", "marketpulse.db"),
        check_interval_seconds=interval,
        admin_api_key=os.getenv("ADMIN_API_KEY", "").strip(),
        default_webhook_url=os.getenv("DEFAULT_WEBHOOK_URL", "").strip(),
        port=port,
        request_timeout_seconds=timeout,
        seed_defaults=os.getenv("SEED_DEFAULTS", "true").lower() in ("1", "true", "yes"),
    )


settings = load_settings()
