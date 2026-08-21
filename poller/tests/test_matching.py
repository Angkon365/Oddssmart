"""Linking a fixture across two providers that spell things differently."""
import pytest

from oddssmart.matching import (
    MatchCandidate, find_match, normalise_team, pair_score, team_similarity,
)


@pytest.mark.parametrize("raw,expected", [
    ("Manchester United FC", "manchester"),
    ("Beşiktaş", "besiktas"),
    ("Bayern München", "bayern munchen"),
    ("Real Betis", "real betis"),
    ("  Arsenal   F.C.  ", "arsenal"),
    ("A.C. Milan", "milan"),
    ("St. Pauli", "st pauli"),          # not an abbreviation; keeps its space
    ("B.S.C. Young Boys", "bsc young boys"),
])
def test_normalisation(raw, expected):
    assert normalise_team(raw) == expected


def test_a_name_that_is_only_filler_keeps_its_filler():
    # Stripping every word would leave nothing to compare.
    assert normalise_team("Athletic Club") != ""


def test_known_spellings_match():
    assert team_similarity("Man Utd", "Manchester United") == 1.0
    assert team_similarity("Spurs", "Tottenham Hotspur") == 1.0
    assert team_similarity("Beşiktaş", "Besiktas") == 1.0


def test_different_clubs_do_not_match():
    assert team_similarity("Arsenal", "Aston Villa") < 0.6
    assert team_similarity("Liverpool", "Everton") < 0.6


def test_both_teams_must_agree():
    a = MatchCandidate("1", "Brighton", "Aston Villa")
    right = MatchCandidate("2", "Brighton & Hove Albion", "Aston Villa FC")
    wrong = MatchCandidate("3", "Brighton & Hove Albion", "Arsenal")
    assert pair_score(a, right) > 0.85
    # A perfect home match cannot carry a wrong away side.
    assert pair_score(a, wrong) < 0.6


def test_find_match_picks_the_right_fixture():
    target = MatchCandidate("odds-1", "Brighton", "Aston Villa")
    found = find_match(target, [
        MatchCandidate("sofa-9", "Arsenal", "Chelsea"),
        MatchCandidate("sofa-7", "Brighton & Hove Albion", "Aston Villa"),
    ])
    assert found is not None and found.event_id == "sofa-7"


def test_no_plausible_fixture_returns_none():
    target = MatchCandidate("odds-1", "Brighton", "Aston Villa")
    assert find_match(target, [MatchCandidate("sofa-9", "Arsenal", "Chelsea")]) is None


def test_an_ambiguous_match_is_refused():
    # Two near-identical candidates: attributing a red card to the wrong
    # leg is worse than not alerting at all.
    target = MatchCandidate("odds-1", "Racing Club", "Union")
    assert find_match(target, [
        MatchCandidate("sofa-1", "Racing Club", "Union"),
        MatchCandidate("sofa-2", "Racing Club", "Union"),
    ]) is None


def test_kickoff_time_separates_two_legs():
    # The same two clubs meeting twice; only the right leg should match.
    target = MatchCandidate("odds-1", "Brighton", "Aston Villa", kickoff_utc=1_000_000)
    found = find_match(target, [
        MatchCandidate("sofa-first", "Brighton", "Aston Villa", kickoff_utc=1_000_000),
        MatchCandidate("sofa-second", "Brighton", "Aston Villa", kickoff_utc=9_000_000),
    ])
    assert found is not None and found.event_id == "sofa-first"


def test_missing_kickoff_times_do_not_block_a_match():
    target = MatchCandidate("odds-1", "Brighton", "Aston Villa", kickoff_utc=None)
    found = find_match(target, [
        MatchCandidate("sofa-7", "Brighton & Hove Albion", "Aston Villa", kickoff_utc=None),
    ])
    assert found is not None
