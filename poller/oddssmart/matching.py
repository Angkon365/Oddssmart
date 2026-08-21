"""
Matching a match across two providers.

Odds-API and Sofascore have their own event ids and their own spellings,
so an odds drift from one has to be tied to an incident feed from the
other by team names and kickoff time. Getting this wrong means either
missed alerts or, worse, a red card attributed to the wrong fixture.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher

# Club-type words that carry no identifying information. "Real" is NOT
# here: dropping it would collapse Real Betis and Betis Deportivo, and
# Real Madrid and Madrid are meaningfully different clubs.
_NOISE_WORDS = {
    "fc", "afc", "cf", "sc", "ac", "as", "ss", "us", "sv", "tsv", "vfl", "vfb",
    "bk", "if", "ik", "fk", "sk", "nk", "hk", "cd", "ud", "sd", "rc",
    "club", "clube", "calcio", "futbol", "football", "fussball",
    "united", "city", "town", "athletic", "atletico",
}

# Common alternate spellings seen between feeds.
_ALIASES = {
    "manchester utd": "manchester united",
    "man utd": "manchester united",
    "man united": "manchester united",
    "man city": "manchester city",
    "spurs": "tottenham hotspur",
    "tottenham": "tottenham hotspur",
    "wolves": "wolverhampton wanderers",
    "psg": "paris saint germain",
    "paris sg": "paris saint germain",
    "inter": "internazionale",
    "inter milan": "internazionale",
    "bayern": "bayern munchen",
    "bayern munich": "bayern munchen",
    "borussia dortmund": "dortmund",
    "bvb": "dortmund",
    "atletico madrid": "atletico de madrid",
}


def strip_accents(text: str) -> str:
    return "".join(
        ch for ch in unicodedata.normalize("NFKD", text)
        if not unicodedata.combining(ch)
    )


def normalise_team(name: str) -> str:
    """
    Reduce a club name to something comparable across feeds.

    Lowercases, removes accents and punctuation, applies known aliases,
    then drops club-type filler words — but never all of them: if a name
    is nothing BUT filler ("Athletic Club"), the filler is what
    identifies it, so the unfiltered form is kept.
    """
    if not name:
        return ""

    text = strip_accents(name).lower()

    # Join dotted abbreviations before punctuation is stripped, so
    # "Arsenal F.C." collapses to "arsenal fc" (and then to "arsenal")
    # rather than leaving the stray letters "f c" behind. The lookaround
    # only fires between single letters, which leaves "St. Pauli" alone.
    text = re.sub(r"(?<=\b[a-z])\.(?=[a-z]\b)", "", text)

    text = re.sub(r"[^a-z0-9\s]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()

    if text in _ALIASES:
        text = _ALIASES[text]

    words = text.split()
    kept = [w for w in words if w not in _NOISE_WORDS]
    return " ".join(kept) if kept else text


def team_similarity(a: str, b: str) -> float:
    """0.0-1.0 similarity between two club names."""
    left, right = normalise_team(a), normalise_team(b)
    if not left or not right:
        return 0.0
    if left == right:
        return 1.0
    # One name containing the other covers "Betis" vs "Real Betis".
    if left in right or right in left:
        return 0.92
    return SequenceMatcher(None, left, right).ratio()


@dataclass(frozen=True)
class MatchCandidate:
    """Anything with two team names and an id, from either provider."""

    event_id: str
    home_team: str
    away_team: str
    kickoff_utc: float | None = None


def pair_score(a: MatchCandidate, b: MatchCandidate) -> float:
    """
    How well two fixtures line up. Both teams must match — the weaker of
    the two sides decides, so a strong home match cannot carry a wrong
    away side.
    """
    home = team_similarity(a.home_team, b.home_team)
    away = team_similarity(a.away_team, b.away_team)
    return min(home, away)


def find_match(
    target: MatchCandidate,
    candidates: list[MatchCandidate],
    *,
    threshold: float = 0.80,
    kickoff_tolerance_seconds: float = 3 * 3600,
) -> MatchCandidate | None:
    """
    The candidate that is the same fixture as `target`, or None.

    Kickoff times, when both sides have them, are used to rule candidates
    out before names are compared: two clubs can meet twice in a season,
    and a name-only match would happily pick the wrong leg.

    Returns None when the best score does not clear `threshold`, and also
    when two candidates score within a whisker of each other — an
    ambiguous match is worse than no match, because it attributes a
    sending-off to the wrong fixture.
    """
    viable: list[tuple[float, MatchCandidate]] = []

    for candidate in candidates:
        if (
            target.kickoff_utc is not None
            and candidate.kickoff_utc is not None
            and abs(target.kickoff_utc - candidate.kickoff_utc) > kickoff_tolerance_seconds
        ):
            continue
        score = pair_score(target, candidate)
        if score >= threshold:
            viable.append((score, candidate))

    if not viable:
        return None

    viable.sort(key=lambda pair: pair[0], reverse=True)
    if len(viable) > 1 and (viable[0][0] - viable[1][0]) < 0.05:
        return None
    return viable[0][1]
