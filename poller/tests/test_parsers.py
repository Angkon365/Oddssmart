"""Reading the two upstream feeds, and writing to Telegram."""
from oddshawk.odds_api import extract_matches, parse_odds
from oddshawk.sofascore import parse_events, parse_red_cards
from oddshawk.telegram import escape_markdown, format_alert


# ------------------------------------------------------------- odds feed

def test_flat_odds_shape():
    odds = parse_odds({"home": 2.0, "draw": 3.4, "away": 3.1})
    assert odds is not None and odds.home == 2.0 and odds.away == 3.1


def test_alternative_field_names():
    odds = parse_odds({"1": "1.85", "X": "3.50", "2": "4.20"})
    assert odds is not None and odds.home == 1.85 and odds.away == 4.20


def test_bookmaker_list_shape():
    odds = parse_odds([{"no": "prices"}, {"home_odds": 2.2, "away_odds": 3.3}])
    assert odds is not None and odds.home == 2.2


def test_three_element_list_shape():
    odds = parse_odds([2.2, 3.1, 3.4])
    assert odds is not None and odds.home == 2.2 and odds.away == 3.4


def test_unusable_odds_return_nothing():
    assert parse_odds(None) is None
    assert parse_odds({"home": 0}) is None
    assert parse_odds({"unrelated": "data"}) is None


def test_matches_are_found_under_any_envelope():
    for envelope in ("data", "matches", "events", "results", "fixtures"):
        payload = {envelope: [{"id": "1", "home_team": "A", "away_team": "B"}]}
        assert len(extract_matches(payload)) == 1


def test_rows_missing_essentials_are_skipped():
    payload = {"data": [
        {"id": "1", "home_team": "A", "away_team": "B"},
        {"id": "2", "home_team": "A"},          # no away team
        {"home_team": "A", "away_team": "B"},   # no id
        "not-a-dict",
    ]}
    assert len(extract_matches(payload)) == 1


def test_nested_team_objects_are_understood():
    payload = {"data": [{
        "id": "1",
        "homeTeam": {"name": "Real Betis"},
        "awayTeam": {"name": "Osasuna"},
        "league": {"name": "La Liga"},
    }]}
    match = extract_matches(payload)[0]
    assert match.home_team == "Real Betis" and match.league == "La Liga"


def test_kickoff_accepts_iso_and_millisecond_epochs():
    iso = extract_matches({"data": [{"id": "1", "home_team": "A", "away_team": "B",
                                     "commence_time": "2026-08-20T14:00:00Z"}]})[0]
    ms = extract_matches({"data": [{"id": "2", "home_team": "A", "away_team": "B",
                                    "commence_time": 1_755_700_800_000}]})[0]
    assert iso.kickoff_utc and ms.kickoff_utc
    assert 1e9 < iso.kickoff_utc < 1e11 and 1e9 < ms.kickoff_utc < 1e11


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
