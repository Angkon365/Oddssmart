# Deploying OddsSmart to Hostinger

Start to finish. Roughly an hour, most of it waiting for DNS and PayPal.

Work through it in order — each step assumes the ones before it.

---

## 1. Database

**Hostinger control panel → Databases → MySQL Databases**

1. Create a database and a user. Hostinger prefixes both with your
   account number, so you end up with something like `u123456_oddssmart`
   and `u123456_ohuser`. Use those full names everywhere.
2. Give the user **all privileges** on the database.
3. Write down the database name, username and password — they go into
   `.env` in step 3.

**Import the schema** via phpMyAdmin → your database → **Import** →
upload `sql/schema.sql` → **Go**.

You should end up with seven tables:

```
alerts   login_attempts   matches   paypal_webhook_events
subscriptions   user_alert_views   users
```

> Do **not** import `sql/seed.sql` into production. It contains a test
> account with a known password and wipes the tables it touches.

---

## 2. Files

Two ways to get the site onto the server. **Git deployment** is below;
manual upload follows it.

### Option A — Git deployment (recommended for repeat updates)

Hostinger clones a repository ROOT into the target directory. This repo
keeps the website under `public/`, next to the poller, tests and SQL —
so pointing Hostinger at the main branch would produce
`public_html/public/index.php` and a site that 404s everywhere.

The `deploy` branch exists for this. Its root **is** `public/`: index.php
sits at the top and nothing server-side ships at all.

Build and publish it:

```bash
tests/build_deploy_branch.sh --push
```

The script refuses to publish a branch without `index.php` at the root,
or one containing `poller/`, `tests/`, `sql/` or a `.env`.

Then in hPanel → **Advanced → Git**:

| Field | Value |
|---|---|
| Repository | `https://github.com/Angkon365/Oddssmart` |
| Branch | `deploy` |
| Directory | `public_html` |

Click **Create**, then **Deploy**. To ship changes later, re-run the
script with `--push` and press **Deploy** again.

Note the repository is public, so its source is readable by anyone.
Nothing secret lives in it — `.env` is gitignored and never committed —
but make the repo private if you would rather the code were not public.
Hostinger can deploy from a private repo using a deploy key.

### Option B — manual upload

Upload the **contents of `public/`** into `public_html/` — not the
`public` folder itself. `public_html/index.php` must exist; if you end
up with `public_html/public/index.php`, everything 404s.

```
public_html/
├── index.php  login.php  register.php  verify.php  logout.php
├── dashboard.php  account.php  upgrade.php  error.php
├── .htaccess
├── api/       alerts.php  paypal_webhook.php  paypal_subscribe.php  .htaccess
├── assets/    style.css  dashboard.js
└── includes/  config.php  db.php  session.php  tiers.php  alerts.php
                subscriptions.php  paypal.php  mailer.php
                header.php  footer.php  .htaccess
```

Either way, upload the `poller/` directory separately — to the machine
that will run it, **not** to Hostinger. With Git deployment it is
excluded automatically.

Check that `.htaccess` arrived. FTP clients hide dotfiles by default, and
without it you lose the HTTPS redirect, the security headers and the
error pages.

---

## 3. Configuration

Create `.env` **one level above `public_html`**, alongside it rather than
inside it:

```
/home/u123456/
├── .env              ←  here
└── public_html/      ←  not here
```

That directory is not served over HTTP, so the file cannot be fetched
even if the `.htaccess` rules fail. Putting it inside `public_html`
publishes your database password.

Copy `.env.example` and fill in:

```
APP_ENV=production
APP_URL=https://yourdomain.com
FORCE_HTTPS=true

DB_HOST=localhost              # the WEBSITE connects locally
DB_NAME=u123456_oddssmart
DB_USER=u123456_ohuser
DB_PASS=...

MAIL_FROM=no-reply@yourdomain.com
TELEGRAM_GROUP_URL=https://t.me/yourgroup
```

Leave `APP_ENV=production`. In development the site shows database errors
in the browser and prints verification links on screen.

---

## 4. HTTPS

