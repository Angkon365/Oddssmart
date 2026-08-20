"""
Sofascore client — live fixtures and their incident feeds.

Used to answer the one question that turns an odds drift into a signal:
did somebody just get sent off, and for which side (spec section 5,
step 4).
"""
from __future__ import annotations

import logging
from typing import Any

from .detector import RedCard
from .http import HttpClient
from .matching import MatchCandidate

log = logging.getLogger(__name__)

# Sofascore marks a straight red as "red" and a second yellow as
# "yellowRed". Both put the team down to ten, so both count.
_RED_CARD_CLASSES = {"red", "yellowred"}


def parse_red_cards(payload: Any) -> list[RedCard]:
    """
    Pull the sendings-off out of an incidents response.

    Anything unrecognised is skipped rather than guessed at: inventing a
    red card fires a false alert to every paying customer.
    """
    if isinstance(payload, dict):
        incidents = payload.get("incidents")
    elif isinstance(payload, list):
        incidents = payload
    else:
        incidents = None

    if not isinstance(incidents, list):
        return []

    cards: list[RedCard] = []
    for incident in incidents:
        if not isinstance(incident, dict):
            continue
        if str(incident.get("incidentType", "")).lower() != "card":
            continue

        card_class = str(
            incident.get("incidentClass") or incident.get("cardType") or ""
        ).replace("_", "").replace("-", "").lower()
        if card_class not in _RED_CARD_CLASSES:
            continue

        is_home = incident.get("isHome")
        if not isinstance(is_home, bool):
            # Without a side the card cannot be attributed, and a card
            # attributed to the wrong team is worse than none at all.
            continue

        minute = incident.get("time")
        try:
            minute = int(minute)
        except (TypeError, ValueError):
            continue
        # Stoppage time arrives separately.
        added = incident.get("addedTime")
        if isinstance(added, int):
            minute += added

        player = incident.get("player")
        name = player.get("name") if isinstance(player, dict) else None
        if not name:
            name = incident.get("playerName")

        cards.append(RedCard(
            side="home" if is_home else "away",
            minute=minute,
            player=str(name) if name else None,
        ))

    return cards


def parse_events(payload: Any) -> list[MatchCandidate]:
    """Live fixtures, as candidates for matching against Odds-API."""
    events = payload.get("events") if isinstance(payload, dict) else payload
    if not isinstance(events, list):
        return []

    candidates: list[MatchCandidate] = []
    for event in events:
        if not isinstance(event, dict):
            continue
        home = (event.get("homeTeam") or {}).get("name")
        away = (event.get("awayTeam") or {}).get("name")
        event_id = event.get("id")
        if not (home and away and event_id):
            continue

        start = event.get("startTimestamp")
        candidates.append(MatchCandidate(
            event_id=str(event_id),
            home_team=str(home),
            away_team=str(away),
            kickoff_utc=float(start) if isinstance(start, (int, float)) else None,
        ))
    return candidates


def parse_minute(payload: Any) -> int | None:
    """Current match minute from an event payload, when it is offered."""
    if not isinstance(payload, dict):
        return None
    event = payload.get("event") if isinstance(payload.get("event"), dict) else payload
    for key in ("currentPeriodStartTimestamp", "time"):
        block = event.get(key)
        if isinstance(block, dict):
            for field in ("currentTime", "minute", "played"):
                value = block.get(field)
                if isinstance(value, (int, float)):
                    return int(value)
    minute = event.get("minute")
    return int(minute) if isinstance(minute, (int, float)) else None


class SofascoreClient:
    """Live football events and their incidents."""

    def __init__(self, base_url: str, http: HttpClient | None = None) -> None:
        self.base_url = base_url.rstrip("/")
        self.http = http or HttpClient()

    def live_events(self) -> list[MatchCandidate]:
        payload = self.http.get_json(f"{self.base_url}/sport/football/events/live")
        events = parse_events(payload)
        log.debug("Sofascore returned %d live events", len(events))
        return events

    def red_cards(self, event_id: str) -> list[RedCard]:
        payload = self.http.get_json(f"{self.base_url}/event/{event_id}/incidents")
        return parse_red_cards(payload)
