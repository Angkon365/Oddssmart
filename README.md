# OddsSmart

Alerts football bettors to live odds drops caused by red cards.

When a team goes down to ten men, bookmaker prices swing within seconds.
For a short window, before the market settles, that gap is value.
OddsSmart watches every live match and reports the moment it happens —
to a free Telegram group, and to a paid real-time dashboard.

---

## How it fits together

```
POLLER (Python)  ──writes──►  MySQL  ◄──reads──  WEBSITE (PHP)
  Odds-API                                          auth
  Sofascore                                         dashboard
  Telegram                                          PayPal
```

The two halves never call each other. They meet only in the database, so
the poller can run on a laptop, a VPS or anywhere else without the
website knowing or caring.

| Directory | What it is | Where it runs |
|---|---|---|
| `public/` | The PHP site. Upload its **contents** to `public_html/` | Hostinger shared hosting |
| `poller/` | The Python detector | Your Kubuntu box, or a VPS |
| `sql/` | Schema and development seed data | Imported into MySQL once |
| `tests/` | Website and end-to-end suites | Locally |

`.env` sits at the **project root — one level above `public_html`** so it
is never served over HTTP. Both halves read it, so credentials are
written once.

---

## Getting it running locally

```bash
# 1. Configuration
cp .env.example .env          # then fill in the database section

# 2. Database
tests/setup_local_db.sh       # creates the schema and seeds test data

# 3. Website
php -S 127.0.0.1:8000 -t public

# 4. Poller
cd poller
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python run_poller.py --check
```

The seed data includes a verified test account:

```
test@oddssmart.local  /  TestPass123!
```

It arrives on the Pro tier with five sample alerts already fired, so the
dashboard is worth looking at before the poller has ever run.

---

## Deploying

`DEPLOYMENT.md` is the step-by-step guide: uploading to Hostinger,
importing the schema, enabling Remote MySQL, creating the PayPal plans
and registering the webhook.

---

## Tests

```bash
tests/run_all.sh                              # every website suite
.venv/bin/python -m pytest poller/tests/ -q   # the poller's own tests
node tests/browser_dashboard.js               # real-browser polling check
node tests/responsive_audit.js                # layout and accessibility
```

418 checks in total. What they cover, and why each exists:

| Suite | Checks | What it proves |
|---|---|---|
| `test_db.sh` | 38 | Constraints, cascades and the queries the dashboard runs |
| `test_auth.sh` | 83 | CSRF, lockout, enumeration, session fixation, injection, XSS |
| `test_dashboard.sh` | 66 | Tier feeds, the delay window, new-vs-seen, escaping |
| `test_tiers.sh` | 64 | Entitlement cannot be talked up from the client |
| `test_paypal.sh` | 58 | Signature verification, idempotency, the full billing lifecycle |
| `test_poller_integration.sh` | 30 | Red card → alert row → dashboard, against real MySQL |
| `poller/tests/` | 79 | Detection logic, against fixed inputs, with no network |

The suites use a real MySQL database and a real PHP server over HTTP —
not mocks — because the failures worth catching live in the seams
between them.

---

## Things worth knowing before launch

**Confirm the Odds-API response shape.** `poller/oddssmart/odds_api.py`
was written without an API key to test against. The parser accepts
several plausible shapes, but "forgiving" is not "correct". It is
isolated behind one class, so fixing it is a change to one file.
`poller/README.md` gives a one-liner to check it.

**Remote MySQL must be enabled** with the poller's public IP whitelisted,
or the poller cannot write anything. On a home connection that IP
changes; an expired whitelist entry is the first thing to check when
alerts stop.

**PayPal starts in sandbox.** `PAYPAL_ENV=sandbox` until you have run a
real subscription through end to end. Switching to `live` needs new
credentials, new plan ids and a new webhook — sandbox ids do not carry
over.

**Cancelling keeps access until the period ends.** Someone who cancels
has already paid for the rest of the month, so they keep the tier until
`current_period_end` passes. If you would rather cut access off at the
moment of cancellation, that is the `'cancelled'` branch of the
entitlement query in `public/includes/session.php`.

---

## What is deliberately not built

Cricket (the schema is ready — `sport` columns throughout — but there is
no cricket logic), mobile apps, AI features, arbitrage tools and
affiliate tracking. The first build is auth, dashboard, PayPal and the
poller. See BUILD_SPEC.md section 11.