**Hostinger control panel → Security → SSL** — install the free
certificate and wait for it to go active.

Only then set `FORCE_HTTPS=true`. Turning it on before the certificate is
live produces a redirect loop.

Check: `http://yourdomain.com` should land on `https://`.

---

## 5. Check it before trusting it

Upload includes `setup-check.php`, which verifies the things that
actually go wrong on shared hosting rather than making you guess.

Set a token in `.env` first:

```
SETUP_TOKEN=some-long-random-string
```

Then visit:

```
https://yourdomain.com/setup-check.php?token=some-long-random-string
```

Without the right token the page returns 404 and reveals nothing, so an
accidental upload is not a disclosure.

It checks the PHP version and extensions, that `.env` is readable *and*
outside the web root, that `APP_ENV` is production, that the database
connects and all seven tables exist, that sessions can be written, that
`mail()` works, and that `.htaccess` actually arrived — the last being
easy to miss, because FTP clients hide dotfiles by default.

It also fails if the development test account is present, which means
`seed.sql` reached production. That account's password is published in
this repository, so it has to be deleted.

**Delete `setup-check.php` once the deployment is working.**

---

## 6. First run

Visit the site and work through it in order:

1. `/` — the landing page renders, pricing shows.
2. `/register.php` — create an account.
3. Check the inbox. The verification email should arrive within a minute.
   If it does not, see **Email** below.
4. Click the link → `/verify.php` confirms.
5. `/login.php` → lands on `/dashboard.php`.
6. The dashboard shows the free-tier view: an upgrade banner and an
   empty feed, because the poller has not run yet.

If the dashboard is blank white, `.env` is in the wrong place or the
database credentials are wrong. Check `error_log` in `public_html`.

---

## 7. Remote MySQL, for the poller

The website connects to MySQL locally. The poller does not — it runs on
your machine, so it needs to come in from outside.

**Hostinger control panel → Databases → Remote MySQL**

1. Find the poller machine's public IP: `curl -s ifconfig.me`
2. Add it, granting access to the OddsSmart database.
3. Note the **remote host** Hostinger gives you.

In the poller's `.env`, `DB_HOST` is that remote host — **not**
`localhost`, which would look for a database on the poller's own box.

```bash
cd poller
.venv/bin/python run_poller.py --check
```

That must report the database as reachable before going further.

> On a home broadband connection your public IP changes periodically.
> When alerts stop arriving, an expired whitelist entry is the first
> thing to check. A VPS with a static IP avoids this, which is the main
> argument for moving the poller off a home machine.

---

## 8. PayPal

**Sandbox first.** Do not put live credentials in until a full
subscription has run through end to end.

### Credentials
developer.paypal.com → **Apps & Credentials** → Sandbox → create an app.
Copy the client id and secret.

### Plans
Create two subscription plans — Starter at $25/month and Pro at
$59/month — and copy their plan ids (`P-...`).

### Webhook
Add a webhook pointing at:

```
https://yourdomain.com/api/paypal_webhook.php
```

Subscribe it to:

- `BILLING.SUBSCRIPTION.ACTIVATED`
- `BILLING.SUBSCRIPTION.CANCELLED`
- `BILLING.SUBSCRIPTION.EXPIRED`
- `BILLING.SUBSCRIPTION.SUSPENDED`
- `BILLING.SUBSCRIPTION.PAYMENT.FAILED`
- `PAYMENT.SALE.COMPLETED`

Copy the webhook id.

### Into `.env`

```
PAYPAL_ENV=sandbox
PAYPAL_CLIENT_ID=...
PAYPAL_SECRET=...
PAYPAL_WEBHOOK_ID=...
PAYPAL_PLAN_STARTER=P-...
PAYPAL_PLAN_PRO=P-...
```

`PAYPAL_WEBHOOK_ID` is required. Without it every webhook is rejected —
deliberately, because an unverified webhook must never be able to grant
somebody a paid tier.

### Test it
Subscribe on `/upgrade.php` with a sandbox buyer account. Then check:

