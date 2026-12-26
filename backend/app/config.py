"""Settings, read once from environment variables."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

QUALITY_TIERS = (1440, 1080, 720, 480, 360, 240, 144)
DEFAULT_SITES = "youtube.com,youtu.be,youtube-nocookie.com"


class ConfigError(ValueError):
    """An environment variable has a value Cliptron cannot use."""


def _int(env: Mapping[str, str], name: str, default: int, low: int, high: int) -> int:
    raw = env.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ConfigError(f"{name} must be a whole number, got {raw!r}") from None
    if not low <= value <= high:
        raise ConfigError(f"{name} must be between {low} and {high}, got {value}")
    return value


def _bool(env: Mapping[str, str], name: str, default: bool) -> bool:
    raw = env.get(name, "").strip().lower()
    if not raw:
        return default
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off"}:
        return False
    raise ConfigError(f"{name} must be true or false, got {raw!r}")


def _quality(env: Mapping[str, str]) -> int:
    raw = env.get("MAX_QUALITY", "").strip().lower() or "1440"
    raw = {"2k": "1440"}.get(raw, raw).removesuffix("p")
    allowed = [str(tier) for tier in QUALITY_TIERS if tier >= 480]
    if raw not in allowed:
        raise ConfigError(f"MAX_QUALITY must be one of {', '.join(allowed)}, got {raw!r}")
    return int(raw)


@dataclass(frozen=True, slots=True)
class Settings:
    download_dir: Path = Path("/downloads")
    data_dir: Path = Path("/data")
    static_dir: Path = Path("/app/static")
    cookies_file: Path = Path("/config/cookies.txt")
    max_concurrent_jobs: int = 2
    concurrent_fragments: int = 8
    file_retention_hours: int = 72
    max_quality: int = 1440
    use_aria2c: bool = False
    basic_auth_user: str = ""
    basic_auth_password: str = ""
    rate_limit_per_minute: int = 30
    allowed_sites: tuple[str, ...] = tuple(DEFAULT_SITES.split(","))
    allow_private_networks: bool = False

    @property
    def incomplete_dir(self) -> Path:
        return self.download_dir / ".incomplete"

    @property
    def database(self) -> Path:
        return self.data_dir / "cliptron.db"

    @property
    def auth_enabled(self) -> bool:
        return bool(self.basic_auth_user and self.basic_auth_password)

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        env = os.environ if env is None else env
        user = env.get("BASIC_AUTH_USER", "")
        password = env.get("BASIC_AUTH_PASSWORD", "")
        if bool(user) != bool(password):
            # Starting without a login here would silently expose the app.
            raise ConfigError("Set both BASIC_AUTH_USER and BASIC_AUTH_PASSWORD, or neither")
        if ":" in user:
            raise ConfigError("BASIC_AUTH_USER cannot contain a colon")

        raw_sites = env.get("ALLOWED_SITES", "").strip() or DEFAULT_SITES
        sites = tuple(
            site.strip().lower().removeprefix("www.").strip(".")
            for site in raw_sites.split(",")
            if site.strip()
        )
        return cls(
            download_dir=Path(env.get("DOWNLOAD_DIR") or "/downloads"),
            data_dir=Path(env.get("DATA_DIR") or "/data"),
            static_dir=Path(env.get("STATIC_DIR") or "/app/static"),
            cookies_file=Path(env.get("COOKIES_FILE") or "/config/cookies.txt"),
            max_concurrent_jobs=_int(env, "MAX_CONCURRENT_JOBS", 2, 1, 32),
            concurrent_fragments=_int(env, "CONCURRENT_FRAGMENTS", 8, 1, 64),
            file_retention_hours=_int(env, "FILE_RETENTION_HOURS", 72, 0, 87600),
            max_quality=_quality(env),
            use_aria2c=_bool(env, "USE_ARIA2C", False),
            basic_auth_user=user,
            basic_auth_password=password,
            rate_limit_per_minute=_int(env, "RATE_LIMIT_PER_MINUTE", 30, 0, 10000),
            allowed_sites=sites,
            allow_private_networks=_bool(env, "ALLOW_PRIVATE_NETWORKS", False),
        )
