"""
A full pass of the poller, driven by fakes.

The point is to exercise the real orchestration — history, linking,
correlation, cooldown, database writes, Telegram — while controlling
exactly what the two upstream feeds say and what time it is.
"""
from dataclasses import replace

import pytest

from oddssmart.config import Settings
from oddssmart.detector import OddsSnapshot, RedCard
from oddssmart.matching import MatchCandidate
from oddssmart.odds_api import LiveMatch
from oddssmart.pipeline import Poller

T0 = 1_000_000.0


class FakeClock:
    def __init__(self, start=T0):
        self.now = start

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


class FakeOdds:
    def __init__(self, matches=None):
        self.matches = matches or []
        self.calls = 0

    def live_football(self):
        self.calls += 1
        return list(self.matches)


class FakeIncidents:
    def __init__(self, events=None, cards=None):
        self.events = events or []
        self.cards = cards or {}
        self.event_calls = 0
        self.card_calls = 0

    def live_events(self):
        self.event_calls += 1
        return list(self.events)

    def red_cards(self, event_id):
        self.card_calls += 1
        return list(self.cards.get(event_id, []))


class FakeNotifier:
    def __init__(self, configured=True, succeeds=True):
        self._configured = configured
        self.succeeds = succeeds
        self.sent = []

    @property
    def configured(self):
        return self._configured

    def send(self, message):
        self.sent.append(message)
        return self.succeeds


class FakeDatabase:
    def __init__(self, existing=False):
        self.matches = []
        self.alerts = []
        self.existing = existing
        self._next_id = 100

    def recent_alert_exists(self, sport, external_id, minute, within_minutes):
        return self.existing

    def upsert_match(self, row):
        self.matches.append(row)
        self._next_id += 1
        return self._next_id

    def insert_alert(self, **kwargs):
        self.alerts.append(kwargs)
        return len(self.alerts)


def make_match(odds_home=2.00, odds_away=3.10, minute=58, event_id="odds-1"):
    return LiveMatch(
        event_id=event_id,
        home_team="Brighton",
        away_team="Aston Villa",
        league="Premier League",
        odds=OddsSnapshot(home=odds_home, away=odds_away),
        minute=minute,
        home_score=1,
        away_score=1,
    )


def build(*, cards=None, existing=False, notifier=None, settings=None):
    clock = FakeClock()
    odds = FakeOdds([make_match()])
    incidents = FakeIncidents(
        events=[MatchCandidate("sofa-7", "Brighton & Hove Albion", "Aston Villa")],
        cards=cards or {},
    )
    database = FakeDatabase(existing=existing)
    poller = Poller(
        settings=settings or Settings(db_name="x", db_user="y"),
        odds_source=odds,
        incidents=incidents,
        database=database,
        notifier=notifier if notifier is not None else FakeNotifier(),
        clock=clock,
    )
    return poller, clock, odds, incidents, database


# --------------------------------------------------------------- cycles

def test_a_quiet_first_pass_only_records_prices():
    poller, _, _, incidents, database = build()
    stats = poller.run_cycle()
    assert stats.matches_seen == 1
    assert stats.with_odds == 1
    assert stats.alerts_fired == 0
    assert database.alerts == []
    # No drift yet, so Sofascore's incident feed is never queried.
    assert incidents.card_calls == 0


def test_a_red_card_drop_fires_an_alert():
    poller, clock, odds, incidents, database = build(
        cards={"sofa-7": [RedCard("away", 56, "J. Smith")]}
    )
    poller.run_cycle()                       # baseline at 3.10
    clock.advance(90)
    odds.matches = [make_match(odds_away=4.75)]
    stats = poller.run_cycle()

    assert stats.alerts_fired == 1
    assert len(database.alerts) == 1
    alert = database.alerts[0]
    assert alert["home_team"] == "Brighton"
    assert alert["odds_before"] == 3.10
    assert alert["odds_after"] == 4.75
    assert alert["score"] == "1-1"
    assert "Aston Villa win odds drifted 3.10 -> 4.75 (+53%)" in alert["trigger_detail"]


def test_the_match_row_records_the_red_card_count():
    poller, clock, odds, _, database = build(
        cards={"sofa-7": [RedCard("away", 56)]}
    )
    poller.run_cycle()
    clock.advance(90)
    odds.matches = [make_match(odds_away=4.75)]
    poller.run_cycle()

    row = database.matches[-1]
    assert row.away_red_cards == 1 and row.home_red_cards == 0
    assert row.external_id == "odds-1" and row.sport == "football"


