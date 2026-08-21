#!/usr/bin/env python3
"""
Does this plan actually return IN-PLAY football odds?

The earlier run checked only the EPL, at a moment when nothing was being
played, so "0 in-play events" proved nothing. This scans several leagues
across time zones until it finds a match that has already kicked off,
then checks whether its prices are genuinely moving.

That last part is the real test. An event can appear in the feed after
kickoff while its prices sit frozen at the pre-match numbers — which
would be useless here, because the whole product is detecting a move
during the match.

Costs 1 credit per league checked, and stops as soon as it finds a live
one. The budget below caps the spend.

    python probe4.py            # scan the default list
    python probe4.py soccer_brazil_campeonato   # check one league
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
CREDIT_BUDGET = 25

# Ordered so that whatever the hour, something near the top is likely to
# be in progress somewhere.
CANDIDATES = [
    "soccer_brazil_campeonato", "soccer_brazil_serie_b",
    "soccer_argentina_primera_division", "soccer_chile_campeonato",
    "soccer_conmebol_copa_libertadores", "soccer_conmebol_copa_sudamericana",
    "soccer_usa_mls", "soccer_mexico_ligamx",
    "soccer_epl", "soccer_efl_champ", "soccer_spain_la_liga",
    "soccer_italy_serie_a", "soccer_germany_bundesliga", "soccer_france_ligue_one",
    "soccer_uefa_champs_league", "soccer_japan_j_league",
    "soccer_korea_kleague1", "soccer_china_superleague",
    "soccer_australia_aleague", "soccer_netherlands_eredivisie",
]


def main() -> int:
    key = load_settings().odds_api_key
    if not key:
        print("ODDS_API_KEY is not set.")
        return 1

    leagues = sys.argv[1:] or CANDIDATES
    now = datetime.now(timezone.utc)

    print(RULE)
    print("  In-play check — the-odds-api.com")
    print(RULE)
    print(f"\nNow: {now:%Y-%m-%d %H:%M} UTC")
    print(f"Scanning up to {min(len(leagues), CREDIT_BUDGET)} leagues, 1 credit each.\n")

    spent = 0
    for league in leagues:
        if spent >= CREDIT_BUDGET:
            print(f"\nStopped at the {CREDIT_BUDGET}-credit budget.")
            break
        try:
            r = requests.get(f"{BASE}/sports/{league}/odds",
                             params={"apiKey": key, "regions": "uk",
                                     "markets": "h2h", "oddsFormat": "decimal"},
                             timeout=30)
        except requests.RequestException as exc:
            print(f"  {league:<36} network error: {type(exc).__name__}")
            continue

        spent += int(r.headers.get("x-requests-last", 1) or 1)
        if r.status_code != 200:
            print(f"  {league:<36} HTTP {r.status_code}")
            continue

        events = r.json()
        live = []
        for ev in events:
            try:
                start = datetime.fromisoformat(
                    str(ev.get("commence_time", "")).replace("Z", "+00:00"))
            except ValueError:
                continue
            if start <= now:
                live.append((ev, start))

        flag = f"{len(live)} IN PLAY" if live else "none live"
        print(f"  {league:<36} {len(events):>3} events, {flag}")

        if not live:
            continue

        # ---- found one: is it actually pricing in-play? -------------
        ev, start = live[0]
        minutes_in = (now - start).total_seconds() / 60
        print("\n" + RULE)
        print("  LIVE MATCH FOUND")
        print(RULE)
        print(f"\n  {ev.get('home_team')} v {ev.get('away_team')}  ({league})")
        print(f"  kicked off {minutes_in:.0f} minutes ago")

        books = ev.get("bookmakers") or []
        print(f"  {len(books)} bookmakers quoting")
        if not books:
            print("\n  No prices at all for a live match — pre-match only.")
            return 2

        stale = 0
        print("\n  bookmaker            last_update            age")
        for b in books[:8]:
            try:
                upd = datetime.fromisoformat(
                    str(b.get("last_update", "")).replace("Z", "+00:00"))
                age = (now - upd).total_seconds() / 60
            except ValueError:
                print(f"    {b.get('key','?'):<20} unparseable")
                continue
            if age > minutes_in:
                stale += 1
            print(f"    {b.get('key','?'):<20} {b.get('last_update')}  {age:.0f} min ago")

        m = next((m for m in (books[0].get("markets") or []) if m.get("key") == "h2h"), None)
        if m:
            print("\n  current h2h prices:")
            for o in m.get("outcomes") or []:
                print(f"    {o.get('name'):<24} {o.get('price')}")

        print("\n" + RULE)
        print("  Verdict")
        print(RULE)
        if stale >= len(books[:8]):
            print("\n  Prices exist but every one was last updated BEFORE kickoff.")
            print("  That is a pre-match feed. Red-card detection cannot work on")
            print("  it, because the numbers never move during the match.")
            return 2
        print("\n  Prices have updated SINCE kickoff — this is a live feed.")
        print("  That is what the product needs. Paste this output.")
        return 0

    print("\n" + RULE)
    print("  No live match found in any league scanned.")
    print(RULE)
    print("\n  Inconclusive rather than negative — it just means nothing was")
    print("  being played. Re-run during a fixture, or pass a league that you")
    print("  know is in progress:")
    print("    python probe4.py soccer_brazil_campeonato")
    print(f"\n  Credits spent this run: {spent}")
    return 3


if __name__ == "__main__":
    raise SystemExit(main())
