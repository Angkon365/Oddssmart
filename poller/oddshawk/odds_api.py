"""
the-odds-api.com v4 client — live football fixtures and their 1X2 prices.

Written against a confirmed live response, not a guess. The shape below
was captured from a Brazil Série B match 40 minutes into play, with 16
bookmakers quoting and prices updating every few seconds:

    GET /v4/sports/{league}/odds?regions=uk&markets=h2h&oddsFormat=decimal

    [{"id": "...", "commence_time": "2026-08-20T22:28:00Z",
      "home_team": "Athletic Club (MG)",
      "away_team": "Clube de Regatas Brasil",
      "bookmakers": [{"key": "virginbet", "last_update": "...",
        "markets": [{"key": "h2h", "outcomes": [
          {"name": "Athletic Club (MG)", "price": 5.8},
          {"name": "Clube de Regatas Brasil", "price": 1.52},
          {"name": "Draw", "price": 3.35}]}]}]}]

Two things about this API drive the design.

Outcomes are keyed by TEAM NAME, not by home/away, so they have to be
mapped back using the event's own home_team and away_team. Anything that
matches neither, and is not the draw, is ignored rather than guessed at.

Requests cost credits — one per league per call — so the client polls a
configured list of competitions rather than everything, and filters to
matches that have actually kicked off.
"""
from __future__ import annotations

import logging
import statistics
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from .detector import OddsSnapshot
from .http import HttpClient

log = logging.getLogger(__name__)

DEFAULT_BASE_URL = "https://api.the-odds-api.com/v4"


@dataclass(frozen=True)
class LiveMatch:
    """One fixture with its current prices."""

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
    bookmaker_count: int = 0

    @property
    def key(self) -> str:
        return f"football:{self.event_id}"

    @property
    def score(self) -> str:
        return f"{self.home_score}-{self.away_score}"


def parse_kickoff(value: Any) -> float | None:
    """RFC 3339 commence_time to epoch seconds."""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.timestamp()


def _price(value: Any) -> float | None:
    try:
        price = float(value)
    except (TypeError, ValueError):
        return None
    return price if price > 1.0 else None


def extract_prices(
    event: dict[str, Any],
    *,
    preferred_bookmaker: str | None = None,
) -> tuple[OddsSnapshot | None, int]:
    """
    Reduce an event's bookmakers to one set of 1X2 prices.

    Returns the snapshot and how many bookmakers contributed.

    Consistency between polls matters more than which price is used: the
    detector compares a price now against the same price a minute ago, so
    a number that jumps because the *source* changed would look exactly
    like a real market move.

    With a named bookmaker, that one is used throughout. Without one, the
    median across all quoting books is taken — steady enough that a
    single book dropping in or out barely moves it, and not hostage to
    one slow feed.
    """
    home_name = str(event.get("home_team") or "")
    away_name = str(event.get("away_team") or "")
    if not home_name or not away_name:
        return None, 0

    books = event.get("bookmakers") or []
    if not isinstance(books, list) or not books:
        return None, 0

    if preferred_bookmaker:
        books = [b for b in books
                 if isinstance(b, dict) and b.get("key") == preferred_bookmaker]
        if not books:
            return None, 0

    home_prices: list[float] = []
    away_prices: list[float] = []
    draw_prices: list[float] = []
    contributing = 0

    for book in books:
        if not isinstance(book, dict):
            continue
        market = next(
            (m for m in (book.get("markets") or [])
             if isinstance(m, dict) and m.get("key") == "h2h"),
            None,
        )
        if market is None:
            continue

        home = away = draw = None
        for outcome in market.get("outcomes") or []:
            if not isinstance(outcome, dict):
                continue
            name = str(outcome.get("name") or "")
            price = _price(outcome.get("price"))
            if price is None:
                continue
            if name == home_name:
                home = price
            elif name == away_name:
                away = price
            elif name.lower() == "draw":
                draw = price
            # Anything else belongs to a market we did not ask for.

        # Both sides or nothing: a half-read book would skew the median.
        if home is not None and away is not None:
            home_prices.append(home)
            away_prices.append(away)
            if draw is not None:
                draw_prices.append(draw)
            contributing += 1

    if not home_prices:
        return None, 0

    return (
        OddsSnapshot(
            home=round(statistics.median(home_prices), 3),
            away=round(statistics.median(away_prices), 3),
            draw=round(statistics.median(draw_prices), 3) if draw_prices else None,
        ),
        contributing,
    )


