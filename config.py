import os

from dotenv import load_dotenv

load_dotenv()


def _env_bool(name, default=False):
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


class ConfigError(RuntimeError):
    """Raised when required configuration is missing."""


class Config:
    """Application configuration, read only from the environment.

    SECRET_KEY and DATABASE_URL have no fallback values on purpose: a missing
    secret must stop the app instead of silently using a guessable default.
    """

    def __init__(self):
        self.SECRET_KEY = os.environ.get("SECRET_KEY")
        if not self.SECRET_KEY:
            raise ConfigError(
                "SECRET_KEY is not set. Copy .env.example to .env and set a random value "
                "(for example: python -c 'import secrets; print(secrets.token_hex(32))')."
            )
        self.SQLALCHEMY_DATABASE_URI = os.environ.get("DATABASE_URL")
        if not self.SQLALCHEMY_DATABASE_URI:
            raise ConfigError("DATABASE_URL is not set. See .env.example.")
        self.SQLALCHEMY_TRACK_MODIFICATIONS = False
        self.SQLALCHEMY_ECHO = _env_bool("SQLALCHEMY_ECHO", False)
        self.SQLALCHEMY_ENGINE_OPTIONS = {
            "pool_pre_ping": True,
            "pool_size": int(os.environ.get("DB_POOL_SIZE", "10")),
            "max_overflow": int(os.environ.get("DB_MAX_OVERFLOW", "20")),
        }
        self.DEBUG = _env_bool("FLASK_DEBUG", False)
        self.SESSION_COOKIE_HTTPONLY = True
        self.SESSION_COOKIE_SAMESITE = "Lax"
        self.SESSION_COOKIE_SECURE = _env_bool("SESSION_COOKIE_SECURE", False)
        self.REMEMBER_COOKIE_HTTPONLY = True
        self.WTF_CSRF_ENABLED = _env_bool("WTF_CSRF_ENABLED", True)
        self.PAGE_SIZE = int(os.environ.get("PAGE_SIZE", "20"))
