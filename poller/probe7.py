#!/usr/bin/env python3
"""
Verify an API-Football key and the four things the poller needs from it.

Sofascore blocks this client outright and the odds feed carries no match
clock, so API-Football is taking over both roles. Before anything is
rewritten, this confirms against the live service:

  1. the plan, and how much of the daily allowance is left;
  2. live fixtures, WITH the elapsed minute the other feed lacked;
  3. match events, so red cards can be read with a team and a minute;
  4. in-play odds, which on most plans is a paid feature.

The fourth is the one that decides the design. If in-play odds are
included, this single provider replaces both feeds and the awkward
business of matching fixtures across providers by team name disappears —
the same fixture id serves odds and events alike.

Set the key in the project .env first:

    APIFOOTBALL_KEY=your_key_here

then:

    python probe7.py

Costs about 4 requests. Never prints the key.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import requests                                    # noqa: E402

from oddssmart.config import load_env, find_env_file   # noqa: E402

DIRECT = "https://v3.football.api-sports.io"
RAPID = "https://api-football-v1.p.rapidapi.com/v3"
RULE = "=" * 66


def call(base: str, path: str, headers: dict, **params):
    url = f"{base}/{path}"
    try:
        r = requests.get(url, headers=headers, params=params, timeout=30)
    except requests.RequestException as exc:
        print(f"  network error: {type(exc).__name__}")
        return None
    print(f"  GET /{path} {params or ''} -> HTTP {r.status_code}")
    if r.status_code != 200:
        print(f"  body: {r.text[:200]}")
        return None
    try:
        data = r.json()
    except ValueError:
        print("  body was not JSON")
        return None
    errors = data.get("errors")
    if errors and errors != []:
        print(f"  API reported errors: {errors}")
        return None
    return data


def main() -> int:
    env = load_env(find_env_file())
    key = env.get("APIFOOTBALL_KEY", "").strip()
    if not key:
        print("APIFOOTBALL_KEY is not set in the project .env.")
        print("\nGet one from dashboard.api-football.com, then add:")
        print("    APIFOOTBALL_KEY=your_key_here")
        return 1

    # The direct host and the RapidAPI proxy authenticate differently.
    base, headers = DIRECT, {"x-apisports-key": key}

    print(RULE)
    print("  API-Football probe")
    print(RULE)
    print(f"\nKey: set ({len(key)} characters)")

    # ---- 1. plan and quota -----------------------------------------
    print("\n" + RULE)
    print("  1. Account and plan")
    print(RULE)
    status = call(base, "status", headers)
    if status is None:
        print("\n  The direct host rejected the key. Trying the RapidAPI route.")
        base, headers = RAPID, {
            "x-rapidapi-key": key,
            "x-rapidapi-host": "api-football-v1.p.rapidapi.com",
        }
        status = call(base, "status", headers)
        if status is None:
            print("\n  Neither route accepted the key. Check it in the dashboard.")
            return 1

    resp = status.get("response") or {}
    sub = resp.get("subscription") or {}
    req = resp.get("requests") or {}
    print(f"\n  plan       : {sub.get('plan')}")
    print(f"  active to  : {sub.get('end')}")
    print(f"  requests   : {req.get('current')} used of {req.get('limit_day')} per day")

    # ---- 2. live fixtures, with the clock --------------------------
    print("\n" + RULE)
    print("  2. Live fixtures — and the elapsed minute")
    print(RULE)
    live = call(base, "fixtures", headers, live="all")
    fixtures = (live or {}).get("response") or []
    print(f"\n  {len(fixtures)} matches in play")

    if not fixtures:
        print("\n  Nothing live. The remaining checks need a match in progress,")
        print("  so re-run during a fixture.")
        return 2

    f = fixtures[0]
    fx, teams, goals = f.get("fixture", {}), f.get("teams", {}), f.get("goals", {})
    league = f.get("league", {})
    status_block = fx.get("status", {})
    print("\n  First live fixture:")
    print(f"    fixture.id            {fx.get('id')}")
    print(f"    status.short          {status_block.get('short')!r}")
    print(f"    status.elapsed        {status_block.get('elapsed')!r}   <-- the match clock")
    print(f"    league.name           {league.get('name')!r} ({league.get('country')!r})")
    print(f"    teams.home            id={(teams.get('home') or {}).get('id')} "
          f"{(teams.get('home') or {}).get('name')!r}")
    print(f"    teams.away            id={(teams.get('away') or {}).get('id')} "
          f"{(teams.get('away') or {}).get('name')!r}")
    print(f"    goals                 {goals.get('home')} - {goals.get('away')}")

    fixture_id = fx.get("id")

    # ---- 3. events, i.e. the red cards -----------------------------
    print("\n" + RULE)
    print("  3. Events for that fixture — cards")
    print(RULE)
    events = call(base, "fixtures/events", headers, fixture=fixture_id)
    rows = (events or {}).get("response") or []
    print(f"\n  {len(rows)} events")
    kinds = {}
    for row in rows:
        kinds[row.get("type")] = kinds.get(row.get("type"), 0) + 1
    print(f"  types: {kinds}")

    cards = [r for r in rows if r.get("type") == "Card"]
    if cards:
        print(f"\n  {len(cards)} cards. First one in full:")
        c = cards[0]
        print(f"    time.elapsed   {(c.get('time') or {}).get('elapsed')!r}")
        print(f"    time.extra     {(c.get('time') or {}).get('extra')!r}")
        print(f"    team.id        {(c.get('team') or {}).get('id')!r}  <-- attribution by ID")
        print(f"    team.name      {(c.get('team') or {}).get('name')!r}")
        print(f"    player.name    {(c.get('player') or {}).get('name')!r}")
        print(f"    type           {c.get('type')!r}")
        print(f"    detail         {c.get('detail')!r}   <-- 'Red Card' or 'Second Yellow card'")
        print("\n  Every card detail seen in this match:")
        for c in cards:
            print(f"    {(c.get('time') or {}).get('elapsed')}'  "
                  f"{c.get('detail')!r}  {(c.get('team') or {}).get('name')!r}")
    else:
        print("\n  No cards in this match yet — normal, not a failure.")

    # ---- 4. in-play odds, the deciding question --------------------
    print("\n" + RULE)
    print("  4. In-play odds — does the plan include them?")
    print(RULE)
    odds = call(base, "odds/live", headers)
    if odds is None:
        print("\n  In-play odds are NOT available on this plan.")
        print("  Keeping the-odds-api.com for prices would then be the answer,")
        print("  with API-Football supplying only cards and the clock.")
    else:
        rows = odds.get("response") or []
        print(f"\n  {len(rows)} fixtures with live odds")
        if rows:
            sample = rows[0]
            print(f"    fixture.id   {(sample.get('fixture') or {}).get('id')}")
            markets = sample.get("odds") or []
            print(f"    markets      {len(markets)}")
            winner = next((m for m in markets
                           if "match winner" in str(m.get("name", "")).lower()), None)
            if winner:
                print(f"\n    '{winner.get('name')}' values:")
                for v in winner.get("values") or []:
                    print(f"      value={v.get('value')!r}  odd={v.get('odd')!r}  "
                          f"suspended={v.get('suspended')!r}")
                print("\n    Note the values are labelled Home/Draw/Away, so no")
                print("    mapping from team names is needed.")
            else:
                print("    market names available:")
                for m in markets[:12]:
                    print(f"      {m.get('name')!r}")

    print("\n" + RULE)
    print("  Paste all of the above back.")
    print(RULE)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