def test_telegram_receives_the_alert():
    notifier = FakeNotifier()
    poller, clock, odds, _, _ = build(
        cards={"sofa-7": [RedCard("away", 56)]}, notifier=notifier
    )
    poller.run_cycle()
    clock.advance(90)
    odds.matches = [make_match(odds_away=4.75)]
    poller.run_cycle()

    assert len(notifier.sent) == 1
    assert "RED CARD ODDS DROP" in notifier.sent[0]


def test_a_telegram_failure_does_not_lose_the_alert():
    # Paying customers are on the dashboard; Telegram is the free channel.
    notifier = FakeNotifier(succeeds=False)
    poller, clock, odds, _, database = build(
        cards={"sofa-7": [RedCard("away", 56)]}, notifier=notifier
    )
    poller.run_cycle()
    clock.advance(90)
    odds.matches = [make_match(odds_away=4.75)]
    stats = poller.run_cycle()

    assert len(database.alerts) == 1
    assert stats.alerts_fired == 1
    assert stats.telegram_sent == 0


def test_the_same_card_does_not_alert_twice():
    poller, clock, odds, _, database = build(
        cards={"sofa-7": [RedCard("away", 56)]}
    )
    poller.run_cycle()
    clock.advance(90)
    odds.matches = [make_match(odds_away=4.75)]
    poller.run_cycle()
    assert len(database.alerts) == 1

    # Still drifting, still the same card, one poll later.
    clock.advance(45)
    odds.matches = [make_match(odds_away=5.10)]
    stats = poller.run_cycle()
    assert len(database.alerts) == 1
    assert stats.suppressed == 1


def test_an_alert_already_in_the_database_is_not_repeated():
    # Covers a restart, which clears the in-memory cooldown.
    poller, clock, odds, _, database = build(
        cards={"sofa-7": [RedCard("away", 56)]}, existing=True
    )
    poller.run_cycle()
    clock.advance(90)
    odds.matches = [make_match(odds_away=4.75)]
    poller.run_cycle()
    assert database.alerts == []


def test_a_card_against_the_other_side_is_not_the_explanation():
    poller, clock, odds, _, database = build(
        cards={"sofa-7": [RedCard("home", 56)]}
    )
    poller.run_cycle()
    clock.advance(90)
    odds.matches = [make_match(odds_away=4.75)]   # AWAY drifted
    stats = poller.run_cycle()
    assert database.alerts == []
    assert stats.alerts_fired == 0


def test_drift_with_no_card_at_all_is_not_an_alert():
    poller, clock, odds, _, database = build(cards={"sofa-7": []})
    poller.run_cycle()
    clock.advance(90)
    odds.matches = [make_match(odds_away=4.75)]
    poller.run_cycle()
    assert database.alerts == []


def test_a_fixture_with_no_sofascore_counterpart_is_skipped():
    poller, clock, odds, incidents, database = build(
        cards={"sofa-7": [RedCard("away", 56)]}
    )
    incidents.events = [MatchCandidate("sofa-9", "Arsenal", "Chelsea")]
    poller.run_cycle()
    clock.advance(90)
    odds.matches = [make_match(odds_away=4.75)]
    stats = poller.run_cycle()
    assert database.alerts == []
    assert stats.unmatched == 1


def test_an_unmatchable_fixture_is_not_retried_every_cycle():
    # A fixture with no Sofascore counterpart must not pull the whole
    # fixture list again on every pass for the rest of the match.
    poller, clock, odds, incidents, _ = build()
    incidents.events = [MatchCandidate("sofa-9", "Arsenal", "Chelsea")]
    for _ in range(5):
        poller.run_cycle()
        clock.advance(90)
        odds.matches = [make_match(odds_away=4.75)]
    assert incidents.event_calls == 1


def test_a_quiet_pass_never_calls_sofascore():
    # No drift means nothing needs explaining, so the incident provider
    # should not be touched at all — that is most passes, most of the time.
    poller, clock, odds, incidents, _ = build()
    for _ in range(3):
        poller.run_cycle()
        clock.advance(90)
        odds.matches = [make_match(odds_away=3.12)]   # ordinary drift
    assert incidents.event_calls == 0
    assert incidents.card_calls == 0


