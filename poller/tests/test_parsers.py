"""Reading the two upstream feeds, and writing to Telegram."""
import json
from pathlib import Path

from oddssmart.odds_api import extract_matches, extract_prices, parse_event, parse_kickoff
from oddssmart.sofascore import parse_events, parse_red_cards
from oddssmart.telegram import escape_markdown, format_alert

FIXTURE = json.loads(
    (Path(__file__).parent / "fixtures" / "theoddsapi_live.json").read_text()
)
LIVE, UPCOMING, NO_PRICES = FIXTURE
# The live fixture kicked off at 22:28; treat "now" as 23:10 the same day.
NOW = parse_kickoff("2026-08-20T23:10:00Z")


# ------------------------------------------------------- the odds feed
#
# Shape captured from a real in-play Brazil Serie B match: outcomes are
# keyed by TEAM NAME rather than home/away, which is the whole reason
# these tests exist.

def test_prices_are_mapped_from_team_names_to_sides():
    odds, books = extract_prices(LIVE)
    assert books == 3
    # Medians of 5.8/6.0/5.5 and 1.52/1.50/1.55.
    assert odds.home == 5.8
    assert odds.away == 1.52
    assert odds.draw == 3.35


def test_a_named_bookmaker_is_used_alone():
    odds, books = extract_prices(LIVE, preferred_bookmaker="betway")
    assert books == 1
    assert odds.home == 5.5 and odds.away == 1.55


def test_an_absent_named_bookmaker_yields_nothing():
    # Better no price than silently falling back to a different source:
    # the detector would read the switch as a market move.
    odds, books = extract_prices(LIVE, preferred_bookmaker="not_quoting")
    assert odds is None and books == 0


def test_an_event_with_no_bookmakers_has_no_prices():
    odds, books = extract_prices(NO_PRICES)
    assert odds is None and books == 0


def test_a_half_quoted_book_is_discarded():
    # One side missing would skew the median, so the book is skipped.
    event = {
        "home_team": "A", "away_team": "B",
        "bookmakers": [
            {"key": "partial", "markets": [{"key": "h2h", "outcomes": [
                {"name": "A", "price": 2.0}]}]},
            {"key": "complete", "markets": [{"key": "h2h", "outcomes": [
                {"name": "A", "price": 3.0}, {"name": "B", "price": 1.4}]}]},
        ],
    }
    odds, books = extract_prices(event)
    assert books == 1 and odds.home == 3.0


def test_markets_other_than_h2h_are_ignored():
    event = {
        "home_team": "A", "away_team": "B",
        "bookmakers": [{"key": "x", "markets": [
            {"key": "totals", "outcomes": [
                {"name": "Over", "price": 1.9}, {"name": "Under", "price": 1.9}]}]}],
    }
    assert extract_prices(event) == (None, 0)


def test_unrecognised_outcome_names_are_ignored():
    event = {
        "home_team": "A", "away_team": "B",
        "bookmakers": [{"key": "x", "markets": [{"key": "h2h", "outcomes": [
            {"name": "A", "price": 2.0},
            {"name": "B", "price": 3.0},
            {"name": "Some Other Team", "price": 9.9}]}]}],
    }
    odds, _ = extract_prices(event)
    assert odds.home == 2.0 and odds.away == 3.0


def test_nonsense_prices_are_rejected():
    event = {
        "home_team": "A", "away_team": "B",
        "bookmakers": [{"key": "x", "markets": [{"key": "h2h", "outcomes": [
            {"name": "A", "price": 0}, {"name": "B", "price": "abc"}]}]}],
    }
    assert extract_prices(event) == (None, 0)


def test_only_matches_that_kicked_off_are_returned():
    matches = extract_matches(FIXTURE, now=NOW)
    ids = {m.event_id for m in matches}
    assert "a1b2c3d4e5f6" in ids      # kicked off 42 minutes earlier
    assert "upcoming123" not in ids   # still five days away


def test_upcoming_matches_come_back_when_asked_for():
    matches = extract_matches(FIXTURE, now=NOW, live_only=False)
    assert len(matches) == 3


