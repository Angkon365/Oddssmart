"""
Odds-API.io client — live football matches and their 1X2 prices.

IMPORTANT, and stated plainly: the response shape below was written
without an API key to test against, so the endpoint path and field names
are best-effort and MUST be confirmed against Odds-API.io's own
documentation before going live. See poller/README.md.

The parser is deliberately forgiving — it accepts several plausible
shapes and several spellings of the same field — and it is isolated from
everything else, so correcting it is a change to this file alone. The
detection logic consumes LiveMatch objects and never sees the raw JSON.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from .detector import OddsSnapshot
from .http import HttpClient

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class LiveMatch:
    """One live fixture with its current prices."""

    event_id: str
    home_team: str
    away_team: str
    league: str | None
    odds: OddsSnapshot | None
    kickoff_utc: float | None = None
    minute: int | None = None
    home_score: int = 0
    away_score: int = 0
    status: str = "live"

    @property
    def key(self) -> str:
        return f"football:{self.event_id}"

    @property
    def score(self) -> str:
        return f"{self.home_score}-{self.away_score}"


def _first(payload: dict[str, Any], *names: str) -> Any:
    """First present, non-empty value among several possible field names."""
    for name in names:
        if name in payload and payload[name] not in (None, "", []):
            return payload[name]
    return None


def _to_float(value: Any) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if result > 0 else None


def _to_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _to_epoch(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        # Milliseconds are common; seconds since 1970 are not 13 digits.
        return float(value) / 1000.0 if value > 1e11 else float(value)
    if isinstance(value, str):
        text = value.strip().replace("Z", "+00:00")
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.timestamp()
    return None


def parse_odds(raw: Any) -> OddsSnapshot | None:
    """
    Pull home/draw/away prices out of whatever shape the feed uses.

    Handles a flat dict of names, a bookmaker->markets->outcomes tree, and
    a plain three-element list.
    """
    if raw is None:
        return None

    if isinstance(raw, dict):
        home = _to_float(_first(raw, "home", "home_odds", "homeOdds", "1", "team1"))
        away = _to_float(_first(raw, "away", "away_odds", "awayOdds", "2", "team2"))
        draw = _to_float(_first(raw, "draw", "draw_odds", "drawOdds", "X", "x"))
        if home and away:
            return OddsSnapshot(home=home, away=away, draw=draw)

        # A markets/outcomes tree.
        markets = _first(raw, "markets", "bookmakers", "odds")
        if markets is not None:
            return parse_odds(markets)

    if isinstance(raw, list):
        # A bookmaker list: take the first entry that yields a full set.
        for entry in raw:
            parsed = parse_odds(entry)
            if parsed is not None:
                return parsed

        prices = [_to_float(v) for v in raw]
        if len(prices) >= 3 and prices[0] and prices[2]:
            return OddsSnapshot(home=prices[0], away=prices[2], draw=prices[1])

    return None


def parse_match(raw: dict[str, Any]) -> LiveMatch | None:
    """One fixture, or None when the essentials are missing."""
    event_id = _first(raw, "id", "event_id", "eventId", "match_id", "fixture_id")
    home = _first(raw, "home_team", "homeTeam", "home", "team_home", "localteam")
    away = _first(raw, "away_team", "awayTeam", "away", "team_away", "visitorteam")

    if isinstance(home, dict):
        home = _first(home, "name", "team_name", "title")
    if isinstance(away, dict):
        away = _first(away, "name", "team_name", "title")

    if not event_id or not home or not away:
        return None

    odds_raw = _first(raw, "odds", "markets", "bookmakers", "prices")

    return LiveMatch(
        event_id=str(event_id),
        home_team=str(home),
        away_team=str(away),
        league=(lambda v: _first(v, "name", "title") if isinstance(v, dict) else v)(
            _first(raw, "league", "competition", "tournament", "league_name")
        ),
        odds=parse_odds(odds_raw),
        kickoff_utc=_to_epoch(_first(raw, "commence_time", "start_time", "startTime",
                                     "kickoff", "date")),
        minute=(lambda v: _to_int(v, 0) if v is not None else None)(
            _first(raw, "minute", "elapsed", "match_minute", "time_elapsed")
        ),
        home_score=_to_int(_first(raw, "home_score", "homeScore", "score_home"), 0),
        away_score=_to_int(_first(raw, "away_score", "awayScore", "score_away"), 0),
        status=str(_first(raw, "status", "state") or "live"),
    )


def extract_matches(payload: Any) -> list[LiveMatch]:
    """Find the list of fixtures wherever the response puts it."""
    if payload is None:
        return []

    rows: Any = payload
    if isinstance(payload, dict):
        for name in ("data", "matches", "events", "results", "response", "fixtures"):
            if isinstance(payload.get(name), list):
                rows = payload[name]
                break
        else:
            rows = [payload] if _first(payload, "id", "event_id") else []

    if not isinstance(rows, list):
        return []

    matches = []
    for row in rows:
        if isinstance(row, dict):
            parsed = parse_match(row)
            if parsed is not None:
                matches.append(parsed)
    return matches


class OddsApiClient:
    """Live football fixtures and prices."""

    def __init__(self, api_key: str, base_url: str, http: HttpClient | None = None) -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.http = http or HttpClient()

    def live_football(self) -> list[LiveMatch]:
        payload = self.http.get_json(
            f"{self.base_url}/matches",
            params={"sport": "football", "live": "true", "apiKey": self.api_key},
            headers={"Accept": "application/json"},
        )
        matches = extract_matches(payload)
        log.debug("Odds-API returned %d live football matches", len(matches))
        return matches