def test_a_sofascore_outage_does_not_blacklist_a_fixture():
    # Empty candidates means Sofascore was unreachable, not that the
    # fixture is unmatchable — it must still link once the feed returns.
    poller, clock, odds, incidents, database = build(
        cards={"sofa-7": [RedCard("away", 56)]}
    )
    incidents.events = []               # outage

    poller.run_cycle()                                  # baseline at 3.10
    clock.advance(90)
    odds.matches = [make_match(odds_away=4.75)]         # drift, but no link
    poller.run_cycle()
    assert database.alerts == []

    # Feed recovers. The drift is still live against the earlier baseline.
    incidents.events = [MatchCandidate("sofa-7", "Brighton & Hove Albion", "Aston Villa")]
    clock.advance(90)
    odds.matches = [make_match(odds_away=6.30)]         # +33% on 4.75
    poller.run_cycle()
    assert len(database.alerts) == 1


def test_dry_run_detects_but_writes_nothing():
    settings = replace(Settings(db_name="x", db_user="y"), dry_run=True)
    notifier = FakeNotifier()
    poller, clock, odds, _, database = build(
        cards={"sofa-7": [RedCard("away", 56)]}, notifier=notifier, settings=settings
    )
    poller.run_cycle()
    clock.advance(90)
    odds.matches = [make_match(odds_away=4.75)]
    stats = poller.run_cycle()

    assert stats.alerts_fired == 1      # it saw the signal
    assert database.alerts == []        # but wrote nothing
    assert notifier.sent == []          # and posted nothing


def test_a_finished_match_is_forgotten():
    poller, clock, odds, _, _ = build()
    other = LiveMatch(
        event_id="odds-2", home_team="Torino", away_team="Bologna",
        league="Serie A", odds=OddsSnapshot(home=2.20, away=4.20), minute=70,
    )
    odds.matches = [make_match(), other]
    poller.run_cycle()
    assert len(poller.history) == 2

    clock.advance(60)
    odds.matches = [other]              # Brighton finished, Torino still live
    poller.run_cycle()
    assert len(poller.history) == 1


def test_an_empty_feed_keeps_the_price_history():
    # An empty response is usually a hiccup. Discarding every baseline
    # would mean missing the alert when the feed comes back.
    poller, clock, odds, _, _ = build()
    poller.run_cycle()
    assert len(poller.history) == 1
    clock.advance(60)
    odds.matches = []
    stats = poller.run_cycle()
    assert stats.matches_seen == 0
    assert len(poller.history) == 1


def test_history_is_still_bounded_when_the_feed_stays_empty():
    poller, clock, odds, _, _ = build()
    poller.run_cycle()
    clock.advance(2000)                 # past the retention window
    odds.matches = [make_match(event_id="odds-99")]
    poller.run_cycle()
    # The old fixture is gone; only the current one is tracked.
    assert len(poller.history) == 1


def test_a_match_with_no_prices_is_counted_but_not_tracked():
    poller, _, odds, _, _ = build()
    odds.matches = [replace(make_match(), odds=None)]
    stats = poller.run_cycle()
    assert stats.matches_seen == 1 and stats.with_odds == 0


def test_a_database_failure_does_not_stop_the_pass():
    class Exploding(FakeDatabase):
        def insert_alert(self, **kwargs):
            raise RuntimeError("connection lost")

    poller, clock, odds, _, _ = build(cards={"sofa-7": [RedCard("away", 56)]})
    poller.database = Exploding()
    poller.run_cycle()
    clock.advance(90)
    odds.matches = [make_match(odds_away=4.75)]

    stats = poller.run_cycle()          # must not raise
    assert stats.errors == 1
    assert stats.alerts_fired == 0


def test_two_matches_are_handled_independently():
    poller, clock, odds, incidents, database = build(
        cards={"sofa-7": [RedCard("away", 56)], "sofa-8": []}
    )
    second = LiveMatch(
        event_id="odds-2", home_team="Torino", away_team="Bologna",
        league="Serie A", odds=OddsSnapshot(home=2.20, away=4.20), minute=70,
    )
    incidents.events.append(MatchCandidate("sofa-8", "Torino", "Bologna"))
    odds.matches = [make_match(), second]
    poller.run_cycle()

    clock.advance(90)
    odds.matches = [
        make_match(odds_away=4.75),
        replace(second, odds=OddsSnapshot(home=2.20, away=7.50)),
    ]
    stats = poller.run_cycle()

    # Both drifted; only the one with a matching red card alerts.
    assert stats.alerts_fired == 1
    assert len(database.alerts) == 1
    assert database.alerts[0]["home_team"] == "Brighton"