def test_the_live_match_is_read_correctly():
    match = parse_event(LIVE, now=NOW)
    assert match.home_team == "Athletic Club (MG)"
    assert match.away_team == "Clube de Regatas Brasil"
    assert match.league == "Brazil Série B"
    assert match.status == "live"
    assert match.bookmaker_count == 3
    assert match.key == "football:a1b2c3d4e5f6"


def test_this_feed_carries_no_match_clock():
    # Documented rather than incidental: the minute has to come from
    # Sofascore, and the detector's red-card window depends on it.
    assert parse_event(LIVE, now=NOW).minute is None


def test_rows_missing_essentials_are_skipped():
    assert extract_matches([{"id": "1", "home_team": "A"},
                            {"home_team": "A", "away_team": "B"},
                            "not-a-dict"], now=NOW) == []


def test_kickoff_parsing():
    assert parse_kickoff("2026-08-20T22:28:00Z") == 1787264880.0
    assert parse_kickoff("nonsense") is None
    assert parse_kickoff(None) is None


# -------------------------------------------------------------- incidents

def test_only_reds_and_second_yellows_count():
    cards = parse_red_cards({"incidents": [
        {"incidentType": "card", "incidentClass": "red", "isHome": False, "time": 56},
        {"incidentType": "card", "incidentClass": "yellow", "isHome": True, "time": 30},
        {"incidentType": "card", "incidentClass": "yellowRed", "isHome": True, "time": 70},
        {"incidentType": "goal", "isHome": True, "time": 12},
    ]})
    assert [(c.side, c.minute) for c in cards] == [("away", 56), ("home", 70)]


def test_a_card_with_no_side_is_discarded():
    # Attributing a sending-off to the wrong team is worse than missing it.
    assert parse_red_cards({"incidents": [
        {"incidentType": "card", "incidentClass": "red", "time": 56},
    ]}) == []


def test_stoppage_time_is_added_to_the_minute():
    cards = parse_red_cards({"incidents": [
        {"incidentType": "card", "incidentClass": "red", "isHome": True,
         "time": 90, "addedTime": 4},
    ]})
    assert cards[0].minute == 94


def test_player_name_is_captured():
    cards = parse_red_cards({"incidents": [
        {"incidentType": "card", "incidentClass": "red", "isHome": True,
         "time": 45, "player": {"name": "K. Jones"}},
    ]})
    assert cards[0].player == "K. Jones"


def test_malformed_incident_payloads_are_survivable():
    for payload in (None, {}, {"incidents": "nope"}, [], {"incidents": [None, 3, "x"]}):
        assert parse_red_cards(payload) == []


def test_live_events_are_parsed():
    events = parse_events({"events": [
        {"id": 11405123, "homeTeam": {"name": "Brighton"},
         "awayTeam": {"name": "Aston Villa"}, "startTimestamp": 1_755_700_800},
        {"id": 2, "homeTeam": {"name": "X"}},   # incomplete
    ]})
    assert len(events) == 1 and events[0].event_id == "11405123"


# --------------------------------------------------------------- telegram

def test_every_special_character_is_escaped_once():
    assert escape_markdown("1-1") == r"1\-1"
    assert escape_markdown("a.b_c*d") == r"a\.b\_c\*d"
    assert escape_markdown("(56%)") == r"\(56%\)"
    # A backslash gets exactly one escape, not four.
    assert escape_markdown("a\\b") == "a\\\\b"


def test_the_message_carries_the_essentials():
    message = format_alert(
        home_team="Brighton", away_team="Aston Villa", league="Premier League",
        minute=57, score="1-1", detail="Away team red card (Aston Villa, 56')",
        odds_before=3.10, odds_after=4.75,
    )
    assert "RED CARD ODDS DROP" in message
    assert "Brighton" in message and "Aston Villa" in message
    assert "3.10" in message and "4.75" in message
    assert r"\+53%" in message
    # Nothing double-escaped, which Telegram would reject.
    assert "\\\\\\\\" not in message


def test_a_message_without_odds_still_renders():
    message = format_alert(
        home_team="A", away_team="B", league=None, minute=None, score="0-0",
        detail="detail", odds_before=None, odds_after=None,
    )
    assert "RED CARD ODDS DROP" in message
