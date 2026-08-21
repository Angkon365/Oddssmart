#!/usr/bin/env bash
# End-to-end verification for build order step 4 (dashboard + alerts API).
# Drives a real PHP server with curl and checks JSON with php.
#
#   tests/test_dashboard.sh
set -u
cd "$(dirname "$0")/.."

PORT=8091
BASE="http://127.0.0.1:$PORT"
JAR=$(mktemp -d)/cookies.txt
DB=oddssmart
PASS=0; FAIL=0

ok(){ echo "  PASS: $1"; PASS=$((PASS+1)); }
no(){ echo "  FAIL: $1"; FAIL=$((FAIL+1)); }
check(){ [ "$2" = "$3" ] && ok "$1" || no "$1 (expected '$3', got '$2')"; }
contains(){ case "$2" in *"$3"*) ok "$1";; *) no "$1 (missing '$3')";; esac; }
absent(){ case "$2" in *"$3"*) no "$1 (unexpectedly found '$3')";; *) ok "$1";; esac; }
q(){ mysql -N -B "$DB" -e "$1" 2>/dev/null; }

csrf_from(){ grep -o 'name="csrf_token" value="[a-f0-9]*"' | head -1 | grep -o '[a-f0-9]\{64\}'; }
get_csrf(){ curl -s -c "$JAR" -b "$JAR" "$BASE/$1" | csrf_from; }

