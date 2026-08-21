#!/usr/bin/env bash
# End-to-end verification for build order step 7.
#
# The spec's acceptance test is "real red card -> alert row -> appears on
# dashboard + Telegram". This drives the real poller pipeline against the
# real MySQL database, with only the two upstream feeds and Telegram
# faked, then checks the alert through the website's own API — proving
# the two halves of the system meet correctly in the database, which is
# the only place they ever meet (spec section 2).
#
#   tests/test_poller_integration.sh
set -u
cd "$(dirname "$0")/.."

PORT=8100
BASE="http://127.0.0.1:$PORT"
JAR=$(mktemp -d)/cookies.txt
DB=oddssmart
PASS=0; FAIL=0

ok(){ echo "  PASS: $1"; PASS=$((PASS+1)); }
no(){ echo "  FAIL: $1"; FAIL=$((FAIL+1)); }
check(){ [ "$2" = "$3" ] && ok "$1" || no "$1 (expected '$3', got '$2')"; }
contains(){ case "$2" in *"$3"*) ok "$1";; *) no "$1 (missing '$3')";; esac; }
q(){ mysql -N -B "$DB" -e "$1" 2>/dev/null; }
jget(){ php -r '$d=json_decode(file_get_contents("php://stdin"),true); $v=$d;
                foreach (explode(".", $argv[1]) as $p) { $v = $v[$p] ?? null; }
                if (is_bool($v)) { echo $v ? "true":"false"; }
                elseif (is_array($v)) { echo count($v); }
                else { echo $v === null ? "null" : $v; }' "$1"; }
csrf_from(){ grep -oE '(name="csrf_token" value="|csrf"?: *")[a-f0-9]{64}' \
             | grep -oE '[a-f0-9]{64}' | head -1; }

echo "=== Resetting database ==="
./tests/setup_local_db.sh "$DB" oddssmart devpass >/dev/null 2>&1 || exit 1
q "DELETE FROM alerts; DELETE FROM matches;"
HASH=$(php -r 'echo password_hash("PollPass123!", PASSWORD_BCRYPT);')
q "INSERT INTO users (id,email,password_hash,display_name,email_verified)
   VALUES (40,'watcher@poll.test','$HASH','Watcher',1);
   INSERT INTO subscriptions (user_id,tier,status) VALUES (40,'pro','active');"

echo "=== Running the poller against the real database ==="
.venv/bin/python - <<'PYEOF'
import sys, json
sys.path.insert(0, "poller")

from oddssmart.config import Settings
from oddssmart.db import Database
from oddssmart.detector import OddsSnapshot, RedCard
from oddssmart.matching import MatchCandidate
from oddssmart.odds_api import LiveMatch
from oddssmart.pipeline import Poller


class Clock:
    def __init__(self): self.now = 1_000_000.0
    def __call__(self): return self.now
    def advance(self, s): self.now += s


class Odds:
    def __init__(self): self.matches = []
    def live_football(self): return list(self.matches)


class Incidents:
    def __init__(self): self.events, self.cards = [], {}
    def live_events(self): return list(self.events)
    def red_cards(self, event_id): return list(self.cards.get(event_id, []))


class Telegram:
    def __init__(self): self.sent = []
    @property
    def configured(self): return True
    def send(self, message):
        self.sent.append(message)
        return True


def fixture(away_odds, minute):
    return LiveMatch(
        event_id="sofa-live-1", home_team="Brighton", away_team="Aston Villa",
        league="Premier League", odds=OddsSnapshot(home=2.00, away=away_odds),
        minute=minute, home_score=1, away_score=1, status="live",
    )


clock, odds, incidents, telegram = Clock(), Odds(), Incidents(), Telegram()
incidents.events = [MatchCandidate("11405123", "Brighton & Hove Albion", "Aston Villa")]

database = Database("127.0.0.1", 3306, "oddssmart", "devpass", "oddssmart")
settings = Settings(db_name="oddssmart", db_user="oddssmart")

poller = Poller(settings=settings, odds_source=odds, incidents=incidents,
                database=database, notifier=telegram, clock=clock)

# Pass 1: quiet. Records the baseline price, sends nothing.
odds.matches = [fixture(3.10, 56)]
first = poller.run_cycle()

# A sending-off happens, and the away price lengthens sharply.
incidents.cards = {"11405123": [RedCard("away", 56, "J. Smith")]}
clock.advance(90)
odds.matches = [fixture(4.75, 58)]
second = poller.run_cycle()

# Pass 3: still drifting, same card. Must not alert again.
clock.advance(45)
odds.matches = [fixture(5.20, 59)]
third = poller.run_cycle()

database.close()

json.dump({
    "first":  {"alerts": first.alerts_fired},
    "second": {"alerts": second.alerts_fired, "telegram": second.telegram_sent},
    "third":  {"alerts": third.alerts_fired, "suppressed": third.suppressed},
    "telegram_messages": telegram.sent,
}, open("/tmp/poller-result.json", "w"))
PYEOF
[ $? -eq 0 ] || { echo "poller run failed"; exit 1; }
R=$(cat /tmp/poller-result.json)

echo; echo "=== 1. The poller behaved correctly across three passes ==="
check "quiet first pass fires nothing"      "$(echo "$R" | jget first.alerts)"     "0"
check "the red-card drop fires one alert"   "$(echo "$R" | jget second.alerts)"    "1"
check "and it reached Telegram"             "$(echo "$R" | jget second.telegram)"  "1"
check "the same card does not alert twice"  "$(echo "$R" | jget third.alerts)"     "0"
check "the repeat was suppressed, not lost" "$(echo "$R" | jget third.suppressed)" "1"

echo; echo "=== 2. The alert reached the database ==="
check "exactly one alert row"  "$(q 'SELECT COUNT(*) FROM alerts;')" "1"
check "typed as a red-card drop" \
  "$(q "SELECT alert_type FROM alerts LIMIT 1;")" "red_card_drop"
check "teams recorded"      "$(q "SELECT CONCAT(home_team,' v ',away_team) FROM alerts LIMIT 1;")" \
  "Brighton v Aston Villa"
check "odds before recorded" "$(q 'SELECT odds_before FROM alerts LIMIT 1;')" "3.10"
check "odds after recorded"  "$(q 'SELECT odds_after FROM alerts LIMIT 1;')"  "4.75"
check "score recorded"       "$(q 'SELECT score FROM alerts LIMIT 1;')"       "1-1"
contains "the trigger explains itself" \
  "$(q 'SELECT trigger_detail FROM alerts LIMIT 1;')" \
  "Aston Villa win odds drifted 3.10 -> 4.75 (+53%)"

echo; echo "=== 3. The match row was written and linked ==="
check "one match row"          "$(q 'SELECT COUNT(*) FROM matches;')" "1"
check "sport is football"      "$(q 'SELECT sport FROM matches LIMIT 1;')" "football"
check "away red card counted"  "$(q 'SELECT away_red_cards FROM matches LIMIT 1;')" "1"
check "home red cards zero"    "$(q 'SELECT home_red_cards FROM matches LIMIT 1;')" "0"
check "alert is linked to the match" \
  "$(q 'SELECT a.match_id = m.id FROM alerts a JOIN matches m ON m.id = a.match_id LIMIT 1;')" "1"
check "match row was refreshed by the later pass" \
  "$(q 'SELECT minute FROM matches LIMIT 1;')" "58"

echo; echo "=== 4. The Telegram message is well formed ==="
MSG=$(php -r '$d=json_decode(file_get_contents("/tmp/poller-result.json"),true);
              echo $d["telegram_messages"][0] ?? "";')
contains "carries the headline"  "$MSG" "RED CARD ODDS DROP"
contains "names both teams"      "$MSG" "Brighton"
contains "shows the drift"       "$MSG" "4.75"
case "$MSG" in *'\\\\'*) no "message contains double-escaped markup";; *) ok "markup escaped exactly once";; esac

