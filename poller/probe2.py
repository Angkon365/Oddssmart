#!/usr/bin/env python3
"""
Work out why the authenticated Odds-API endpoints answer 401.

Reading Odds-API's Node SDK shows that `sports` and `bookmakers` are
PUBLIC — they answer without a key. So the earlier run proving `sports`
works said nothing at all about whether the key is good, and everything
that matters (events, odds) sits behind auth.

This walks a ladder from public to authenticated, so the answer is one
of three specific things rather than a guess:

  * every authenticated endpoint 401s  -> the key is not valid or not
    activated; nothing in the code can fix that
  * leagues/events work but events/live 401s -> the key is fine and
    live in-play data is not included in the plan
  * everything works -> it was a transient failure, carry on

    python probe2.py

Prints status codes and response shapes. Never prints the key.
"""
from __future__ import annotations

import sys
from pathlib import Path
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).resolve().parent))

import requests                                    # noqa: E402

from oddssmart.config import load_settings          # noqa: E402

BASE = "https://api2.odds-api.io/v3"
RULE = "=" * 66


def shape(value, depth: int = 0, max_depth: int = 3) -> str:
    pad = "  " * depth
    if depth > max_depth:
        return f"{pad}..."
    if isinstance(value, dict):
        out = []
        for k, v in list(value.items())[:14]:
            if isinstance(v, (dict, list)):
                out.append(f"{pad}{k}:")
                out.append(shape(v, depth + 1, max_depth))
            else:
                out.append(f"{pad}{k}: {type(v).__name__} = {str(v)[:40]!r}")
        return "\n".join(out)
    if isinstance(value, list):
        if not value:
            return f"{pad}[] empty"
        return f"{pad}[list of {len(value)}], first:\n" + shape(value[0], depth + 1, max_depth)
    return f"{pad}{type(value).__name__} = {str(value)[:40]!r}"


def call(label: str, path: str, params: dict, key: str, send_key: bool) -> int:
    """One request. Returns the HTTP status, and never echoes the key."""
    query = dict(params)
    if send_key:
        query["apiKey"] = key
    url = f"{BASE}/{path}"
    safe = f"{url}?{urlencode({**params, **({'apiKey': '<REDACTED>'} if send_key else {})})}"

    print(f"\n--- {label} ---")
    print(f"  {safe}")
    try:
        r = requests.get(url, params=query, timeout=25,
                         headers={"User-Agent": "odds-api-io-node-sdk/1.0.0"})
    except requests.RequestException as exc:
        print(f"  network error: {type(exc).__name__}")
        return 0

    print(f"  HTTP {r.status_code}")
    if r.status_code != 200:
        body = r.text[:300].replace(key, "<REDACTED>") if key else r.text[:300]
        print(f"  body: {body}")
        return r.status_code
    try:
        data = r.json()
    except ValueError:
        print("  body was not JSON")
        return r.status_code
    print(shape(data))
    return r.status_code


def main() -> int:
    settings = load_settings()
    key = settings.odds_api_key
    if not key:
        print("ODDS_API_KEY is not set in the project .env.")
        return 1

    print(RULE)
    print("  Odds-API auth ladder")
    print(RULE)
    print(f"\nBase: {BASE}")
    print(f"Key : set ({len(key)} characters)")

    print("\n" + RULE)
    print("  PUBLIC endpoints — these prove nothing about the key")
    print(RULE)
    call("sports, no key at all", "sports", {}, key, send_key=False)

    print("\n" + RULE)
    print("  AUTHENTICATED endpoints — these are the real test")
    print(RULE)
    leagues = call("leagues?sport=football", "leagues", {"sport": "football"}, key, True)
    events  = call("events?sport=football", "events", {"sport": "football"}, key, True)
    live    = call("events/live?sport=football", "events/live", {"sport": "football"}, key, True)

    print("\n" + RULE)
    print("  Verdict")
    print(RULE)

    auth_codes = [leagues, events, live]
    if all(c == 401 for c in auth_codes):
        print("\nEVERY authenticated endpoint returned 401.")
        print("The key is not being accepted at all. Nothing in this code can")
        print("fix that. Check the Odds-API dashboard for:")
        print("  - whether the key is active, or needs confirming by email")
        print("  - whether it was copied whole (32 characters were sent)")
        print("  - whether the account has an active plan")
    elif live == 401 and any(c == 200 for c in (leagues, events)):
        print("\nThe key works, but live in-play data is not included.")
        print("leagues/events answered; events/live did not. That is a plan")
        print("limit, not a bug — in-play is usually a paid add-on.")
        print("\nThis matters: red-card alerts need in-play odds. Pre-match")
        print("prices cannot show a drop that happens during a match.")
    elif live == 200:
        print("\nLive events are working. Paste this output and the parser")
        print("can be written against the real payload.")
    else:
        print(f"\nMixed result: leagues={leagues} events={events} live={live}")
        print("Paste this whole output.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