def parse_event(
    raw: dict[str, Any],
    *,
    now: float,
    preferred_bookmaker: str | None = None,
    live_only: bool = True,
) -> LiveMatch | None:
    """
    One fixture, or None when it is unusable or not yet under way.

    The odds feed returns upcoming and live events together, so kickoff
    time is what separates them — there is no status field to read.
    """
    event_id = raw.get("id")
    home = raw.get("home_team")
    away = raw.get("away_team")
    if not event_id or not home or not away:
        return None

    kickoff = parse_kickoff(raw.get("commence_time"))
    started = kickoff is not None and kickoff <= now
    if live_only and not started:
        return None

    odds, book_count = extract_prices(raw, preferred_bookmaker=preferred_bookmaker)

    return LiveMatch(
        event_id=str(event_id),
        home_team=str(home),
        away_team=str(away),
        league=raw.get("sport_title") or raw.get("sport_key"),
        odds=odds,
        kickoff_utc=kickoff,
        minute=None,          # this feed carries no clock; Sofascore supplies it
        status="live" if started else "upcoming",
        bookmaker_count=book_count,
    )


def extract_matches(
    payload: Any,
    *,
    now: float,
    preferred_bookmaker: str | None = None,
    live_only: bool = True,
) -> list[LiveMatch]:
    """Every usable fixture in one league's odds response."""
    if not isinstance(payload, list):
        return []
    matches = []
    for raw in payload:
        if isinstance(raw, dict):
            parsed = parse_event(raw, now=now,
                                 preferred_bookmaker=preferred_bookmaker,
                                 live_only=live_only)
            if parsed is not None:
                matches.append(parsed)
    return matches


class OddsApiClient:
    """
    Live football odds, one request per configured league.

    Each request costs a credit, so the league list is deliberate rather
    than "everything available" — polling all 47 competitions every
    minute would burn a month's allowance in under a day.
    """

    def __init__(
        self,
        api_key: str,
        base_url: str = DEFAULT_BASE_URL,
        http: HttpClient | None = None,
        *,
        leagues: list[str] | None = None,
        regions: str = "uk",
        markets: str = "h2h",
        preferred_bookmaker: str | None = None,
        clock=None,
    ) -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.http = http or HttpClient()
        self.leagues = leagues or ["soccer_epl"]
        self.regions = regions
        self.markets = markets
        self.preferred_bookmaker = preferred_bookmaker or None
        self._clock = clock
        self.credits_remaining: int | None = None

    def _now(self) -> float:
        if self._clock is not None:
            return self._clock()
        return datetime.now(timezone.utc).timestamp()

    def live_football(self) -> list[LiveMatch]:
        """In-play fixtures across every configured league."""
        now = self._now()
        found: list[LiveMatch] = []

        for league in self.leagues:
            payload = self.http.get_json(
                f"{self.base_url}/sports/{league}/odds",
                params={
                    "apiKey": self.api_key,
                    "regions": self.regions,
                    "markets": self.markets,
                    "oddsFormat": "decimal",
                },
            )
            if payload is None:
                log.warning("No odds returned for %s", league)
                continue

            league_matches = extract_matches(
                payload, now=now,
                preferred_bookmaker=self.preferred_bookmaker,
                live_only=True,
            )
            log.debug("%s: %d in-play of %d events", league,
                      len(league_matches),
                      len(payload) if isinstance(payload, list) else 0)
            found.extend(league_matches)

        return found
