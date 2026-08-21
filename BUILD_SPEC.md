# OddsSmart — Build Specification

> **Purpose of this document:** This is the master build spec for Claude Code. Build the project exactly to this spec, section by section, testing each part before moving on. Ask before deviating.

---

## 1. What we are building

A subscription web platform that alerts football bettors to **live odds drops caused by red cards** — a specific, high-value in-play signal. When a team goes down to 10 men, bookmaker odds swing sharply; users who get alerted first can act on the value.

Two delivery channels:
1. **Telegram group** — shared alerts (free tier / marketing funnel)
2. **On-site dashboard** — real-time filtered alerts (paid tiers)

**Sports:** Football only at launch. Cricket is a later phase — design the database and code so a second sport can be added without rework (a `sport` column, not football-hardcoded logic).

---

## 2. Architecture

```
┌─────────────────────────────────────────────────────────────┐
│  POLLER  (Python — runs on Kubuntu machine now, VPS later)   │
│  - polls Odds-API.io for live football odds every ~30-60s    │
│  - detects significant odds drops                            │
│  - cross-references Sofascore for red-card events            │
│  - flags drops CAUSED by a red card                          │
│  - writes alerts to the MySQL database                       │
│  - posts to the Telegram group                               │
└───────────────────────────┬─────────────────────────────────┘
                            │ writes
                            ▼
┌─────────────────────────────────────────────────────────────┐
│  MySQL DATABASE  (hosted on Hostinger)                       │
│  - users, subscriptions, alerts, matches                     │
└───────────────────────────┬─────────────────────────────────┘
                            │ reads/writes
                            ▼
┌─────────────────────────────────────────────────────────────┐
│  WEBSITE  (PHP + MySQL — Hostinger shared hosting)           │
│  - user authentication (register / login / logout)          │
│  - dashboard showing live alerts (paid tiers)               │
│  - PayPal subscription management (Free / Starter / Pro)    │
│  - account settings                                          │
└─────────────────────────────────────────────────────────────┘
```

**Key principle:** The website (PHP) and poller (Python) NEVER call each other directly. They communicate only through the shared MySQL database. This keeps them decoupled and lets the poller run anywhere.

---

## 3. Tech stack (do not substitute without asking)

| Layer | Technology | Why |
|---|---|---|
| Website backend | **PHP 8.x** | Runs natively on Hostinger shared hosting |
| Database | **MySQL 8.x** | Included with Hostinger |
| Website frontend | **HTML + CSS + vanilla JS** (or lightweight Alpine.js) | No build step, works on shared hosting |
| Poller | **Python 3.11+** | Reuses existing odds engine; runs on Kubuntu/VPS |
| Payments | **PayPal Subscriptions API** | User's choice |
| Alerts | **Telegram Bot API** + on-site dashboard | Both channels |

Do NOT introduce Node.js, React build pipelines, Docker, or frameworks that need a VPS for the website. Keep the website deployable by uploading files to Hostinger via FTP/Git.

---

## 4. Database schema

Build these MySQL tables. Use `sport VARCHAR` everywhere relevant so cricket can be added later.

```sql
-- Users
CREATE TABLE users (
    id              INT AUTO_INCREMENT PRIMARY KEY,
    email           VARCHAR(255) UNIQUE NOT NULL,
    password_hash   VARCHAR(255) NOT NULL,
    display_name    VARCHAR(100),
    telegram_handle VARCHAR(100),
    created_at      DATETIME DEFAULT CURRENT_TIMESTAMP,
    email_verified  TINYINT DEFAULT 0,
    verify_token    VARCHAR(64)
);

-- Subscriptions
CREATE TABLE subscriptions (
    id                   INT AUTO_INCREMENT PRIMARY KEY,
    user_id              INT NOT NULL,
    tier                 ENUM('free','starter','pro') DEFAULT 'free',
    status               ENUM('active','cancelled','expired','past_due') DEFAULT 'active',
    paypal_subscription_id VARCHAR(100),
    current_period_end   DATETIME,
    created_at           DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

-- Matches being watched
CREATE TABLE matches (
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
    updated_at     DATETIME DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uniq_event (sport, external_id)
);

-- Alerts fired
CREATE TABLE alerts (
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
    FOREIGN KEY (match_id) REFERENCES matches(id) ON DELETE SET NULL
);

-- User alert views (for dashboard read/unread)
CREATE TABLE user_alert_views (
    user_id   INT,
    alert_id  INT,
    seen_at   DATETIME DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id, alert_id)
);
```

---

## 5. The poller (Python)

Adapt the existing `bot.py` odds engine. Core loop:

1. **Poll Odds-API.io** every 30–60 seconds for live football matches and their current 1X2 odds.
2. **Track odds history** per match in memory — compare current odds to the reading 1–2 minutes ago.
3. **Detect a significant drop** — e.g. a team's win odds drift upward by ≥ 30% (their price lengthens, meaning something bad happened to them), OR the opponent's odds shorten sharply.
4. **Cross-reference Sofascore** `/event/{id}/incidents` to check if a **red card** occurred in the last few minutes for the team whose odds worsened.
5. **If drop + red card correlate** → this is the signal:
   - Insert a row into `alerts`
   - Update the `matches` row
   - Post to the Telegram group
6. **Deduplicate** — don't re-alert the same match+red-card within a cooldown window (store fired alerts, 20-min cooldown).

