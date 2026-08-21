"""The signal logic — the part that decides whether a customer is alerted."""
import pytest

from oddssmart.detector import (
    AlertCooldown, OddsHistory, OddsSnapshot, RedCard,
    correlate_red_card, detect, detect_drift,
)

T0 = 1_000_000.0


def history_with(*readings, retention=900):
    """Build a history from (offset_seconds, home, away) tuples."""
    hist = OddsHistory(retention_seconds=retention)
    for offset, home, away in readings:
        hist.record("m", OddsSnapshot(home=home, away=away), T0 + offset)
    return hist


# ---------------------------------------------------------------- drift

def test_lengthening_price_is_detected():
    hist = history_with((0, 2.00, 3.10), (90, 2.00, 4.75))
    drift = detect_drift(hist, "m", T0 + 90)
    assert drift is not None
    assert drift.side == "away"
    assert drift.kind == "lengthened"
    assert drift.before == 3.10
    assert drift.after == 4.75
    assert drift.pct == pytest.approx(0.532, abs=0.01)
    assert drift.pct_label == "+53%"


def test_drift_just_under_the_threshold_is_ignored():
    # +29% must not fire when the threshold is 30%.
    hist = history_with((0, 2.00, 3.00), (90, 2.00, 3.87))
    assert detect_drift(hist, "m", T0 + 90) is None


def test_drift_exactly_on_the_threshold_fires():
    hist = history_with((0, 2.00, 3.00), (90, 2.00, 3.90))
    drift = detect_drift(hist, "m", T0 + 90)
    assert drift is not None and drift.pct == pytest.approx(0.30)


def test_opponent_shortening_identifies_the_worsened_side():
    # Home shortens hard; the AWAY side is the one in trouble.
    hist = history_with((0, 2.00, 3.00), (90, 1.50, 3.20))
    drift = detect_drift(hist, "m", T0 + 90)
    assert drift is not None
    assert drift.side == "away"
    assert drift.kind == "opponent_shortened"


def test_a_genuine_lengthening_is_preferred_over_a_shortening():
    hist = history_with((0, 2.00, 3.00), (90, 1.50, 4.20))
    drift = detect_drift(hist, "m", T0 + 90)
    assert drift is not None
    assert drift.kind == "lengthened"
    assert drift.side == "away"


def test_shortening_prices_alone_never_fire():
    # Both sides shorten slightly: ordinary market movement, not a signal.
    hist = history_with((0, 2.00, 3.00), (90, 1.95, 2.92))
    assert detect_drift(hist, "m", T0 + 90) is None


def test_a_single_reading_cannot_drift():
    hist = history_with((0, 2.00, 3.00))
    assert detect_drift(hist, "m", T0) is None


def test_baseline_must_be_old_enough():
    # Both readings are seconds apart; there is nothing to compare against.
    hist = history_with((0, 2.00, 3.00), (10, 2.00, 5.00))
    assert detect_drift(hist, "m", T0 + 10) is None


def test_baseline_that_is_too_old_is_refused():
    # A 20-minute-old baseline would turn slow market drift into an alert.
    hist = history_with((0, 2.00, 3.00), (1200, 2.00, 5.00))
    assert detect_drift(hist, "m", T0 + 1200) is None


def test_the_newest_qualifying_baseline_is_used():
    # 3.00 at -600s, 4.00 at -90s, 5.00 now. Against the -90s reading
    # that is +25%, under threshold; against -600s it would be +67%.
    hist = history_with((0, 2.00, 3.00), (510, 2.00, 4.00), (600, 2.00, 5.00))
    assert detect_drift(hist, "m", T0 + 600) is None


def test_zero_and_negative_prices_are_ignored():
    hist = history_with((0, 2.00, 0.0), (90, 2.00, 4.75))
    assert detect_drift(hist, "m", T0 + 90) is None


# ------------------------------------------------------------ red cards

