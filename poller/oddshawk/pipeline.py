"""
One pass of the poller (spec section 5).

Kept apart from the loop and from every client so it can be run against
fakes: given some fixtures and some incidents, does the right alert come
out? The loop in run_poller.py does nothing except call this on a timer.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Callable, Protocol

from .config import Settings
from .db import MatchRow
from .detector import (
    AlertCooldown, Detection, OddsHistory, RedCard, detect,
)
from .matching import MatchCandidate, find_match
from .odds_api import LiveMatch
from .telegram import format_alert

log = logging.getLogger(__name__)

SPORT = "football"


class OddsSource(Protocol):
    def live_football(self) -> list[LiveMatch]: ...


class IncidentSource(Protocol):
    def live_events(self) -> list[MatchCandidate]: ...
    def red_cards(self, event_id: str) -> list[RedCard]: ...


class Notifier(Protocol):
    @property
    def configured(self) -> bool: ...
    def send(self, message: str) -> bool: ...


@dataclass
class CycleStats:
    """What one pass did — logged each cycle, and asserted on in tests."""

    matches_seen: int = 0
    with_odds: int = 0
    drifts_detected: int = 0
    alerts_fired: int = 0
    suppressed: int = 0
    unmatched: int = 0
    telegram_sent: int = 0
    errors: int = 0

    def summary(self) -> str:
        return (
            f"{self.matches_seen} live, {self.with_odds} priced, "
            f"{self.drifts_detected} drifts, {self.alerts_fired} alerts "
            f"({self.suppressed} suppressed, {self.unmatched} unmatched, "
            f"{self.errors} errors)"
        )


@dataclass
class Poller:
    """Holds the state that has to survive between passes."""

    settings: Settings
    odds_source: OddsSource
    incidents: IncidentSource
    database: object | None = None          # Database, or None in dry-run
    notifier: Notifier | None = None
    clock: Callable[[], float] = field(default=lambda: 0.0)

    history: OddsHistory = field(init=False)
    cooldown: AlertCooldown = field(init=False)
    _sofascore_ids: dict[str, str] = field(default_factory=dict, init=False)
    _unmatchable: set[str] = field(default_factory=set, init=False)

    def __post_init__(self) -> None:
        self.history = OddsHistory(
            retention_seconds=self.settings.history_retention_seconds
        )
        self.cooldown = AlertCooldown(minutes=self.settings.cooldown_minutes)

    # -----------------------------------------------------------------
    # Provider linking
    # -----------------------------------------------------------------

    def _sofascore_id_for(
        self, match: LiveMatch, candidates: Callable[[], list[MatchCandidate]]
    ) -> str | None:
        """
        The Sofascore event id for an Odds-API fixture.

        Cached both ways: successful links are remembered, and so are
        fixtures that could not be linked, so the poller does not redo
        the same hopeless comparison on every pass.

        `candidates` is a callable, not a list, so both caches are
        consulted BEFORE any fetch happens. Passing an already-fetched
        list would have an unlinkable fixture pulling Sofascore's entire
        fixture list once every forty-five seconds for the whole match.
        """
        cached = self._sofascore_ids.get(match.event_id)
        if cached is not None:
            return cached
        if match.event_id in self._unmatchable:
            return None

        available = candidates()
        if not available:
            # Nothing to match against. That usually means Sofascore was
            # unreachable this cycle, so do NOT blacklist the fixture —
            # a transient outage must not silence it for the whole match.
            return None

        found = find_match(
            MatchCandidate(
                event_id=match.event_id,
                home_team=match.home_team,
                away_team=match.away_team,
                kickoff_utc=match.kickoff_utc,
            ),
            available,
        )
        if found is None:
            self._unmatchable.add(match.event_id)
            log.debug("No Sofascore fixture for %s vs %s",
                      match.home_team, match.away_team)
            return None

        self._sofascore_ids[match.event_id] = found.event_id
        return found.event_id

    # -----------------------------------------------------------------
    # A single pass
    # -----------------------------------------------------------------

    def run_cycle(self) -> CycleStats:
        stats = CycleStats()
        now = self.clock()

        matches = self.odds_source.live_football()
        stats.matches_seen = len(matches)
        if not matches:
            # An empty response is far more often a feed hiccup than every
            # match in the world ending at once, so price history is kept
            # rather than discarded — throwing away the baselines would
            # cost the next alert. The retention window still bounds it.
            return stats

        # Sofascore's fixture list is fetched at most once per pass, and
        # only if something actually needs linking. Most passes see no
        # drift at all, so most passes never call it — the list is only
        # needed to tie a DRIFTING fixture to an incident feed.
        cached_candidates: list[MatchCandidate] | None = None

        def candidates() -> list[MatchCandidate]:
            nonlocal cached_candidates
            if cached_candidates is None:
                cached_candidates = self.incidents.live_events()
            return cached_candidates

        live_keys = []

        for match in matches:
            live_keys.append(match.key)

            if match.odds is None:
                continue
            stats.with_odds += 1
            self.history.record(match.key, match.odds, now)

            detection_input = self._detect(match, now, candidates)
            if detection_input is None:
                continue

            detection, red_cards = detection_input
            stats.drifts_detected += 1

            try:
                fired = self._fire(match, detection, red_cards, now)
            except Exception as exc:  # noqa: BLE001 - one bad alert must not stop the pass
                stats.errors += 1
                log.exception("Failed to record an alert for %s vs %s: %s",
                              match.home_team, match.away_team, exc)
                continue

            if fired:
                stats.alerts_fired += 1
                if fired.telegram_sent:
                    stats.telegram_sent += 1
            else:
                stats.suppressed += 1

        # Forget matches that have finished, and prune the cooldown.
        self.history.drop_stale(now, live_keys)
        self.cooldown.prune(now)
        stats.unmatched = len(self._unmatchable)

        return stats

    def _detect(
        self, match: LiveMatch, now: float,
        candidates: Callable[[], list[MatchCandidate]],
    ) -> tuple[Detection, list[RedCard]] | None:
        """Drift plus a red card that explains it, or nothing."""
        # Cheap check first: no drift means Sofascore is never called.
        from .detector import detect_drift

        drift = detect_drift(
            self.history, match.key, now,
            lengthen_threshold=self.settings.lengthen_threshold,
            shorten_threshold=self.settings.shorten_threshold,
            min_age=self.settings.lookback_min_seconds,
            max_age=self.settings.lookback_max_seconds,
        )
        if drift is None:
            return None

        sofascore_id = self._sofascore_id_for(match, candidates)
        if sofascore_id is None:
            return None

        red_cards = self.incidents.red_cards(sofascore_id)
        if not red_cards:
            return None

        detection = detect(
            self.history, match.key, now, red_cards, match.minute,
            lengthen_threshold=self.settings.lengthen_threshold,
            shorten_threshold=self.settings.shorten_threshold,
            min_age=self.settings.lookback_min_seconds,
            max_age=self.settings.lookback_max_seconds,
            window_minutes=self.settings.red_card_window_minutes,
        )
        return (detection, red_cards) if detection else None

    def _fire(
        self, match: LiveMatch, detection: Detection, red_cards: list[RedCard], now: float
    ) -> "FiredAlert | None":
        """Write and post an alert, unless it has already been sent."""
        card = detection.red_card

        if not self.cooldown.should_fire(match.key, card, now):
            log.debug("Cooldown suppressed %s vs %s (%s %d')",
                      match.home_team, match.away_team, card.side, card.minute)
            return None

        detail = detection.describe(match.home_team, match.away_team)

        # Claim the cooldown before doing anything slow. If the database
        # write or the Telegram post is what takes the time, a second
        # pass starting meanwhile must not fire the same alert again.
        self.cooldown.record(match.key, card, now)

        match_id: int | None = None
        alert_id: int | None = None

        if self.database is not None and not self.settings.dry_run:
            # Survives a restart, which the in-memory cooldown does not.
            if self.database.recent_alert_exists(   # type: ignore[attr-defined]
                SPORT, match.event_id, card.minute, self.settings.cooldown_minutes
            ):
                log.debug("An equivalent alert is already in the database; skipping")
                return None

            match_id = self.database.upsert_match(MatchRow(   # type: ignore[attr-defined]
                sport=SPORT,
                external_id=match.event_id,
                league=match.league,
                home_team=match.home_team,
                away_team=match.away_team,
                status=match.status,
                home_score=match.home_score,
                away_score=match.away_score,
                minute=match.minute,
                home_red_cards=sum(1 for c in red_cards if c.side == "home"),
                away_red_cards=sum(1 for c in red_cards if c.side == "away"),
            ))
            alert_id = self.database.insert_alert(   # type: ignore[attr-defined]
                sport=SPORT,
                match_id=match_id,
                home_team=match.home_team,
                away_team=match.away_team,
                league=match.league,
                minute=match.minute,
                score=match.score,
                trigger_detail=detail,
                odds_before=detection.drift.before,
                odds_after=detection.drift.after,
            )

        log.info(
            "ALERT %s %s %s | %s",
            match.home_team, match.score, match.away_team, detail,
        )

        # Telegram is best-effort: a failure here must not undo the alert
        # that paying customers can already see on the dashboard.
        sent = False
        if self.notifier is not None and self.notifier.configured and not self.settings.dry_run:
            sent = self.notifier.send(format_alert(
                home_team=match.home_team,
                away_team=match.away_team,
                league=match.league,
                minute=match.minute,
                score=match.score,
                detail=detail,
                odds_before=detection.drift.before,
                odds_after=detection.drift.after,
            ))

        return FiredAlert(alert_id=alert_id, match_id=match_id,
                          detail=detail, telegram_sent=sent)


@dataclass(frozen=True)
class FiredAlert:
    alert_id: int | None
    match_id: int | None
    detail: str
    telegram_sent: bool