# Read a field out of a JSON document using php, so the test never
# hand-parses JSON with grep.
jget(){ php -r '$d=json_decode(file_get_contents("php://stdin"),true);
                $k=$argv[1]; $v=$d;
                foreach (explode(".", $k) as $p) { $v = $v[$p] ?? null; }
                if (is_bool($v)) { echo $v ? "true" : "false"; }
                elseif (is_array($v)) { echo count($v); }
                else { echo $v === null ? "null" : $v; }' "$1"; }

# Log in as one of the seeded tier users and leave the cookie in $JAR.
login_as(){
  rm -f "$JAR"
  local t; t=$(get_csrf login.php)
  curl -s -o /dev/null -c "$JAR" -b "$JAR" -X POST "$BASE/login.php" \
    -d "csrf_token=$t" -d "email=$1" -d "password=TierPass123!"
}
api(){ curl -s -c "$JAR" -b "$JAR" "$BASE/api/alerts.php${1:-}"; }

echo "=== Resetting database ==="
./tests/setup_local_db.sh "$DB" oddssmart devpass >/dev/null 2>&1 || { echo "db setup failed"; exit 1; }

# One verified user per tier, all sharing a password.
HASH=$(php -r 'echo password_hash("TierPass123!", PASSWORD_BCRYPT);')
for row in "free:10" "starter:11" "pro:12"; do
  t="${row%%:*}"; uid="${row##*:}"
  q "INSERT INTO users (id,email,password_hash,display_name,email_verified)
     VALUES ($uid,'$t@tier.test','$HASH','${t^} User',1);
     INSERT INTO subscriptions (user_id,tier,status) VALUES ($uid,'$t','active');"
done
# An unverified user, to prove the API refuses them too.
q "INSERT INTO users (id,email,password_hash,email_verified)
   VALUES (13,'unverified@tier.test','$HASH',0);
   INSERT INTO subscriptions (user_id,tier,status) VALUES (13,'pro','active');"
echo "  seeded free/starter/pro/unverified users"

echo "=== Starting PHP server on :$PORT ==="
php -S "127.0.0.1:$PORT" -t public >/tmp/php-dash.log 2>&1 &
SERVER_PID=$!
trap 'kill $SERVER_PID 2>/dev/null' EXIT
for _ in $(seq 1 40); do curl -s -o /dev/null "$BASE/login.php" && break; sleep 0.25; done

echo; echo "=== 1. The API is behind the auth guards ==="
rm -f "$JAR"
check "anonymous request is 401" \
  "$(curl -s -o /dev/null -w '%{http_code}' "$BASE/api/alerts.php")" "401"
check "anonymous body is JSON, not a redirect page" \
  "$(curl -s "$BASE/api/alerts.php" | jget error)" "not_authenticated"
rm -f "$JAR"; T=$(get_csrf login.php)
curl -s -o /dev/null -c "$JAR" -b "$JAR" -X POST "$BASE/login.php" \
  -d "csrf_token=$T" -d "email=unverified@tier.test" -d "password=TierPass123!"
check "unverified user is 403" \
  "$(curl -s -o /dev/null -w '%{http_code}' -c "$JAR" -b "$JAR" "$BASE/api/alerts.php")" "403"
check "unverified error names the cause" "$(api | jget error)" "email_not_verified"
check "POST is rejected" \
  "$(curl -s -o /dev/null -w '%{http_code}' -c "$JAR" -b "$JAR" -X POST "$BASE/api/alerts.php")" "405"

echo; echo "=== 2. Content type and caching ==="
login_as pro@tier.test
HDRS=$(curl -s -D - -o /dev/null -c "$JAR" -b "$JAR" "$BASE/api/alerts.php" | tr -d '\r')
contains "serves application/json" "$HDRS" "Content-Type: application/json"
contains "forbids caching" "$HDRS" "no-store"
contains "sets nosniff" "$HDRS" "X-Content-Type-Options: nosniff"

echo; echo "=== 3. Pro tier sees the whole live feed ==="
J=$(api)
check "response ok"        "$(echo "$J" | jget ok)"      "true"
check "tier reported"      "$(echo "$J" | jget tier)"    "pro"
check "not delayed"        "$(echo "$J" | jget delayed)" "false"
check "delay is zero"      "$(echo "$J" | jget delay_minutes)" "0"
check "all 5 seeded alerts returned" "$(echo "$J" | jget count)" "5"
check "nothing hidden from pro" "$(echo "$J" | jget hidden_count)" "0"
check "newest alert first" "$(echo "$J" | jget alerts.0.home_team)" "Brighton"
check "newest alert is the 2-minute-old one" "$(echo "$J" | jget alerts.0.minute)" "57"
check "odds delta computed" "$(echo "$J" | jget alerts.0.odds_delta)" "+53%"
check "age label rendered" "$(echo "$J" | jget alerts.0.age_label)" "2 min ago"
check "odds come back as numbers" "$(echo "$J" | jget alerts.0.odds_after)" "4.75"

echo; echo "=== 4. Starter tier: live, but no pro-only alerts ==="
q "UPDATE alerts SET tier_required='pro' WHERE id=2;" >/dev/null
login_as starter@tier.test
J=$(api)
check "tier reported"   "$(echo "$J" | jget tier)"    "starter"
check "not delayed"     "$(echo "$J" | jget delayed)" "false"
check "pro-only alert withheld" "$(echo "$J" | jget count)" "4"
absent "the pro-only match is absent" "$J" "Osasuna"
login_as pro@tier.test
check "pro still sees it" "$(api | jget count)" "5"
q "UPDATE alerts SET tier_required='starter' WHERE id=2;" >/dev/null

echo; echo "=== 5. Free tier: last 3, delayed 10 minutes ==="
login_as free@tier.test
J=$(api)
check "tier reported"      "$(echo "$J" | jget tier)"          "free"
check "flagged as delayed" "$(echo "$J" | jget delayed)"       "true"
check "delay is 10 minutes" "$(echo "$J" | jget delay_minutes)" "10"
check "capped at 3 alerts"  "$(echo "$J" | jget count)"         "3"
absent "the 2-minute-old alert is withheld"  "$J" "\"minute\":57"
absent "the 9-minute-old alert is withheld"  "$J" "Osasuna"
check "oldest visible alert is the 26-minute-old one" \
  "$(echo "$J" | jget alerts.0.home_team)" "Torino"
check "hidden count is reported" "$(echo "$J" | jget hidden_count)" "2"

echo; echo "=== 6. The delay window actually moves ==="
# Age the newest alert past 10 minutes; it should become visible to free.
q "UPDATE alerts SET fired_at = DATE_SUB(UTC_TIMESTAMP(), INTERVAL 11 MINUTE) WHERE id=1;" >/dev/null
J=$(api)
contains "newly-aged alert becomes visible to free" "$J" "\"minute\":57"
q "UPDATE alerts SET fired_at = DATE_SUB(UTC_TIMESTAMP(), INTERVAL 2 MINUTE) WHERE id=1;" >/dev/null
J=$(api)
absent "and is withheld again once it is recent" "$J" "\"minute\":57"

echo; echo "=== 7. New vs seen tracking ==="
q "DELETE FROM user_alert_views;" >/dev/null
login_as pro@tier.test
J=$(api)
check "first request marks every alert new" "$(echo "$J" | jget alerts.0.is_new)" "true"
check "views recorded for all 5" "$(q 'SELECT COUNT(*) FROM user_alert_views WHERE user_id=12;')" "5"
J=$(api)
check "second request marks them seen" "$(echo "$J" | jget alerts.0.is_new)" "false"
check "repeat request did not duplicate rows" \
  "$(q 'SELECT COUNT(*) FROM user_alert_views WHERE user_id=12;')" "5"
q "INSERT INTO alerts (sport,match_id,alert_type,home_team,away_team,league,minute,score,
     odds_before,odds_after,tier_required,fired_at)
   VALUES ('football',NULL,'red_card_drop','Ajax','PSV','Eredivisie',63,'1-0',
     2.00,3.00,'starter',UTC_TIMESTAMP());" >/dev/null
