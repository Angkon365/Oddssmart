#!/usr/bin/env python3
"""
Check what Odds-API.io actually returns, and whether the poller can read it.

oddshawk/odds_api.py was written without a key to test against, so its
field names are informed guesses. This is how you find out whether they
are right — and if not, exactly what to change.

    python probe_odds_api.py

Reads ODDS_API_KEY from the project .env. It prints the SHAPE of the
response — field names, types and a couple of sample values — never the
key, and never full records. Safe to paste into a chat.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from oddshawk.config import load_settings          # noqa: E402
from oddshawk.http import HttpClient               # noqa: E402
from oddshawk.odds_api import extract_matches      # noqa: E402

RULE = "=" * 66


def redact(value, keyword: str) -> str:
    """Mask anything that looks like a credential."""
    text = str(value)
    if keyword and keyword in text:
        text = text.replace(keyword, "<REDACTED>")
    return text


def describe(value, depth: int = 0, max_depth: int = 3) -> str:
    """A type-and-shape summary of a JSON value, not its contents."""
    pad = "  " * depth
    if depth > max_depth:
        return "..."

    if isinstance(value, dict):
        lines = []
        for key, item in list(value.items())[:24]:
            if isinstance(item, (dict, list)):
                lines.append(f"{pad}{key}:")
                lines.append(describe(item, depth + 1, max_depth))
            else:
                sample = str(item)[:40]
                lines.append(f"{pad}{key}: {type(item).__name__} = {sample!r}")
        if len(value) > 24:
            lines.append(f"{pad}... and {len(value) - 24} more keys")
        return "\n".join(lines)

    if isinstance(value, list):
        if not value:
            return f"{pad}[] (empty list)"
        out = [f"{pad}[list of {len(value)}], first item:"]
        out.append(describe(value[0], depth + 1, max_depth))
        return "\n".join(out)

    return f"{pad}{type(value).__name__} = {str(value)[:40]!r}"


def main() -> int:
    settings = load_settings()
    key = settings.odds_api_key

    print(RULE)
    print("  Odds-API probe")
    print(RULE)

    if not key:
        print("\nODDS_API_KEY is not set.")
        print("Add it to the .env at the project root, then run this again.")
        return 1

    url = f"{settings.odds_api_base.rstrip('/')}/matches"
    print(f"\nEndpoint : {url}")
    print(f"Key      : set ({len(key)} characters)")
    print("Params   : sport=football, live=true")

    http = HttpClient()
    payload = http.get_json(
        url,
        params={"sport": "football", "live": "true", "apiKey": key},
        headers={"Accept": "application/json"},
    )

    if payload is None:
        print("\nNo usable response.")
        print("\nMost likely causes, in order:")
        print("  1. The endpoint path is wrong. Check Odds-API.io's docs for the")
        print("     live-matches path and set ODDS_API_BASE in .env to match.")
        print("  2. The key is rejected, or is passed differently (some APIs want")
        print("     a header rather than a query parameter).")
        print("  3. The service is unreachable from this machine.")
        return 1

    print("\n" + RULE)
    print("  1. What came back")
    print(RULE)
    if isinstance(payload, dict):
        print(f"\nTop level is an object with keys: {list(payload.keys())}")
    elif isinstance(payload, list):
        print(f"\nTop level is a list of {len(payload)} items")
    print("\nStructure:\n")
    print(redact(describe(payload), key))

    print("\n" + RULE)
    print("  2. What the poller made of it")
    print(RULE)

    matches = extract_matches(payload)
    print(f"\nFixtures understood : {len(matches)}")
    priced = [m for m in matches if m.odds is not None]
    print(f"With usable prices  : {len(priced)}")

    if matches:
        print("\nFirst few:")
        for m in matches[:5]:
            odds = (f"{m.odds.home:.2f}/{m.odds.away:.2f}"
                    if m.odds else "NO PRICES")
            minute = f"{m.minute}'" if m.minute is not None else "no minute"
            print(f"  {m.home_team} v {m.away_team}")
            print(f"    league={m.league!r} odds={odds} {minute} "
                  f"score={m.score} id={m.event_id}")

    print("\n" + RULE)
    print("  3. Verdict")
    print(RULE)

    if priced:
        print("\nWORKING. The parser reads this feed correctly.")
        print("Fixtures and prices both come through, which is everything the")
        print("detector needs. No changes required.")
        return 0

    if matches:
        print("\nPARTLY WORKING. Fixtures are recognised, prices are not.")
        print("\nThe detector cannot work without prices. In oddshawk/odds_api.py,")
        print("look at parse_odds() and add whatever this feed calls the")
        print("home/draw/away prices — section 1 above shows the real names.")
        return 2

    print("\nNOT WORKING. No fixtures recognised.")
    print("\nA response arrived but nothing in it looked like a fixture.")
    print("In oddshawk/odds_api.py:")
    print("  - extract_matches() looks for the list under: data, matches,")
    print("    events, results, response, fixtures. Section 1 shows what this")
    print("    feed actually uses.")
    print("  - parse_match() needs an id and two team names. Add this feed's")
    print("    spellings to the _first(...) calls.")
    print("\nIf section 1 is empty, no matches are live right now — try again")
    print("during a fixture rather than changing anything.")
    return 3


if __name__ == "__main__":
    raise SystemExit(main())
