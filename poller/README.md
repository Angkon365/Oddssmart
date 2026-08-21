# OddsSmart poller

Watches live football odds, spots prices that lengthen sharply, checks
whether a red card explains the move, and writes an alert to the shared
MySQL database plus the Telegram group.

The poller never talks to the website. They meet only in the database
(BUILD_SPEC.md section 2), so this can run on your Kubuntu machine now
and a VPS later without the site knowing or caring.

---

## Install

```bash
cd poller
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

Configuration comes from the `.env` at the **project root** — the same
file the website reads, so database credentials are defined once. Copy
`.env.example` and fill it in:

```
ODDS_API_KEY=...
TELEGRAM_TOKEN=...
TELEGRAM_GROUP_ID=...
DB_HOST=...        # Hostinger's Remote MySQL host, not localhost
DB_USER=...
DB_PASS=...
DB_NAME=...
```

## Run

```bash
.venv/bin/python run_poller.py --check      # verify config and connections
.venv/bin/python run_poller.py --dry-run    # detect and log, write nothing
.venv/bin/python run_poller.py --once       # a single pass
.venv/bin/python run_poller.py              # the loop
```

Start with `--check`. It confirms the API key is present, the database is
reachable and Telegram is configured, and names anything missing.

Then run `--dry-run` through a few live fixtures. It does the full
detection and logs every alert it *would* have sent without writing a row
or posting anything — the safest way to sanity-check the thresholds
against real matches before customers see the output.

---

## Connecting to Hostinger's MySQL

The database lives on Hostinger; the poller does not. That means
**Remote MySQL must be enabled** (BUILD_SPEC.md section 5):

1. Hostinger control panel → **Databases → Remote MySQL**.
2. Add the poller machine's **public** IP (`curl -s ifconfig.me`).
3. Set `DB_HOST` to the remote host Hostinger gives you — *not*
   `localhost`, which would look for a database on the poller's own box.
4. Confirm with `run_poller.py --check`.

On a home connection the public IP usually changes. When alerts stop
arriving, an expired IP whitelist entry is the first thing to check.
A VPS with a static IP avoids this, which is the main argument for moving
the poller off the Kubuntu machine.

---

## How the signal works

One pass, per fixture (BUILD_SPEC.md section 5):

1. **Poll** Odds-API for live football and its 1X2 prices.
2. **Record** the prices in memory, keyed by fixture.
3. **Compare** against the newest reading that is 60–180 seconds old. A
   baseline older than that is refused rather than used — stale
   comparisons turn ordinary market drift into false alerts.
4. **Detect** a side whose price lengthened by ≥30%, or whose opponent
   shortened by ≥20%. Either way the output is *which side got worse*.
5. **Explain** it: only now is Sofascore asked for that fixture's
   incidents. No drift means no call, so quiet passes cost nothing.
6. **Correlate**: the red card must be against the side that worsened,
   and within 5 minutes of the current match minute.
7. **Fire** once: write the alert and the match row, post to Telegram.

Every threshold above is tunable in `.env` — `LENGTHEN_THRESHOLD`,
`SHORTEN_THRESHOLD`, `RED_CARD_WINDOW_MINUTES`, `COOLDOWN_MINUTES`,
`LOOKBACK_MIN_SECONDS`, `LOOKBACK_MAX_SECONDS`, `POLL_INTERVAL_SECONDS`.

### Not alerting twice

Two independent guards, because either alone has a hole:

- an in-memory cooldown keyed on fixture **and** the specific card, so a
  second sending-off in the same match still alerts while the same card
  seen on five consecutive passes alerts once;
- a database check, which covers restarts — without it, every restart
  would re-alert every match it could still see.

---

## ⚠️ Confirm the Odds-API response shape before going live

`oddssmart/odds_api.py` was written **without an API key to test
against**. The endpoint path and field names are best-effort and must be
checked against Odds-API.io's own documentation.

The parser is deliberately forgiving — it accepts several plausible
shapes and several spellings of each field, and `tests/test_parsers.py`
covers them — but forgiving is not the same as correct.

This is contained by design. Everything downstream consumes `LiveMatch`
objects and never sees the raw JSON, so correcting the shape is a change
to that one file. To check it quickly:

```bash
.venv/bin/python -c "
import sys; sys.path.insert(0,'.')
from oddssmart.config import load_settings
from oddssmart.odds_api import OddsApiClient
s = load_settings()
for m in OddsApiClient(s.odds_api_key, s.odds_api_base).live_football()[:5]:
    print(m.home_team, 'v', m.away_team, m.odds, m.minute)
"
```

If that prints fixtures with prices, the shape is right. If it prints
nothing while matches are being played, the field names need adjusting in
`parse_match()` and `parse_odds()`.

Sofascore's incident format (`/event/{id}/incidents`) is stable and
well-documented, and is parsed strictly: an incident without a clear side
is discarded rather than guessed at, because attributing a sending-off to
the wrong team is worse than missing it.

---

## Tests

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest tests/ -v
```

79 tests, none of which touch the network. The detection logic is pure —
time is passed in rather than read — so thresholds, baselines, red-card
correlation and the cooldown are all exercised against fixed inputs
instead of only against a live Saturday afternoon.

The end-to-end test lives with the website's suites, because it proves
the two halves meet correctly in the database:

```bash
../tests/test_poller_integration.sh
```

That runs the real pipeline against real MySQL with only the upstream
feeds faked, then reads the alert back through the website's own API and
checks tier gating applies to it.

---

## Running it as a service

On a VPS, `systemd` will restart it if it dies and start it at boot:

```ini
# /etc/systemd/system/oddssmart-poller.service
[Unit]
Description=OddsSmart red-card odds-drop poller
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=oddssmart
WorkingDirectory=/opt/oddssmart/poller
ExecStart=/opt/oddssmart/poller/.venv/bin/python run_poller.py
Restart=always
RestartSec=15
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl enable --now oddssmart-poller
journalctl -u oddssmart-poller -f
```

The poller finishes the pass it is in before shutting down on SIGTERM, so
a restart never lands mid-write.

It also stops itself after ten consecutive failed cycles rather than
looping forever on a broken upstream — with `Restart=always` that becomes
a visible restart loop in the journal instead of silent failure.
