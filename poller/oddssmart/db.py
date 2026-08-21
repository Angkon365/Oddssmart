"""
Database access for the poller.

The poller and the website never call each other — they meet only in
MySQL (spec section 2). This module holds every statement the poller
runs, all of them parameterised.

On Hostinger this connects over the internet, so Remote MySQL has to be
enabled and the poller's IP whitelisted (spec section 5). See the README.
"""
from __future__ import annotations

import logging
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Iterator

import pymysql
from pymysql.cursors import DictCursor

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class MatchRow:
    """What the poller knows about a fixture, ready for the matches table."""

    sport: str
    external_id: str
    league: str | None
    home_team: str
    away_team: str
    status: str
    home_score: int
    away_score: int
    minute: int | None
    home_red_cards: int
    away_red_cards: int
    kickoff_utc: str | None = None


class Database:
    """
    A lazily-opened MySQL connection that reconnects when it drops.

    A poller runs for weeks; a connection held open across a network
    hiccup will fail silently on the write that matters, so every query
    pings first and reconnects if needed.
    """

    def __init__(
        self, host: str, port: int, user: str, password: str, name: str,
        *, connect_timeout: int = 10,
    ) -> None:
        self._settings = dict(
            host=host, port=port, user=user, password=password, database=name,
            charset="utf8mb4", cursorclass=DictCursor, autocommit=True,
            connect_timeout=connect_timeout,
        )
        self._conn: pymysql.connections.Connection | None = None

    def connect(self) -> pymysql.connections.Connection:
        if self._conn is None:
            self._conn = pymysql.connect(**self._settings)  # type: ignore[arg-type]
            # Line the session clock up with the website's, so fired_at
            # and the dashboard's delay window agree on what "now" is.
            with self._conn.cursor() as cur:
                cur.execute("SET time_zone = '+00:00'")
        else:
            self._conn.ping(reconnect=True)
        return self._conn

    def close(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            except Exception:  # noqa: BLE001 - closing must never raise
                pass
            self._conn = None

    @contextmanager
    def cursor(self) -> Iterator[Any]:
        conn = self.connect()
        with conn.cursor() as cur:
            yield cur

    # -- reads ---------------------------------------------------------

    def ping(self) -> bool:
        try:
            with self.cursor() as cur:
                cur.execute("SELECT 1 AS ok")
                return cur.fetchone() is not None
        except pymysql.MySQLError as exc:
            log.error("Database ping failed: %s", exc)
            return False

    def recent_alert_exists(
        self, sport: str, external_id: str, minute: int | None, within_minutes: int
    ) -> bool:
        """
        Has an equivalent alert already fired recently?

        The in-memory cooldown covers a single run; this covers restarts,
        which would otherwise re-alert every match the moment the poller
        came back up.
        """
        with self.cursor() as cur:
            cur.execute(
                """
                SELECT 1
                  FROM alerts a
                  JOIN matches m ON m.id = a.match_id
                 WHERE m.sport = %s
                   AND m.external_id = %s
                   AND a.alert_type = 'red_card_drop'
                   AND (%s IS NULL OR a.minute = %s)
                   AND a.fired_at > DATE_SUB(UTC_TIMESTAMP(), INTERVAL %s MINUTE)
                 LIMIT 1
                """,
                (sport, external_id, minute, minute, within_minutes),
            )
            return cur.fetchone() is not None

    # -- writes --------------------------------------------------------

    def upsert_match(self, row: MatchRow) -> int:
        """
        Insert or refresh a fixture, returning its id.

        LAST_INSERT_ID(id) in the update branch makes lastrowid correct
        on both paths, so the caller gets an id either way.
        """
        with self.cursor() as cur:
            cur.execute(
                """
                INSERT INTO matches
                    (sport, external_id, league, home_team, away_team, kickoff_utc,
                     status, home_score, away_score, minute,
                     home_red_cards, away_red_cards, updated_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, UTC_TIMESTAMP())
                ON DUPLICATE KEY UPDATE
                    id             = LAST_INSERT_ID(id),
                    league         = VALUES(league),
                    home_team      = VALUES(home_team),
                    away_team      = VALUES(away_team),
                    status         = VALUES(status),
                    home_score     = VALUES(home_score),
                    away_score     = VALUES(away_score),
                    minute         = VALUES(minute),
                    home_red_cards = VALUES(home_red_cards),
                    away_red_cards = VALUES(away_red_cards),
                    updated_at     = UTC_TIMESTAMP()
                """,
                (
                    row.sport, row.external_id, row.league, row.home_team, row.away_team,
                    row.kickoff_utc, row.status, row.home_score, row.away_score,
                    row.minute or 0, row.home_red_cards, row.away_red_cards,
                ),
            )
            return int(cur.lastrowid)

    def insert_alert(
        self,
        *,
        sport: str,
        match_id: int | None,
        home_team: str,
        away_team: str,
        league: str | None,
        minute: int | None,
        score: str,
        trigger_detail: str,
        odds_before: float | None,
        odds_after: float | None,
        tier_required: str = "starter",
    ) -> int:
        with self.cursor() as cur:
            cur.execute(
                """
                INSERT INTO alerts
                    (sport, match_id, alert_type, home_team, away_team, league,
                     minute, score, trigger_detail, odds_before, odds_after,
                     tier_required, fired_at)
                VALUES (%s, %s, 'red_card_drop', %s, %s, %s, %s, %s, %s, %s, %s, %s,
                        UTC_TIMESTAMP())
                """,
                (
                    sport, match_id, home_team, away_team, league, minute, score,
                    trigger_detail, odds_before, odds_after, tier_required,
                ),
            )
            return int(cur.lastrowid)
