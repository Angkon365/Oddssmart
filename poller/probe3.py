#!/usr/bin/env python3
"""
Probe the-odds-api.com v4 — the API this key actually belongs to.

The key 401s on odds-api.io but works here, so the spec's vendor and the
account are two different companies. This establishes three things
before any code is rewritten:

  1. the plan's remaining quota, which the API reports in headers;
  2. whether IN-PLAY (live) football odds are actually returned, since
     the whole product depends on prices moving during a match;
  3. the exact payload shape, so the parser is written against fact.

Costs about 3 credits. Prints shapes and never the key.

    python probe3.py
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import requests                                    # noqa: E402

from oddssmart.config import load_settings          # noqa: E402

BASE = "https://api.the-odds-api.com/v4"
RULE = "=" * 66


def quota(response) -> str:
    h = response.headers
    return (f"used={h.get('x-requests-used','?')} "
            f"remaining={h.get('x-requests-remaining','?')} "
            f"cost_of_this_call={h.get('x-requests-last','?')}")


def get(path: str, key: str, **params):
    url = f"{BASE}/{path}"
    params["apiKey"] = key
    try:
        r = requests.get(url, params=params, timeout=30)
    except requests.RequestException as exc:
        print(f"  network error: {type(exc).__name__}")
        return None, None
    shown = {k: v for k, v in params.items() if k != "apiKey"}
    print(f"  GET /{path} {shown}")
    print(f"  HTTP {r.status_code}   quota: {quota(r)}")
    if r.status_code != 200:
        print(f"  body: {r.text[:200].replace(key, '<REDACTED>')}")
        return None, r
    try:
        return r.json(), r
    except ValueError:
        print("  body was not JSON")
        return None, r


def main() -> int:
    key = load_settings().odds_api_key
    if not key:
        print("ODDS_API_KEY is not set in the project .env.")
        return 1

    print(RULE)
    print("  the-odds-api.com v4 probe")
    print(RULE)
    print(f"\nKey: set ({len(key)} characters)")

    # ---- 1. plan and quota (free endpoint) -------------------------
    print("\n" + RULE)
    print("  1. Sports list, and what the plan has left")
    print(RULE)
    sports, resp = get("sports", key)
    if sports is None:
        print("\nCould not read the sports list. Stopping.")
        return 1

    soccer = [s for s in sports if str(s.get("key", "")).startswith("soccer")]
    active = [s for s in soccer if s.get("active")]
    print(f"\n  {len(sports)} sports, {len(soccer)} football, {len(active)} active")
    for s in active[:12]:
        print(f"    {s['key']:<34} {s.get('title','')}")
    if len(active) > 12:
        print(f"    ... and {len(active) - 12} more")

    if not active:
        print("\nNo active football competitions. Try again during a season.")
        return 2

    # ---- 2. odds, including whether any are in-play ----------------
    print("\n" + RULE)
    print("  2. Odds — and crucially, are any games IN PLAY?")
    print(RULE)

    chosen = next((s for s in active if s["key"] == "soccer_epl"), active[0])
    print(f"\n  Using {chosen['key']} ({chosen.get('title')})")

    odds, _ = get(f"sports/{chosen['key']}/odds", key,
                  regions="uk", markets="h2h", oddsFormat="decimal")
    if not odds:
        print("\n  No odds returned for that competition.")
    else:
        now = datetime.now(timezone.utc)
        started, upcoming = [], []
        for ev in odds:
            try:
                kickoff = datetime.fromisoformat(
                    str(ev.get("commence_time", "")).replace("Z", "+00:00"))
            except ValueError:
                continue
            (started if kickoff <= now else upcoming).append((ev, kickoff))

        print(f"\n  {len(odds)} events: {len(started)} already kicked off, "
              f"{len(upcoming)} upcoming")

        if started:
            print("\n  *** IN-PLAY EVENTS PRESENT — this is what the product needs ***")
        else:
            print("\n  No in-play events in this response.")
            print("  Either nothing is being played right now, or the plan")
            print("  returns pre-match prices only. Re-run during a match to")
            print("  tell those two apart.")

        sample, kickoff = (started or upcoming)[0]
        print(f"\n  Sample event ({'IN PLAY' if started else 'upcoming'}):")
        print(f"    id           {sample.get('id')}")
        print(f"    home_team    {sample.get('home_team')!r}")
        print(f"    away_team    {sample.get('away_team')!r}")
        print(f"    sport_title  {sample.get('sport_title')!r}")
        print(f"    commence     {sample.get('commence_time')}  ({kickoff})")
        books = sample.get("bookmakers") or []
        print(f"    bookmakers   {len(books)}")
        if books:
            b = books[0]
            print(f"      key={b.get('key')!r} last_update={b.get('last_update')}")
            for m in (b.get("markets") or [])[:2]:
                print(f"      market {m.get('key')!r}:")
                for o in (m.get("outcomes") or []):
                    print(f"        name={o.get('name')!r}  price={o.get('price')}")

    # ---- 3. scores, for the live score and match state -------------
    print("\n" + RULE)
    print("  3. Scores — does this carry a live score or a match clock?")
    print(RULE)
    scores, _ = get(f"sports/{chosen['key']}/scores", key, daysFrom=1)
    if scores:
        live = [s for s in scores if not s.get("completed")]
        print(f"\n  {len(scores)} entries, {len(live)} not completed")
        sample = (live or scores)[0]
        print("\n  Sample:")
        for field in ("id", "commence_time", "completed", "home_team", "away_team",
                      "scores", "last_update"):
            print(f"    {field:<14} {sample.get(field)!r}")
        if not any(k in sample for k in ("minute", "elapsed", "clock", "period")):
            print("\n  No match clock in this payload — the minute will have to")
            print("  come from Sofascore, which the poller already queries.")

    print("\n" + RULE)
    print("  Paste all of the above back.")
    print(RULE)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
