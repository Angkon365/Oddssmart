-- =====================================================================
--  OddsSmart — Development seed data
--
--  Import AFTER schema.sql:
--      mysql -u USER -p DBNAME < sql/seed.sql
--
--  Gives you one verified test user plus a handful of sample matches and
--  alerts, so the dashboard (build order step 4) can be built and tested
--  before the Python poller exists.
--
--  TEST LOGIN:  test@oddssmart.local  /  TestPass123!
--
--  !! DEVELOPMENT ONLY — never import this into production. !!
-- =====================================================================

SET NAMES utf8mb4;
SET time_zone = '+00:00';

-- Idempotent: wipe seeded rows so this file can be re-run safely.
SET FOREIGN_KEY_CHECKS = 0;
TRUNCATE TABLE user_alert_views;
TRUNCATE TABLE alerts;
TRUNCATE TABLE matches;
TRUNCATE TABLE subscriptions;
TRUNCATE TABLE users;
SET FOREIGN_KEY_CHECKS = 1;

-- ---------------------------------------------------------------------
-- Test user — password is TestPass123! (bcrypt via password_hash)
-- Verified already, so the dashboard is reachable without an email round-trip.
-- ---------------------------------------------------------------------
INSERT INTO users (id, email, password_hash, display_name, telegram_handle, email_verified, verify_token)
VALUES (
    1,
    'test@oddssmart.local',
    '$2y$12$tgYEhomtBQJegAxiws0y2ORMypC25XNN3JlbSlm7SppmXBz7kqNxC',
    'Test User',
    '@testuser',
    1,
    NULL
);

INSERT INTO subscriptions (user_id, tier, status, paypal_subscription_id, current_period_end)
VALUES (1, 'pro', 'active', NULL, DATE_ADD(UTC_TIMESTAMP(), INTERVAL 30 DAY));

-- ---------------------------------------------------------------------
-- Sample matches
-- ---------------------------------------------------------------------
INSERT INTO matches
    (id, sport, external_id, league, home_team, away_team, kickoff_utc, status,
     home_score, away_score, minute, home_red_cards, away_red_cards, updated_at)
VALUES
    (1, 'football', 'sofa-11405123', 'Premier League',
     'Brighton', 'Aston Villa',  DATE_SUB(UTC_TIMESTAMP(), INTERVAL 62 MINUTE), 'live',
     1, 1, 58, 0, 1, UTC_TIMESTAMP()),

    (2, 'football', 'sofa-11405871', 'La Liga',
     'Real Betis', 'Osasuna',    DATE_SUB(UTC_TIMESTAMP(), INTERVAL 40 MINUTE), 'live',
     0, 0, 36, 1, 0, UTC_TIMESTAMP()),

    (3, 'football', 'sofa-11406440', 'Serie A',
     'Torino', 'Bologna',        DATE_SUB(UTC_TIMESTAMP(), INTERVAL 95 MINUTE), 'ft',
     2, 1, 90, 0, 1, UTC_TIMESTAMP()),

    (4, 'football', 'sofa-11407002', 'Bundesliga',
     'Mainz', 'Werder Bremen',   DATE_ADD(UTC_TIMESTAMP(), INTERVAL 3 HOUR), 'upcoming',
     0, 0, 0, 0, 0, UTC_TIMESTAMP());

-- ---------------------------------------------------------------------
-- Sample alerts — staggered timestamps so "recent vs delayed" tier gating
-- (build order step 5) has something meaningful to filter on.
-- ---------------------------------------------------------------------
INSERT INTO alerts
    (sport, match_id, alert_type, home_team, away_team, league, minute, score,
     trigger_detail, odds_before, odds_after, tier_required, fired_at)
VALUES
    ('football', 1, 'red_card_drop', 'Brighton', 'Aston Villa', 'Premier League', 57, '1-1',
     'Away team red card (Aston Villa, 56'') — Aston Villa win odds drifted 3.10 -> 4.75 (+53%)',
     3.10, 4.75, 'starter', DATE_SUB(UTC_TIMESTAMP(), INTERVAL 2 MINUTE)),

    ('football', 2, 'red_card_drop', 'Real Betis', 'Osasuna', 'La Liga', 34, '0-0',
     'Home team red card (Real Betis, 33'') — Real Betis win odds drifted 2.05 -> 3.40 (+66%)',
     2.05, 3.40, 'starter', DATE_SUB(UTC_TIMESTAMP(), INTERVAL 9 MINUTE)),

    ('football', 3, 'red_card_drop', 'Torino', 'Bologna', 'Serie A', 71, '2-1',
     'Away team red card (Bologna, 70'') — Bologna win odds drifted 4.20 -> 7.50 (+79%)',
     4.20, 7.50, 'starter', DATE_SUB(UTC_TIMESTAMP(), INTERVAL 26 MINUTE)),

    ('football', 3, 'red_card_drop', 'Torino', 'Bologna', 'Serie A', 44, '1-1',
     'Home team red card (Torino, 43'') — Torino win odds drifted 1.85 -> 2.60 (+41%)',
     1.85, 2.60, 'free', DATE_SUB(UTC_TIMESTAMP(), INTERVAL 55 MINUTE)),

    ('football', 1, 'red_card_drop', 'Brighton', 'Aston Villa', 'Premier League', 22, '0-1',
     'Away team red card (Aston Villa, 21'') — Aston Villa win odds drifted 2.90 -> 3.95 (+36%)',
     2.90, 3.95, 'starter', DATE_SUB(UTC_TIMESTAMP(), INTERVAL 88 MINUTE));

-- One alert already marked as seen by the test user.
INSERT INTO user_alert_views (user_id, alert_id) VALUES (1, 5);