```sql
SELECT tier, status, current_period_end FROM subscriptions
 WHERE user_id = (SELECT id FROM users WHERE email = 'you@example.com');

SELECT event_type, status FROM paypal_webhook_events ORDER BY received_at DESC;
```

The subscription should read `active` on the tier you bought, and the
webhook should read `processed`. If the row is still `free`, the webhook
did not arrive — check PayPal's dashboard, which shows every delivery and
its response.

### Going live
Repeat all of the above in PayPal's live environment: new credentials,
new plans, a new webhook. Sandbox ids do not work in production. Then set
`PAYPAL_ENV=live`.

---

## 9. The poller

On the machine that will run it:

```bash
cd poller
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python run_poller.py --check     # configuration and connections
.venv/bin/python run_poller.py --dry-run   # detect and log, write nothing
```

Leave the dry run going through a few live fixtures. It performs the full
detection and logs every alert it *would* have sent, without writing a
row or posting to Telegram — the safe way to check the thresholds against
real matches before customers see the output.

When it looks right:

```bash
.venv/bin/python run_poller.py
```

`poller/README.md` has a systemd unit for running it as a service, and
covers confirming the Odds-API response shape — the one part that could
not be verified without a key.

---

## 10. Telegram

1. Message **@BotFather** → `/newbot` → copy the token.
2. Create the group, add the bot, make it an administrator so it can post.
3. Get the group id: add **@RawDataBot** briefly, or call
   `https://api.telegram.org/bot<TOKEN>/getUpdates` after posting in the
   group. Group ids are negative, e.g. `-1001234567890`.
4. Put `TELEGRAM_TOKEN` and `TELEGRAM_GROUP_ID` in `.env`, and
   `TELEGRAM_GROUP_URL` too so the landing page links to it.

---

## Email

Hostinger's `mail()` works, but messages from a new domain often land in
spam. Verification emails that do not arrive are customers who never
reach the dashboard, so it is worth setting up properly:

1. **Create the mailbox** — Emails → create `no-reply@yourdomain.com`.
   Sending as an address that does not exist is a strong spam signal.
2. **SPF** — add a TXT record on the root domain:
   `v=spf1 include:_spf.mail.hostinger.com ~all`
3. **DKIM** — Hostinger's email section provides the record; add it.
4. **DMARC** — a TXT record on `_dmarc`:
   `v=DMARC1; p=none; rua=mailto:you@yourdomain.com`

Test with [mail-tester.com](https://www.mail-tester.com): register an
account using the address it gives you and check the score.

---

## Checklist

Before you take payments:

- [ ] `setup-check.php` reports no failures, then deleted
- [ ] Schema imported; `sql/seed.sql` **not** imported
- [ ] `.env` above `public_html`, not inside it
- [ ] `APP_ENV=production`
- [ ] SSL active and `FORCE_HTTPS=true`
- [ ] `.htaccess` uploaded (check hidden files)
- [ ] Register → verify → login → dashboard all work
- [ ] Verification email arrives and is not in spam
- [ ] Remote MySQL whitelisted; poller `--check` passes
- [ ] PayPal sandbox subscription grants the tier
- [ ] Webhook rows reach `processed`
- [ ] Poller dry-run looks sane against live matches
- [ ] Telegram bot posts to the group

---

## When something is wrong

| Symptom | Usual cause |
|---|---|
| Blank white page | `.env` misplaced or wrong DB credentials. Check `error_log`. |
| Everything 404s | You uploaded the `public` folder instead of its contents. |
| Redirect loop | `FORCE_HTTPS=true` before the certificate went active. |
| Login says "session expired" | Sessions not persisting — check PHP's session path is writable. |
| Poller cannot connect | Remote MySQL not enabled, IP changed, or `DB_HOST` set to `localhost`. |
| Webhook rejected | `PAYPAL_WEBHOOK_ID` missing or from the other environment. |
| Tier never upgrades | Webhook not delivered. PayPal's dashboard shows every attempt. |
| Alerts on Telegram but not the dashboard | Tier gating — a free account is 10 minutes behind. |
| No alerts at all | Confirm the Odds-API shape (`poller/README.md`). |
