-- =====================================================================
--  OddsSmart — Database schema
--  Target: MySQL 8.x (Hostinger). Also runs on MariaDB 10.11+.
--
--  Import:  mysql -u USER -p DBNAME < sql/schema.sql
--
--  Note on `sport`: every sport-aware table carries a VARCHAR `sport`
--  column defaulting to 'football'. Cricket (or any other sport) can be
--  added later by writing rows with a different value — no schema change
--  and no football-hardcoded logic anywhere.
-- =====================================================================

SET NAMES utf8mb4;
SET time_zone = '+00:00';

-- ---------------------------------------------------------------------
-- Users
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS users (
    id              INT AUTO_INCREMENT PRIMARY KEY,
    email           VARCHAR(255) UNIQUE NOT NULL,
    password_hash   VARCHAR(255) NOT NULL,
    display_name    VARCHAR(100),
    telegram_handle VARCHAR(100),
    created_at      DATETIME DEFAULT CURRENT_TIMESTAMP,
    email_verified  TINYINT DEFAULT 0,
    verify_token    VARCHAR(64),
    -- Throttling for verification-email resends. Not in section 4, but
    -- without them anyone holding a session for an unverified account can
    -- use the resend button to mail-bomb the address it belongs to.
    verify_sent_at    DATETIME NULL,
    verify_send_count INT NOT NULL DEFAULT 0,
    KEY idx_users_verify_token (verify_token)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ---------------------------------------------------------------------
-- Subscriptions
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS subscriptions (
    id                     INT AUTO_INCREMENT PRIMARY KEY,
    user_id                INT NOT NULL,
    tier                   ENUM('free','starter','pro') DEFAULT 'free',
    status                 ENUM('active','cancelled','expired','past_due') DEFAULT 'active',
    paypal_subscription_id VARCHAR(100),
    current_period_end     DATETIME,
    created_at             DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    KEY idx_subs_user (user_id),
    KEY idx_subs_paypal (paypal_subscription_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ---------------------------------------------------------------------
-- Matches being watched
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS matches (
    id             INT AUTO_INCREMENT PRIMARY KEY,
    sport          VARCHAR(20) DEFAULT 'football',
    external_id    VARCHAR(64),          -- Sofascore/Odds-API event id
    league         VARCHAR(120),
    home_team      VARCHAR(120),
    away_team      VARCHAR(120),
    kickoff_utc    DATETIME,
    status         VARCHAR(20),          -- live, ht, ft, upcoming
    home_score     INT DEFAULT 0,
    away_score     INT DEFAULT 0,
    minute         INT DEFAULT 0,
    home_red_cards INT DEFAULT 0,
    away_red_cards INT DEFAULT 0,
    updated_at     DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    UNIQUE KEY uniq_event (sport, external_id),
    KEY idx_matches_status (sport, status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ---------------------------------------------------------------------
-- Alerts fired
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS alerts (
    id              INT AUTO_INCREMENT PRIMARY KEY,
    sport           VARCHAR(20) DEFAULT 'football',
    match_id        INT,
    alert_type      VARCHAR(40),         -- 'red_card_drop'
    home_team       VARCHAR(120),
    away_team       VARCHAR(120),
    league          VARCHAR(120),
    minute          INT,
    score           VARCHAR(12),
    trigger_detail  TEXT,                -- "Away team red card, odds drifted 1.85 -> 2.60"
    odds_before     DECIMAL(6,2),
    odds_after      DECIMAL(6,2),
    tier_required   ENUM('free','starter','pro') DEFAULT 'starter',
    fired_at        DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (match_id) REFERENCES matches(id) ON DELETE SET NULL,
    KEY idx_alerts_fired_at (fired_at),
    KEY idx_alerts_sport_fired (sport, fired_at),
    KEY idx_alerts_match (match_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ---------------------------------------------------------------------
-- User alert views (for dashboard read/unread)
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS user_alert_views (
    user_id   INT NOT NULL,
    alert_id  INT NOT NULL,
    seen_at   DATETIME DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id, alert_id),
    FOREIGN KEY (user_id)  REFERENCES users(id)  ON DELETE CASCADE,
    FOREIGN KEY (alert_id) REFERENCES alerts(id) ON DELETE CASCADE,
    KEY idx_uav_alert (alert_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ---------------------------------------------------------------------
-- Login attempts (rate limiting — spec section 7)
--
-- Not in section 4's table list, but section 7 requires "lock after 5
-- failures for 15 min" and there is nowhere else to record failures.
-- Only FAILED attempts are recorded; a successful login clears the
-- user's row set so a legitimate user is never locked out by history.
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS login_attempts (
    id           INT AUTO_INCREMENT PRIMARY KEY,
    email        VARCHAR(255) NOT NULL,
    ip_address   VARCHAR(45) NOT NULL,   -- 45 chars fits IPv6
    attempted_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    KEY idx_attempts_email_time (email, attempted_at),
    KEY idx_attempts_ip_time (ip_address, attempted_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ---------------------------------------------------------------------
-- PayPal webhook events (idempotency — spec section 8)
--
-- Not in section 4's table list. PayPal redelivers a webhook until it
-- gets a 2xx, and will replay events after an outage, so the same event
-- arrives more than once as a matter of course. Recording each event id
-- makes replays harmless: a PAYMENT.SALE.COMPLETED delivered three times
-- must extend the billing period once, not three times.
--
-- `payload` is kept so a mis-handled event can be examined or replayed
-- by hand rather than being lost.
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS paypal_webhook_events (
    event_id     VARCHAR(64) PRIMARY KEY,   -- PayPal's event id
    event_type   VARCHAR(80) NOT NULL,
    resource_id  VARCHAR(100),              -- subscription or sale id
    payload      MEDIUMTEXT,
    received_at  DATETIME DEFAULT CURRENT_TIMESTAMP,
    processed_at DATETIME NULL,
    status       VARCHAR(20) DEFAULT 'received',  -- received|processed|ignored|error
    error_detail TEXT,
    KEY idx_webhook_type_time (event_type, received_at),
    KEY idx_webhook_resource (resource_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