echo; echo "=== 5. It appears on the dashboard ==="
php -S "127.0.0.1:$PORT" -t public >/tmp/php-poller.log 2>&1 &
SERVER_PID=$!
trap 'kill $SERVER_PID 2>/dev/null' EXIT
for _ in $(seq 1 40); do curl -s -o /dev/null "$BASE/login.php" && break; sleep 0.25; done

rm -f "$JAR"
T=$(curl -s -c "$JAR" -b "$JAR" "$BASE/login.php" | csrf_from)
curl -s -o /dev/null -c "$JAR" -b "$JAR" -X POST "$BASE/login.php" \
  -d "csrf_token=$T" -d "email=watcher@poll.test" -d "password=PollPass123!"

J=$(curl -s -c "$JAR" -b "$JAR" "$BASE/api/alerts.php")
check "the API returns the poller's alert" "$(echo "$J" | jget count)" "1"
check "with the right teams"     "$(echo "$J" | jget alerts.0.away_team)"  "Aston Villa"
check "and the computed drift"   "$(echo "$J" | jget alerts.0.odds_delta)" "+53%"
check "flagged as new to this user" "$(echo "$J" | jget alerts.0.is_new)"  "true"

PAGE=$(curl -s -c "$JAR" -b "$JAR" "$BASE/dashboard.php")
contains "and renders on the dashboard page" "$PAGE" "Aston Villa"
contains "with the odds drift shown"         "$PAGE" "4.75"

echo; echo "=== 6. A free-tier user sees it only after the delay ==="
q "UPDATE subscriptions SET tier='free' WHERE user_id=40;"
rm -f "$JAR"
T=$(curl -s -c "$JAR" -b "$JAR" "$BASE/login.php" | csrf_from)
curl -s -o /dev/null -c "$JAR" -b "$JAR" -X POST "$BASE/login.php" \
  -d "csrf_token=$T" -d "email=watcher@poll.test" -d "password=PollPass123!"
check "a just-fired alert is withheld from free" \
  "$(curl -s -c "$JAR" -b "$JAR" "$BASE/api/alerts.php" | jget count)" "0"
q "UPDATE alerts SET fired_at = DATE_SUB(UTC_TIMESTAMP(), INTERVAL 11 MINUTE);"
check "and appears once it is 11 minutes old" \
  "$(curl -s -c "$JAR" -b "$JAR" "$BASE/api/alerts.php" | jget count)" "1"

echo; echo "=========================================="
echo "  PASSED: $PASS    FAILED: $FAIL"
echo "=========================================="
[ "$FAIL" -eq 0 ]
