#!/usr/bin/env python3
"""
Explore the Odds-API.io v3 surface and report exactly what it returns.

The first version of this probe pointed at a guessed endpoint and got a
404. The real shape has since been read off Odds-API's own Node SDK
(github.com/odds-api-io/odds-api-node):

    base            https://api2.odds-api.io/v3
    live fixtures   GET events/live?sport=football
    odds, one       GET odds?eventId=...&bookmakers=...
    odds, many      GET odds/multi?eventIds=a,b,c&bookmakers=...
    auth            apiKey query parameter

Two things the SDK could not settle, which is why this walks the API
rather than assuming:

  * the SDK's types and its own examples disagree about how a 1X2 market
    comes back — types say outcomes[{name, odds}], the examples read
    odds.home / odds.draw / odds.away;
  * whether the odds endpoints need a bookmakers value, or default to
    something sensible when it is omitted.

    python probe_odds_api.py

Prints field names, types and a few sample values — never full records,
and never the API key. Safe to paste.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from oddssmart.config import load_settings          # noqa: E402
from oddssmart.http import HttpClient               # noqa: E402

RULE = "=" * 66
BASE = "https://api2.odds-api.io/v3"


def redact(text: str, secret: str) -> str:
    return text.replace(secret, "<REDACTED>") if secret else text


def describe(value, depth: int = 0, max_depth: int = 4) -> str:
    pad = "  " * depth
    if depth > max_depth:
        return f"{pad}..."
    if isinstance(value, dict):
        lines = []
        for key, item in list(value.items())[:20]:
            if isinstance(item, (dict, list)):
                lines.append(f"{pad}{key}:")
                lines.append(describe(item, depth + 1, max_depth))
            else:
                lines.append(f"{pad}{key}: {type(item).__name__} = {str(item)[:44]!r}")
        if len(value) > 20:
            lines.append(f"{pad}... {len(value) - 20} more keys")
        return "\n".join(lines)
    if isinstance(value, list):
        if not value:
            return f"{pad}[] empty"
        out = [f"{pad}[list of {len(value)}], first item:"]
        out.append(describe(value[0], depth + 1, max_depth))
        return "\n".join(out)
    return f"{pad}{type(value).__name__} = {str(value)[:44]!r}"


def show(title: str, payload, key: str) -> None:
    print(f"\n--- {title} ---")
    if payload is None:
        print("  no usable response")
        return
    if isinstance(payload, dict):
        print(f"  object, keys: {list(payload.keys())[:12]}")
    elif isinstance(payload, list):
        print(f"  list of {len(payload)}")
    print(redact(describe(payload), key))


def main() -> int:
    settings = load_settings()
    key = settings.odds_api_key
    http = HttpClient()

    print(RULE)
    print("  Odds-API v3 probe")
    print(RULE)

    if not key:
        print("\nODDS_API_KEY is not set in the project .env.")
        return 1
    print(f"\nBase : {BASE}")
    print(f"Key  : set ({len(key)} characters)")

    # ---- 1. live football fixtures ---------------------------------
    print("\n" + RULE)
    print("  1. GET events/live?sport=football")
    print(RULE)

    events = http.get_json(f"{BASE}/events/live",
                           params={"sport": "football", "apiKey": key})
    show("live events", events, key)

    rows = events if isinstance(events, list) else (
        events.get("data") or events.get("events") or [] if isinstance(events, dict) else []
    )
    if not rows:
        print("\nNo live football fixtures came back.")
        print("If matches are being played right now, the shape or the sport")
        print("slug may differ — section above shows what did arrive.")
        print("Trying the sports list so the right slug can be confirmed:")
        show("sports", http.get_json(f"{BASE}/sports", params={"apiKey": key}), key)
        return 2

    ids = [str(r.get("id")) for r in rows[:3] if isinstance(r, dict) and r.get("id")]
    print(f"\nFixtures returned: {len(rows)}")
    print(f"Sample ids: {ids}")

    # ---- 2. odds for one event, no bookmakers filter ----------------
    print("\n" + RULE)
    print("  2. GET odds?eventId=<first>   (no bookmakers filter)")
    print(RULE)
    if ids:
        show("odds, unfiltered",
             http.get_json(f"{BASE}/odds", params={"eventId": ids[0], "apiKey": key}), key)

        # ---- 3. same, naming a bookmaker ---------------------------
        print("\n" + RULE)
        print("  3. GET odds?eventId=<first>&bookmakers=bet365")
        print(RULE)
        show("odds, bet365",
             http.get_json(f"{BASE}/odds",
                           params={"eventId": ids[0], "bookmakers": "bet365", "apiKey": key}), key)

        # ---- 4. batched, which is what the poller would use ---------
        print("\n" + RULE)
        print("  4. GET odds/multi?eventIds=<up to 3>")
        print(RULE)
        show("odds/multi",
             http.get_json(f"{BASE}/odds/multi",
                           params={"eventIds": ",".join(ids), "apiKey": key}), key)

    # ---- 5. what bookmakers this key may use -----------------------
    print("\n" + RULE)
    print("  5. GET bookmakers   (which ones this key can request)")
    print(RULE)
    books = http.get_json(f"{BASE}/bookmakers", params={"apiKey": key})
    if isinstance(books, list):
        names = [b.get("name") or b.get("slug") for b in books[:25] if isinstance(b, dict)]
        print(f"\n  {len(books)} bookmakers. First 25: {names}")
    else:
        show("bookmakers", books, key)

    print("\n" + RULE)
    print("  Done — paste all of the above back.")
    print(RULE)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
