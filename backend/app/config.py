from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings, read from environment variables (or a .env file)."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://finance:finance@localhost:5432/finance"

    # Fernet key used to encrypt TOTP secrets at rest.
    # Generate with: scripts/generate-key.sh
    encryption_key: str

    base_currency: str = "MYR"
    timezone: str = "Asia/Kuala_Lumpur"

    # Sessions
    session_cookie_name: str = "fm_session"
    cookie_secure: bool = True
    session_idle_minutes: int = 60
    session_absolute_hours: int = 12
    pending_2fa_minutes: int = 5

    # Brute-force protection
    max_failed_logins: int = 5
    lockout_minutes: int = 15

    totp_issuer: str = "FinancialManagement"

    # Shown in Settings; set by deploy/update.sh to the git commit.
    app_version: str = "dev"
    # Written by the backup container after each backup (mounted read-only in production).
    backup_status_file: str = "/backups/status.json"
    # Automatic prices and exchange rates: Malaysia times each day, e.g. "07:30,18:30".
    # Empty turns the schedule off (prices can still be updated from the app).
    price_update_times: str = ""

    # Alerts: how often to check (minutes; 0 turns the background check off).
    alert_check_minutes: int = 0
    # Who push services can contact about this server (required by Web Push).
    alert_contact: str = "mailto:owner@localhost"
    # Email alerts (optional): an SMTP account, e.g. Gmail with an app password.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_starttls: bool = True
    alert_email_to: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
