#!/usr/bin/env python3
"""
Find a request shape Sofascore will accept.

Sofascore answered 403 from a normal home connection, so this is the
service refusing the client rather than any network in the way. Their
API is undocumented and rejects anything that does not look like a
browser; the previous attempt sent a truncated User-Agent with no
Referer, which is an easy thing for them to filter on.

This tries progressively more browser-like requests against two hosts
and reports which combination, if any, gets through.

    python probe6.py

Free, and read-only.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import requests                                    # noqa: E402

RULE = "=" * 66
PATH = "sport/football/events/live"

CHROME_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
             "AppleWebKit/537.36 (KHTML, like Gecko) "
             "Chrome/126.0.0.0 Safari/537.36")

ATTEMPTS = [
    ("bare — no headers at all", "https://api.sofascore.com/api/v1", {}),
    ("thin UA (what failed before)", "https://api.sofascore.com/api/v1", {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)",
    }),
    ("full Chrome UA", "https://api.sofascore.com/api/v1", {
        "User-Agent": CHROME_UA,
    }),
    ("Chrome UA + Referer + Origin", "https://api.sofascore.com/api/v1", {
        "User-Agent": CHROME_UA,
        "Accept": "*/*",
        "Accept-Language": "en-US,en;q=0.9",
        "Referer": "https://www.sofascore.com/",
        "Origin": "https://www.sofascore.com",
    }),
    ("full browser header set", "https://api.sofascore.com/api/v1", {
        "User-Agent": CHROME_UA,
        "Accept": "*/*",
        "Accept-Language": "en-US,en;q=0.9",
        "Accept-Encoding": "gzip, deflate, br",
        "Referer": "https://www.sofascore.com/",
        "Origin": "https://www.sofascore.com",
        "Connection": "keep-alive",
        "Sec-Fetch-Dest": "empty",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Site": "same-site",
        "Cache-Control": "no-cache",
        "Pragma": "no-cache",
    }),
    ("www host, full headers", "https://www.sofascore.com/api/v1", {
        "User-Agent": CHROME_UA,
        "Accept": "*/*",
        "Accept-Language": "en-US,en;q=0.9",
        "Referer": "https://www.sofascore.com/football",
        "Sec-Fetch-Dest": "empty",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Site": "same-origin",
    }),
]


def main() -> int:
    print(RULE)
    print("  Sofascore — which request shape is accepted?")
    print(RULE)

    winner = None
    for label, base, headers in ATTEMPTS:
        url = f"{base}/{PATH}"
        try:
            r = requests.get(url, headers=headers, timeout=25)
        except requests.RequestException as exc:
            print(f"\n  {label}\n    network error: {type(exc).__name__}")
            continue

        print(f"\n  {label}")
        print(f"    {base}")
        print(f"    HTTP {r.status_code}   {len(r.content)} bytes")
        if r.status_code == 200:
            try:
                data = r.json()
                events = data.get("events", data) if isinstance(data, dict) else data
                print(f"    ACCEPTED — {len(events)} live events")
                if winner is None:
                    winner = (label, base, headers, events)
            except ValueError:
                print("    200 but the body was not JSON (a challenge page?)")
        else:
            body = r.text[:120].replace("\n", " ")
            print(f"    refused: {body}")

    print("\n" + RULE)
    print("  Verdict")
    print(RULE)

    if winner is None:
        print("\n  Every shape was refused.")
        print("\n  Sofascore is blocking this client outright, and no header")
        print("  combination gets past it. That makes it unusable as the")
        print("  red-card source without something heavier — a headless")
        print("  browser, or a paid feed with a supported API.")
        print("\n  Worth saying plainly: an undocumented endpoint that blocks")
        print("  callers is a poor foundation for a paid product. It can be")
        print("  turned off without warning, and the alerts stop.")
        return 1

    label, base, headers, events = winner
    print(f"\n  ACCEPTED using: {label}")
    print(f"  Host: {base}")
    print(f"  Live events: {len(events)}")
    print("\n  Headers that worked:")
    for k, v in headers.items():
        print(f"    {k}: {v[:60]}")

    if events:
        sample = events[0]
        print("\n  First live event — the fields the poller needs:")
        for field in ("id", "startTimestamp", "homeTeam", "awayTeam",
                      "homeScore", "awayScore", "status", "time"):
            value = sample.get(field)
            if isinstance(value, dict):
                trimmed = {k: value[k] for k in list(value)[:6]}
                print(f"    {field}: {json.dumps(trimmed)[:150]}")
            else:
                print(f"    {field}: {value!r}")

    print("\n  Paste this output.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