**Config via `.env`:**
```
ODDS_API_KEY=...
TELEGRAM_TOKEN=...
TELEGRAM_GROUP_ID=...
DB_HOST=... (Hostinger MySQL remote host)
DB_USER=...
DB_PASS=...
DB_NAME=...
```

**Important:** The poller connects to the **Hostinger MySQL database remotely**. In Hostinger's control panel, "Remote MySQL" must be enabled and the poller's IP whitelisted. Note this in the README for the user to configure.

---

## 6. Website pages (PHP)

Build these pages. Use a shared header/footer include, a single `db.php` connection file, and a `session.php` auth guard.

### Public pages
- **`index.php`** — Landing page. Hero explaining the red-card odds-drop edge, how it works (3 steps), pricing table (Free/Starter/Pro), CTA to register. Link to the free Telegram group.
- **`register.php`** — Email + password signup. Hash passwords with `password_hash()`. Send verification email with token.
- **`login.php`** — Email + password login. Use `password_verify()`. Start session.
- **`verify.php`** — Email verification via token link.
- **`logout.php`** — Destroy session.

### Authenticated pages (require login)
- **`dashboard.php`** — The core paid feature. Shows live alerts from the `alerts` table in reverse-chronological order, auto-refreshing every 30s (AJAX polling a `api/alerts.php` endpoint). Free-tier users see a delayed/limited view with an upgrade prompt; Starter/Pro see full real-time alerts.
- **`account.php`** — Manage subscription, see current tier, Telegram handle, change password, cancel subscription.
- **`upgrade.php`** — Pricing + PayPal subscribe buttons.

### API endpoints (PHP, return JSON)
- **`api/alerts.php`** — Returns recent alerts as JSON for the dashboard, filtered by the user's tier. Free = last 3, delayed 10 min. Starter/Pro = all, real-time.
- **`api/paypal_webhook.php`** — Receives PayPal subscription events (activated, cancelled, payment failed) and updates the `subscriptions` table.

---

## 7. Authentication rules

- Passwords hashed with PHP `password_hash()` (bcrypt). Never store plaintext.
- Sessions via PHP `$_SESSION`, `session_regenerate_id()` on login.
- CSRF token on all forms (register, login, account changes).
- Prepared statements everywhere (PDO or mysqli) — no string-concatenated SQL. This is non-negotiable for a site handling payments.
- Rate-limit login attempts (e.g. lock after 5 failures for 15 min).
- Email verification required before dashboard access.

---

## 8. Subscription tiers

| Tier | Price/mo | Access |
|---|---|---|
| **Free** | $0 | Telegram group only + delayed dashboard (last 3 alerts, 10-min delay), upgrade prompts |
| **Starter** | $25 | Real-time dashboard alerts, football, email alerts |
| **Pro** | $59 | Everything in Starter + priority delivery + (future) cricket + advanced filters |

PayPal Subscriptions API:
- Create two subscription plans in PayPal (Starter, Pro).
- Subscribe buttons on `upgrade.php` using PayPal's JS SDK.
- `api/paypal_webhook.php` handles `BILLING.SUBSCRIPTION.ACTIVATED`, `BILLING.SUBSCRIPTION.CANCELLED`, `PAYMENT.SALE.COMPLETED`, `BILLING.SUBSCRIPTION.PAYMENT.FAILED`.
- On activation, set `subscriptions.tier` and `status='active'` and `current_period_end`.

---

## 9. Build order (do these in sequence, test each)

1. **Database** — create all tables, seed one test user + a few sample alerts.
2. **Auth** — register, verify, login, logout, session guard. Test full flow.
3. **Landing page** — static, with pricing and Telegram link.
4. **Dashboard** — read alerts from DB, display, auto-refresh via `api/alerts.php`. Test with seeded sample alerts first (before poller is connected).
5. **Tier gating** — free vs paid dashboard views.
6. **PayPal** — sandbox first. Subscribe flow + webhook updating the DB. Test upgrade → tier changes.
7. **Poller** — adapt existing Python engine to write to the Hostinger DB + post to Telegram. Test end-to-end: real red card → alert row → appears on dashboard + Telegram.
8. **Polish** — mobile responsive, error states, email verification emails.

---

## 10. Security & deployment checklist

- [ ] All SQL uses prepared statements
- [ ] Passwords bcrypt-hashed
- [ ] CSRF tokens on forms
- [ ] `.env` / DB credentials NOT in web root, NOT in git
- [ ] PayPal webhook signature verified
- [ ] HTTPS enforced (Hostinger provides free SSL)
- [ ] Remote MySQL restricted to poller's IP
- [ ] Login rate limiting
- [ ] Input validation on all user fields

---

## 11. What NOT to build yet (explicitly out of scope)

- Cricket (schema-ready, but no cricket logic yet)
- Mobile apps
- LLM / AI chat features
- In-app arbitrage calculators
- Multiple bookmaker arbitrage (this product is red-card odds-drop alerts only)
- Affiliate tracking (add after launch)

Keep the first build tight: **auth + dashboard + PayPal + the red-card alert poller.** Ship that, get users, then expand.

---

## 12. Deliverables

At the end, the project folder should contain:
- `/public/` — all PHP website files (upload to Hostinger `public_html`)
- `/poller/` — Python poller + `.env.example` + README
- `/sql/schema.sql` — the full database schema
- `/README.md` — setup steps: DB import, Hostinger config, Remote MySQL, PayPal plan setup, poller deployment
- `/DEPLOYMENT.md` — step-by-step Hostinger deployment guide