J=$(api)
check "a genuinely new alert is flagged new" "$(echo "$J" | jget alerts.0.is_new)" "true"
check "and it is the one just inserted"      "$(echo "$J" | jget alerts.0.home_team)" "Ajax"
check "seen tracking is per user, not global" \
  "$(login_as free@tier.test; api | jget alerts.0.is_new)" "true"
q "DELETE FROM alerts WHERE home_team='Ajax';" >/dev/null

echo; echo "=== 8. Sport filter (cricket readiness) ==="
login_as pro@tier.test
check "football filter returns the football alerts" "$(api '?sport=football' | jget count)" "5"
check "cricket filter returns nothing yet"          "$(api '?sport=cricket'  | jget count)" "0"
check "a bogus sport value is ignored, not injected" "$(api '?sport=DROP%20TABLE' | jget count)" "5"
check "alerts table intact after that" "$(q 'SELECT COUNT(*) FROM alerts;')" "5"

echo; echo "=== 9. Dashboard page renders the feed server-side ==="
login_as pro@tier.test
PAGE=$(curl -s -c "$JAR" -b "$JAR" "$BASE/dashboard.php")
check "dashboard is 200" \
  "$(curl -s -o /dev/null -w '%{http_code}' -c "$JAR" -b "$JAR" "$BASE/dashboard.php")" "200"
contains "alerts are in the HTML without JavaScript" "$PAGE" "Aston Villa"
contains "odds drift shown"    "$PAGE" "4.75"
contains "delta shown"         "$PAGE" "+53%"
contains "polling script loaded" "$PAGE" "/assets/dashboard.js"
contains "real-time wording for pro" "$PAGE" "Real-time feed"
absent  "no upgrade banner for pro" "$PAGE" "upgrade-banner"

login_as free@tier.test
PAGE=$(curl -s -c "$JAR" -b "$JAR" "$BASE/dashboard.php")
contains "free tier sees the upgrade banner" "$PAGE" "upgrade-banner"
contains "free tier told about the delay"    "$PAGE" "10 minutes after they fire"
absent  "free tier page omits the withheld alert" "$PAGE" "Aston Villa</p>"

echo; echo "=== 10. Empty feed degrades gracefully ==="
q "DELETE FROM user_alert_views; DELETE FROM alerts;" >/dev/null
login_as pro@tier.test
check "API reports zero alerts" "$(api | jget count)" "0"
check "API still ok"            "$(api | jget ok)"    "true"
PAGE=$(curl -s -c "$JAR" -b "$JAR" "$BASE/dashboard.php")
contains "dashboard shows an empty state" "$PAGE" "No alerts yet"
./tests/setup_local_db.sh "$DB" oddssmart devpass >/dev/null 2>&1

echo; echo "=== 11. Output escaping in the feed ==="
q "INSERT INTO alerts (sport,alert_type,home_team,away_team,league,minute,score,
     trigger_detail,odds_before,odds_after,tier_required,fired_at)
   VALUES ('football','red_card_drop','<script>alert(1)</script>','B','L',10,'0-0',
     'detail <img src=x onerror=alert(2)>',2.00,3.00,'free',UTC_TIMESTAMP());" >/dev/null
HASH=$(php -r 'echo password_hash("TierPass123!", PASSWORD_BCRYPT);')
q "INSERT INTO users (id,email,password_hash,email_verified)
   VALUES (12,'pro@tier.test','$HASH',1);
   INSERT INTO subscriptions (user_id,tier,status) VALUES (12,'pro','active');"
login_as pro@tier.test
PAGE=$(curl -s -c "$JAR" -b "$JAR" "$BASE/dashboard.php")
absent   "script tag not rendered raw"   "$PAGE" "<script>alert(1)</script>"
contains "script tag escaped"            "$PAGE" "&lt;script&gt;"
absent   "img onerror not rendered raw"  "$PAGE" "<img src=x onerror"
J=$(api)
absent   "JSON body carries no raw angle brackets" "$J" "<script>"
contains "JSON hex-escapes the tag instead"        "$J" "u003Cscript"
check "JSON still parses with hostile content" "$(echo "$J" | jget ok)" "true"
check "and the value decodes back to the original text" \
  "$(echo "$J" | jget alerts.0.home_team)" "<script>alert(1)</script>"

echo; echo "=== 12. No PHP warnings emitted ==="
WARN=$(grep -iE "PHP (Warning|Notice|Fatal|Deprecated)" /tmp/php-dash.log | head -5)
[ -z "$WARN" ] && ok "server log is clean" || { no "PHP diagnostics in the log"; echo "$WARN"; }

echo; echo "=========================================="
echo "  PASSED: $PASS    FAILED: $FAIL"
echo "=========================================="
[ "$FAIL" -eq 0 ]