def test_card_must_be_against_the_worsened_side():
    hist = history_with((0, 2.00, 3.10), (90, 2.00, 4.75))
    drift = detect_drift(hist, "m", T0 + 90)
    # The away side drifted, but the home side got the card.
    assert correlate_red_card(drift, [RedCard("home", 56)], 58) is None
    assert correlate_red_card(drift, [RedCard("away", 56)], 58) is not None


def test_an_old_card_does_not_explain_a_late_drift():
    hist = history_with((0, 2.00, 3.10), (90, 2.00, 4.75))
    drift = detect_drift(hist, "m", T0 + 90)
    assert correlate_red_card(drift, [RedCard("away", 12)], 70) is None


def test_a_card_in_the_future_is_not_accepted():
    hist = history_with((0, 2.00, 3.10), (90, 2.00, 4.75))
    drift = detect_drift(hist, "m", T0 + 90)
    assert correlate_red_card(drift, [RedCard("away", 80)], 40) is None


def test_unknown_match_minute_falls_back_to_the_newest_card():
    hist = history_with((0, 2.00, 3.10), (90, 2.00, 4.75))
    drift = detect_drift(hist, "m", T0 + 90)
    card = correlate_red_card(drift, [RedCard("away", 12), RedCard("away", 66)], None)
    assert card is not None and card.minute == 66


# -------------------------------------------------------------- combined

def test_drift_without_a_card_is_not_a_signal():
    hist = history_with((0, 2.00, 3.10), (90, 2.00, 4.75))
    assert detect(hist, "m", T0 + 90, [], 58) is None


def test_card_without_drift_is_not_a_signal():
    hist = history_with((0, 2.00, 3.10), (90, 2.00, 3.12))
    assert detect(hist, "m", T0 + 90, [RedCard("away", 56)], 58) is None


def test_drift_and_card_together_produce_the_signal():
    hist = history_with((0, 2.00, 3.10), (90, 2.00, 4.75))
    found = detect(hist, "m", T0 + 90, [RedCard("away", 56, "J. Smith")], 58)
    assert found is not None
    assert found.describe("Brighton", "Aston Villa") == (
        "Away team red card (Aston Villa, 56' — J. Smith) — "
        "Aston Villa win odds drifted 3.10 -> 4.75 (+53%)"
    )


# --------------------------------------------------------------- history

def test_history_forgets_readings_past_retention():
    hist = OddsHistory(retention_seconds=100)
    hist.record("m", OddsSnapshot(2.0, 3.0), T0)
    hist.record("m", OddsSnapshot(2.0, 3.0), T0 + 500)
    assert len(hist.readings("m")) == 1


def test_history_drops_matches_that_are_no_longer_live():
    hist = OddsHistory()
    hist.record("a", OddsSnapshot(2.0, 3.0), T0)
    hist.record("b", OddsSnapshot(2.0, 3.0), T0)
    assert hist.drop_stale(T0, ["a"]) == 1
    assert hist.readings("b") == []


# -------------------------------------------------------------- cooldown

def test_the_same_card_only_alerts_once():
    cooldown = AlertCooldown(minutes=20)
    card = RedCard("away", 56)
    assert cooldown.should_fire("m", card, T0)
    cooldown.record("m", card, T0)
    assert not cooldown.should_fire("m", card, T0 + 600)      # 10 min later
    assert cooldown.should_fire("m", card, T0 + 1300)         # past 20 min


def test_a_second_sending_off_still_alerts():
    cooldown = AlertCooldown(minutes=20)
    cooldown.record("m", RedCard("away", 56), T0)
    assert cooldown.should_fire("m", RedCard("home", 70), T0 + 60)


def test_a_card_in_a_different_match_still_alerts():
    cooldown = AlertCooldown(minutes=20)
    cooldown.record("m1", RedCard("away", 56), T0)
    assert cooldown.should_fire("m2", RedCard("away", 56), T0 + 60)


def test_cooldown_prunes_old_entries():
    cooldown = AlertCooldown(minutes=20)
    cooldown.record("m", RedCard("away", 56), T0)
    assert cooldown.prune(T0 + 60) == 0
    assert cooldown.prune(T0 + 5000) == 1
    assert len(cooldown) == 0
