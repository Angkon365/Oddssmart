#!/usr/bin/env python3
"""
Verify the Sofascore side — the other half the poller depends on.

The odds feed is now confirmed. Sofascore is not: it supplies the red
cards themselves, and the match clock that the odds feed does not carry.
Both are unverified, and both are load-bearing.

This checks three things against a real live match:

  1. the live-events feed parses, and carries a usable score and minute;
  2. the incidents feed returns cards in the shape the detector expects;
  3. a fixture from the odds feed can be matched to its Sofascore event
     by team name, which is how the two providers are tied together.

Free — Sofascore has no credit cost.

    python probe5.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import requests                                    # noqa: E402

from oddssmart.matching import MatchCandidate, find_match, team_similarity  # noqa: E402
from oddssmart.sofascore import parse_events, parse_red_cards               # noqa: E402

BASE = "https://api.sofascore.com/api/v1"
RULE = "=" * 66
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"}


def get(path: str):
    try:
        r = requests.get(f"{BASE}/{path}", headers=UA, timeout=25)
    except requests.RequestException as exc:
        print(f"  network error: {type(exc).__name__}")
        return None
    print(f"  GET /{path} -> HTTP {r.status_code}")
    if r.status_code != 200:
        print(f"  body: {r.text[:200]}")
        return None
    try:
        return r.json()
    except ValueError:
        print("  body was not JSON")
        return None


def main() -> int:
    print(RULE)
    print("  Sofascore probe")
    print(RULE)

    print("\n" + RULE)
    print("  1. Live football events")
    print(RULE)
    payload = get("sport/football/events/live")
    if payload is None:
        print("\n  Could not reach Sofascore. If this machine can reach the odds")
        print("  API but not this, Sofascore may be blocking the request.")
        return 1

    raw_events = payload.get("events") if isinstance(payload, dict) else payload
    raw_events = raw_events or []
    print(f"\n  {len(raw_events)} live events reported")

    parsed = parse_events(payload)
    print(f"  {len(parsed)} parsed by the existing code")
    if len(parsed) != len(raw_events):
        print("  ^ mismatch: some events did not parse")

    if not raw_events:
        print("\n  Nothing live. Re-run during a match.")
        return 2

    sample = raw_events[0]
    print("\n  Raw fields on the first event (what the poller could use):")
    for field in ("id", "startTimestamp", "homeTeam", "awayTeam",
                  "homeScore", "awayScore", "status", "time"):
        value = sample.get(field)
        if isinstance(value, dict):
            print(f"    {field}:")
            for k, v in list(value.items())[:8]:
                print(f"      {k}: {v!r}")
        else:
            print(f"    {field}: {value!r}")

    print("\n  Does a score and a minute exist?")
    home = (sample.get("homeScore") or {}).get("current")
    away = (sample.get("awayScore") or {}).get("current")
    print(f"    score: {home} - {away}"
          if home is not None else "    score: NOT FOUND")
    clock = sample.get("time") or {}
    print(f"    time block keys: {list(clock.keys())}" if clock else "    no time block")

    # ---- 2. incidents ----------------------------------------------
    print("\n" + RULE)
    print("  2. Incidents for that event")
    print(RULE)
    event_id = sample.get("id")
    incidents = get(f"event/{event_id}/incidents")
    if incidents is not None:
        rows = incidents.get("incidents") if isinstance(incidents, dict) else incidents
        rows = rows or []
        print(f"\n  {len(rows)} incidents")
        kinds = {}
        for row in rows:
            if isinstance(row, dict):
                kinds[row.get("incidentType")] = kinds.get(row.get("incidentType"), 0) + 1
        print(f"  types: {kinds}")

        cards = [r for r in rows if isinstance(r, dict) and r.get("incidentType") == "card"]
        if cards:
            print("\n  First card, raw:")
            for k, v in list(cards[0].items())[:10]:
                print(f"    {k}: {v!r}")
        else:
            print("\n  No cards in this match yet — normal, and not a failure.")

        print(f"\n  parse_red_cards() found: {parse_red_cards(incidents)}")

    # ---- 3. cross-provider matching --------------------------------
    print("\n" + RULE)
    print("  3. Can an odds fixture be tied to a Sofascore event?")
    print(RULE)
    print("\n  Using the live match found earlier by probe4 as the target.")
    target = MatchCandidate("odds-1", "Athletic Club (MG)", "Clube de Regatas Brasil")
    found = find_match(target, parsed)
    if found:
        print(f"  MATCHED -> sofascore id {found.event_id}: "
              f"{found.home_team} v {found.away_team}")
    else:
        print("  No match, which is expected unless that game is still on.")
        print("  Closest names among the live events:")
        scored = sorted(
            ((max(team_similarity(target.home_team, c.home_team),
                  team_similarity(target.away_team, c.away_team)), c) for c in parsed),
            key=lambda pair: pair[0], reverse=True)[:3]
        for score, c in scored:
            print(f"    {score:.2f}  {c.home_team} v {c.away_team}")

    print("\n" + RULE)
    print("  Paste all of the above back.")
    print(RULE)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
