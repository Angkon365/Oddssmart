"""
The signal: an odds drift that a red card explains (spec section 5).

Everything here is pure. No network, no database, no wall clock — time is
passed in. That is deliberate: this is the part that decides whether a
paying customer gets an alert, so it has to be exercisable against fixed
inputs rather than only against a live Saturday afternoon.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Iterable, Literal

Side = Literal["home", "away"]


@dataclass(frozen=True)
class OddsSnapshot:
    """1X2 prices for one match at one moment."""

    home: float
    away: float
    draw: float | None = None

    def price(self, side: Side) -> float:
        return self.home if side == "home" else self.away


@dataclass(frozen=True)
class Reading:
    at: float                 # epoch seconds
    odds: OddsSnapshot


@dataclass(frozen=True)
class RedCard:
    """A sending-off, attributed to one side."""

    side: Side
    minute: int
    player: str | None = None

    def key(self) -> tuple[str, int]:
        return (self.side, self.minute)


@dataclass(frozen=True)
class DriftSignal:
    """A price movement large enough to be worth explaining."""

    side: Side                # the side whose position got worse
    before: float
    after: float
    pct: float                # +0.53 means the price lengthened 53%
    kind: Literal["lengthened", "opponent_shortened"]
    baseline_age: float

    @property
    def pct_label(self) -> str:
        return f"{self.pct * 100:+.0f}%"


@dataclass(frozen=True)
class Detection:
    """A drift and the red card that accounts for it."""

    drift: DriftSignal
    red_card: RedCard

    def describe(self, home_team: str, away_team: str) -> str:
        """The human sentence stored in alerts.trigger_detail."""
        team = home_team if self.drift.side == "home" else away_team
        who = "Home" if self.drift.side == "home" else "Away"
        player = f" — {self.red_card.player}" if self.red_card.player else ""
        return (
            f"{who} team red card ({team}, {self.red_card.minute}'{player}) — "
            f"{team} win odds drifted {self.drift.before:.2f} -> {self.drift.after:.2f} "
            f"({self.drift.pct_label})"
        )


class OddsHistory:
    """
    Recent prices per match, held in memory (spec section 5, step 2).

    Bounded by both age and count so a poller left running for days cannot
    grow without limit.
    """

    def __init__(self, retention_seconds: int = 900, max_readings: int = 240) -> None:
        self.retention_seconds = retention_seconds
        self.max_readings = max_readings
        self._readings: dict[str, deque[Reading]] = {}

    def record(self, key: str, odds: OddsSnapshot, now: float) -> None:
        bucket = self._readings.setdefault(key, deque(maxlen=self.max_readings))
        bucket.append(Reading(at=now, odds=odds))
        self._prune(bucket, now)

    def _prune(self, bucket: deque[Reading], now: float) -> None:
        cutoff = now - self.retention_seconds
        while bucket and bucket[0].at < cutoff:
            bucket.popleft()

    def readings(self, key: str) -> list[Reading]:
        return list(self._readings.get(key, ()))

    def latest(self, key: str) -> Reading | None:
        bucket = self._readings.get(key)
        return bucket[-1] if bucket else None

    def baseline(self, key: str, now: float, min_age: float, max_age: float) -> Reading | None:
        """
        The reading to compare against: the most recent one that is at
        least `min_age` old, provided it is not older than `max_age`.

        Taking the *newest* qualifying reading keeps the comparison tight
        around the one-to-two minute window the spec asks for. Anything
        older than max_age is refused rather than used, because a stale
        baseline turns ordinary market drift into a false alert.
        """
        bucket = self._readings.get(key)
        if not bucket:
            return None
        for reading in reversed(bucket):
            age = now - reading.at
            if age >= min_age:
                return reading if age <= max_age else None
        return None

    def forget(self, key: str) -> None:
        self._readings.pop(key, None)

    def drop_stale(self, now: float, keys_in_play: Iterable[str]) -> int:
        """Forget matches that are no longer live. Returns how many went."""
        live = set(keys_in_play)
        gone = [k for k in self._readings if k not in live]
        for key in gone:
            del self._readings[key]
        return len(gone)

    def __len__(self) -> int:
        return len(self._readings)


def detect_drift(
    history: OddsHistory,
    key: str,
    now: float,
    *,
    lengthen_threshold: float = 0.30,
    shorten_threshold: float = 0.20,
    min_age: float = 60.0,
    max_age: float = 180.0,
) -> DriftSignal | None:
    """
    Find a price movement worth explaining (spec section 5, step 3).

    Two ways in:
      * a side's win odds lengthen by at least `lengthen_threshold` —
        the market thinks something bad happened to them;
      * the opponent's odds shorten by at least `shorten_threshold`,
        which says the same thing from the other direction.

    Returns the side whose position worsened, or None.
    """
    latest = history.latest(key)
    base = history.baseline(key, now, min_age, max_age)
    if latest is None or base is None or latest.at <= base.at:
        return None

    age = latest.at - base.at
    candidates: list[DriftSignal] = []

    for side in ("home", "away"):
        other: Side = "away" if side == "home" else "home"
        before = base.odds.price(side)          # type: ignore[arg-type]
        after = latest.odds.price(side)         # type: ignore[arg-type]
        if before <= 0 or after <= 0:
            continue

        change = (after - before) / before

        # This side's price lengthened: bad news for them.
        if change >= lengthen_threshold:
            candidates.append(DriftSignal(
                side=side, before=before, after=after,       # type: ignore[arg-type]
                pct=change, kind="lengthened", baseline_age=age,
            ))
            continue

        # This side's price shortened hard: bad news for the OTHER side.
        if change <= -shorten_threshold:
            opp_before = base.odds.price(other)
            opp_after = latest.odds.price(other)
            if opp_before > 0 and opp_after > 0:
                candidates.append(DriftSignal(
                    side=other, before=opp_before, after=opp_after,
                    pct=(opp_after - opp_before) / opp_before,
                    kind="opponent_shortened", baseline_age=age,
                ))

    if not candidates:
        return None

    # A genuine lengthening is the stronger evidence, so prefer it; within
    # a kind, take the biggest move.
    candidates.sort(key=lambda c: (c.kind == "lengthened", abs(c.pct)), reverse=True)
    return candidates[0]


def correlate_red_card(
    drift: DriftSignal,
    red_cards: Iterable[RedCard],
    match_minute: int | None,
    *,
    window_minutes: int = 5,
) -> RedCard | None:
    """
    Does a red card explain this drift (spec section 5, step 4)?

    The card must be against the side whose price worsened, and recent —
    a sending-off in the 12th minute does not explain a drift at 70.
    When the match minute is unknown the most recent card for that side is
    accepted, because refusing outright would drop real alerts whenever
    the feed omits the clock.
    """
    for_side = [c for c in red_cards if c.side == drift.side]
    if not for_side:
        return None

    newest = max(for_side, key=lambda c: c.minute)
    if match_minute is None:
        return newest

    if 0 <= (match_minute - newest.minute) <= window_minutes:
        return newest
    return None


def detect(
    history: OddsHistory,
    key: str,
    now: float,
    red_cards: Iterable[RedCard],
    match_minute: int | None,
    *,
    lengthen_threshold: float = 0.30,
    shorten_threshold: float = 0.20,
    min_age: float = 60.0,
    max_age: float = 180.0,
    window_minutes: int = 5,
) -> Detection | None:
    """Drift plus a red card that accounts for it, or nothing."""
    drift = detect_drift(
        history, key, now,
        lengthen_threshold=lengthen_threshold,
        shorten_threshold=shorten_threshold,
        min_age=min_age, max_age=max_age,
    )
    if drift is None:
        return None

    card = correlate_red_card(drift, red_cards, match_minute, window_minutes=window_minutes)
    if card is None:
        return None

    return Detection(drift=drift, red_card=card)


@dataclass
class AlertCooldown:
    """
    Suppresses repeat alerts (spec section 5, step 6).

    Keyed on the match AND the specific card, so a second sending-off in
    the same match still alerts, while the same card seen on five
    consecutive polls alerts once.
    """

    minutes: int = 20
    _fired: dict[tuple[str, str, int], float] = field(default_factory=dict)

    def _key(self, match_key: str, card: RedCard) -> tuple[str, str, int]:
        return (match_key, card.side, card.minute)

    def should_fire(self, match_key: str, card: RedCard, now: float) -> bool:
        last = self._fired.get(self._key(match_key, card))
        if last is None:
            return True
        return (now - last) >= self.minutes * 60

    def record(self, match_key: str, card: RedCard, now: float) -> None:
        self._fired[self._key(match_key, card)] = now

    def prune(self, now: float) -> int:
        cutoff = now - self.minutes * 60 * 2
        gone = [k for k, at in self._fired.items() if at < cutoff]
        for key in gone:
            del self._fired[key]
        return len(gone)

    def __len__(self) -> int:
        return len(self._fired)
