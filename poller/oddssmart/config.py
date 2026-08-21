"""
Configuration for the poller.

Reads the same .env the website uses (spec section 5), so the database
credentials are defined once. The file lives at the project root, outside
the web root, and is never committed.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def find_env_file(start: Path | None = None) -> Path | None:
    """Walk upward looking for a .env, so the poller runs from anywhere."""
    here = (start or Path(__file__).resolve()).parent
    for candidate in [here, *here.parents]:
        env = candidate / ".env"
        if env.is_file():
            return env
    return None


def load_env(path: Path | None = None) -> dict[str, str]:
    """
    Parse a .env into a dict.

    Deliberately mirrors the PHP loader's rules so both halves of the
    system read the same file the same way: KEY=VALUE, # comments,
    optional surrounding quotes, and a trailing ' #' comment stripped
    only when the value is unquoted.
    """
    path = path or find_env_file()
    if path is None or not path.is_file():
        return {}

    values: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()

        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        elif " #" in value:
            value = value[: value.index(" #")].rstrip()

        values[key] = value
    return values


@dataclass(frozen=True)
class Settings:
    """Everything the poller needs, resolved once at start-up."""

    # --- Database (shared with the website) ---------------------------
    db_host: str = "localhost"
    db_port: int = 3306
    db_name: str = ""
    db_user: str = ""
    db_pass: str = ""

    # --- Upstream data ------------------------------------------------
    odds_api_key: str = ""
    odds_api_base: str = "https://api.the-odds-api.com/v4"
    sofascore_base: str = "https://api.sofascore.com/api/v1"

    # Which competitions to poll. This is deliberately a list rather than
    # "everything", because the odds API bills a credit per league per
    # request — polling all 47 football competitions every minute would
    # spend a month's allowance in well under a day.
    odds_leagues: tuple[str, ...] = ("soccer_epl",)
    odds_regions: str = "uk"
    odds_markets: str = "h2h"

    # Pin a single bookmaker, or leave blank to use the median across all
    # of them. Consistency is what matters: the detector compares a price
    # now against the same price a minute ago, so a number that changes
    # because the SOURCE changed looks exactly like a real market move.
    odds_bookmaker: str = ""

    # --- Telegram -----------------------------------------------------
    telegram_token: str = ""
    telegram_group_id: str = ""

    # --- Loop behaviour -----------------------------------------------
    poll_interval_seconds: int = 45      # spec section 5: every 30-60s
    lookback_min_seconds: int = 60       # compare against 1-2 minutes ago
    lookback_max_seconds: int = 180
    lengthen_threshold: float = 0.30     # +30% drift = the signal
    shorten_threshold: float = 0.20      # opponent shortening sharply
    red_card_window_minutes: int = 5     # card must be recent to correlate
    cooldown_minutes: int = 20           # spec section 5
    history_retention_seconds: int = 900

    # --- Operational ---------------------------------------------------
    dry_run: bool = False                # detect and log, write nothing
    log_level: str = "INFO"

    @property
    def telegram_configured(self) -> bool:
        return bool(self.telegram_token and self.telegram_group_id)

    @property
    def db_configured(self) -> bool:
        return bool(self.db_name and self.db_user)

    def missing_required(self) -> list[str]:
        """Names of settings the poller cannot run without."""
        missing = []
        if not self.odds_api_key:
            missing.append("ODDS_API_KEY")
        if not self.db_name:
            missing.append("DB_NAME")
        if not self.db_user:
            missing.append("DB_USER")
        return missing


def _int(values: dict[str, str], key: str, default: int) -> int:
    try:
        return int(values.get(key, "") or default)
    except (TypeError, ValueError):
        return default


def _float(values: dict[str, str], key: str, default: float) -> float:
    try:
        return float(values.get(key, "") or default)
    except (TypeError, ValueError):
        return default


def _leagues(values: dict[str, str], key: str, default: tuple[str, ...]) -> tuple[str, ...]:
    """Comma-separated competition keys, e.g. soccer_epl,soccer_efl_champ."""
    raw = values.get(key, "")
    parsed = tuple(part.strip() for part in raw.split(",") if part.strip())
    return parsed or default


def _bool(values: dict[str, str], key: str, default: bool) -> bool:
    raw = values.get(key)
    if raw is None or raw == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def load_settings(env_path: Path | None = None) -> Settings:
    """
    Build Settings from .env, letting real environment variables win.

    Environment overrides matter for deployment: systemd or a container
    can set DB_PASS without the value ever touching a file on disk.
    """
    values = load_env(env_path)
    values = {**values, **{k: v for k, v in os.environ.items() if k in _KNOWN_KEYS}}

    return Settings(
        db_host=values.get("DB_HOST", "localhost") or "localhost",
        db_port=_int(values, "DB_PORT", 3306),
        db_name=values.get("DB_NAME", ""),
        db_user=values.get("DB_USER", ""),
        db_pass=values.get("DB_PASS", ""),
        odds_api_key=values.get("ODDS_API_KEY", ""),
        odds_api_base=values.get("ODDS_API_BASE", "https://api.the-odds-api.com/v4"),
        odds_leagues=_leagues(values, "ODDS_LEAGUES", ("soccer_epl",)),
        odds_regions=values.get("ODDS_REGIONS", "uk") or "uk",
        odds_markets=values.get("ODDS_MARKETS", "h2h") or "h2h",
        odds_bookmaker=values.get("ODDS_BOOKMAKER", ""),
        sofascore_base=values.get("SOFASCORE_BASE", "https://api.sofascore.com/api/v1"),
        telegram_token=values.get("TELEGRAM_TOKEN", ""),
        telegram_group_id=values.get("TELEGRAM_GROUP_ID", ""),
        poll_interval_seconds=_int(values, "POLL_INTERVAL_SECONDS", 45),
        lookback_min_seconds=_int(values, "LOOKBACK_MIN_SECONDS", 60),
        lookback_max_seconds=_int(values, "LOOKBACK_MAX_SECONDS", 180),
        lengthen_threshold=_float(values, "LENGTHEN_THRESHOLD", 0.30),
        shorten_threshold=_float(values, "SHORTEN_THRESHOLD", 0.20),
        red_card_window_minutes=_int(values, "RED_CARD_WINDOW_MINUTES", 5),
        cooldown_minutes=_int(values, "COOLDOWN_MINUTES", 20),
        history_retention_seconds=_int(values, "HISTORY_RETENTION_SECONDS", 900),
        dry_run=_bool(values, "POLLER_DRY_RUN", False),
        log_level=values.get("POLLER_LOG_LEVEL", "INFO") or "INFO",
    )


_KNOWN_KEYS = {
    "DB_HOST", "DB_PORT", "DB_NAME", "DB_USER", "DB_PASS",
    "ODDS_API_KEY", "ODDS_API_BASE", "SOFASCORE_BASE",
    "ODDS_LEAGUES", "ODDS_REGIONS", "ODDS_MARKETS", "ODDS_BOOKMAKER",
    "TELEGRAM_TOKEN", "TELEGRAM_GROUP_ID",
    "POLL_INTERVAL_SECONDS", "LOOKBACK_MIN_SECONDS", "LOOKBACK_MAX_SECONDS",
    "LENGTHEN_THRESHOLD", "SHORTEN_THRESHOLD", "RED_CARD_WINDOW_MINUTES",
    "COOLDOWN_MINUTES", "HISTORY_RETENTION_SECONDS",
    "POLLER_DRY_RUN", "POLLER_LOG_LEVEL",
}
