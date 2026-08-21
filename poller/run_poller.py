#!/usr/bin/env python3
"""
OddsSmart poller entrypoint (spec section 5).

    python run_poller.py               # run the loop
    python run_poller.py --once        # a single pass, then exit
    python run_poller.py --dry-run     # detect and log, write nothing
    python run_poller.py --check       # verify configuration and connections

Runs on a Kubuntu box now and a VPS later. It never talks to the website
directly — the shared MySQL database is the only thing between them.
"""
from __future__ import annotations

import argparse
import logging
import signal
import sys
import time
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from oddssmart.config import load_settings                      # noqa: E402
from oddssmart.db import Database                               # noqa: E402
from oddssmart.http import HttpClient                           # noqa: E402
from oddssmart.odds_api import OddsApiClient                    # noqa: E402
from oddssmart.pipeline import Poller                           # noqa: E402
from oddssmart.sofascore import SofascoreClient                 # noqa: E402
from oddssmart.telegram import TelegramNotifier                 # noqa: E402

log = logging.getLogger("oddssmart")

_stopping = False


def _handle_signal(signum, _frame) -> None:
    """Finish the pass in flight, then stop — never mid-write."""
    global _stopping
    _stopping = True
    log.info("Signal %s received; shutting down after this cycle.", signum)


def build_poller(settings, *, http: HttpClient | None = None) -> tuple[Poller, Database | None]:
    http = http or HttpClient()

    database: Database | None = None
    if settings.db_configured and not settings.dry_run:
        database = Database(
            settings.db_host, settings.db_port,
            settings.db_user, settings.db_pass, settings.db_name,
        )

    notifier = TelegramNotifier(settings.telegram_token, settings.telegram_group_id, http)

    poller = Poller(
        settings=settings,
        odds_source=OddsApiClient(
            settings.odds_api_key, settings.odds_api_base, http,
            leagues=list(settings.odds_leagues),
            regions=settings.odds_regions,
            markets=settings.odds_markets,
            preferred_bookmaker=settings.odds_bookmaker or None,
        ),
        incidents=SofascoreClient(settings.sofascore_base, http),
        database=database,
        notifier=notifier,
        clock=time.time,
    )
    return poller, database


def run_check(settings) -> int:
    """Verify everything the poller depends on, and say what is missing."""
    problems: list[str] = []

    missing = settings.missing_required()
    if missing:
        problems.append("Missing configuration: " + ", ".join(missing))

    print(f"Environment      : {'dry run' if settings.dry_run else 'live'}")
    print(f"Poll interval    : {settings.poll_interval_seconds}s")
    print(f"Drift threshold  : +{settings.lengthen_threshold * 100:.0f}% over "
          f"{settings.lookback_min_seconds}-{settings.lookback_max_seconds}s")
    print(f"Red card window  : {settings.red_card_window_minutes} min")
    print(f"Alert cooldown   : {settings.cooldown_minutes} min")
    print(f"Odds API key     : {'set' if settings.odds_api_key else 'MISSING'}")
    print(f"Competitions     : {', '.join(settings.odds_leagues)}")
    print(f"Bookmaker        : {settings.odds_bookmaker or 'median across all'}")
    credits_per_hour = len(settings.odds_leagues) * (3600 / max(settings.poll_interval_seconds, 1))
    print(f"Credit burn      : ~{credits_per_hour:.0f}/hour while running "
          f"({len(settings.odds_leagues)} league(s) every {settings.poll_interval_seconds}s)")
    print(f"Telegram         : {'configured' if settings.telegram_configured else 'not configured'}")

    if settings.db_configured:
        database = Database(
            settings.db_host, settings.db_port,
            settings.db_user, settings.db_pass, settings.db_name,
        )
        reachable = database.ping()
        print(f"Database         : {settings.db_user}@{settings.db_host}:{settings.db_port}"
              f"/{settings.db_name} — {'reachable' if reachable else 'UNREACHABLE'}")
        if not reachable:
            problems.append(
                "Cannot reach MySQL. On Hostinger, enable Remote MySQL and "
                "whitelist this machine's public IP."
            )
        database.close()
    else:
        print("Database         : NOT CONFIGURED")
        problems.append("Missing DB_NAME / DB_USER")

    if problems:
        print("\nProblems:")
        for problem in problems:
            print(f"  - {problem}")
        return 1

    print("\nAll checks passed.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="OddsSmart red-card odds-drop poller")
    parser.add_argument("--once", action="store_true", help="run a single cycle and exit")
    parser.add_argument("--dry-run", action="store_true",
                        help="detect and log, but write nothing and post nothing")
    parser.add_argument("--check", action="store_true",
                        help="verify configuration and connections, then exit")
    parser.add_argument("--interval", type=int, default=None,
                        help="override the poll interval in seconds")
    parser.add_argument("--log-level", default=None, help="DEBUG, INFO, WARNING, ERROR")
    args = parser.parse_args(argv)

    settings = load_settings()
    if args.dry_run:
        settings = replace(settings, dry_run=True)
    if args.interval:
        settings = replace(settings, poll_interval_seconds=args.interval)
    if args.log_level:
        settings = replace(settings, log_level=args.log_level)

    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    if args.check:
        return run_check(settings)

    missing = settings.missing_required()
    if missing and not settings.dry_run:
        log.error("Cannot start: missing %s. Run --check for details.", ", ".join(missing))
        return 1

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    poller, database = build_poller(settings)
    log.info(
        "Poller started (%s, every %ds, +%.0f%% drift, %dmin cooldown)",
        "DRY RUN" if settings.dry_run else "live",
        settings.poll_interval_seconds,
        settings.lengthen_threshold * 100,
        settings.cooldown_minutes,
    )

    consecutive_failures = 0
    try:
        while True:
            started = time.time()
            try:
                stats = poller.run_cycle()
                consecutive_failures = 0
                log.info("Cycle: %s", stats.summary())
            except Exception as exc:  # noqa: BLE001 - the loop must outlive one bad cycle
                consecutive_failures += 1
                log.exception("Cycle failed (%d in a row): %s", consecutive_failures, exc)
                if consecutive_failures >= 10:
                    log.error("Ten consecutive failures; stopping so the problem is noticed.")
                    return 1

            if args.once or _stopping:
                break

            # Back off when things are going badly, so a broken upstream
            # is not hammered every 45 seconds.
            interval = settings.poll_interval_seconds * (1 + min(consecutive_failures, 4))
            elapsed = time.time() - started
            time.sleep(max(1.0, interval - elapsed))
    finally:
        if database is not None:
            database.close()

    log.info("Poller stopped.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
