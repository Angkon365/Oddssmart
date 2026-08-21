#!/usr/bin/env bash
# Verification for build order step 5 (tier gating).
#
# Step 4 proved each tier sees the right feed. This suite is about the
# boundary itself: that entitlement is derived only from a valid
# subscription, that it cannot be talked up from the client side, and
# that it falls back cleanly when a plan ends.
#
#   tests/test_tiers.sh
set -u
cd "$(dirname "$0")/.."

PORT=8094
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
jget(){ php -r '$d=json_decode(file_get_contents("php://stdin"),true); $v=$d;
                foreach (explode(".", $argv[1]) as $p) { $v = $v[$p] ?? null; }
                if (is_bool($v)) { echo $v ? "true" : "false"; }
                elseif (is_array($v)) { echo count($v); }
                else { echo $v === null ? "null" : $v; }' "$1"; }
login_as(){ rm -f "$JAR"; local t; t=$(get_csrf login.php)
            curl -s -o /dev/null -c "$JAR" -b "$JAR" -X POST "$BASE/login.php" \
              -d "csrf_token=$t" -d "email=$1" -d "password=TierPass123!"; }
api(){ curl -s -c "$JAR" -b "$JAR" "$BASE/api/alerts.php${1:-}"; }
page(){ curl -s -c "$JAR" -b "$JAR" "$BASE/$1"; }

echo "=== Resetting database ==="
./tests/setup_local_db.sh "$DB" oddssmart devpass >/dev/null 2>&1 || exit 1
HASH=$(php -r 'echo password_hash("TierPass123!", PASSWORD_BCRYPT);')
mk(){ q "INSERT INTO users (id,email,password_hash,display_name,email_verified)
         VALUES ($1,'$2','$HASH','$3',1);"; }
mk 10 free@tier.test     "Free User"
mk 11 starter@tier.test  "Starter User"
mk 12 pro@tier.test      "Pro User"
mk 20 lapsed@tier.test   "Lapsed User"
mk 21 cancelled@tier.test "Cancelled User"
mk 22 pastdue@tier.test  "Past Due User"
mk 23 stacked@tier.test  "Stacked User"

q "INSERT INTO subscriptions (user_id,tier,status,current_period_end) VALUES
   (10,'free','active',NULL),
   (11,'starter','active', DATE_ADD(UTC_TIMESTAMP(), INTERVAL 20 DAY)),
   (12,'pro','active',     DATE_ADD(UTC_TIMESTAMP(), INTERVAL 20 DAY)),
   -- pro that ran out 30 days ago, alongside the free row every signup gets
   (20,'free','active',NULL),
   (20,'pro','active',     DATE_SUB(UTC_TIMESTAMP(), INTERVAL 30 DAY)),
   -- explicitly cancelled
   (21,'free','active',NULL),
   (21,'pro','cancelled',  DATE_ADD(UTC_TIMESTAMP(), INTERVAL 20 DAY)),
   -- failed payment
   (22,'free','active',NULL),
   (22,'starter','past_due', DATE_ADD(UTC_TIMESTAMP(), INTERVAL 20 DAY)),
   -- holds several valid plans at once
   (23,'free','active',NULL),
   (23,'pro','active',     DATE_ADD(UTC_TIMESTAMP(), INTERVAL 20 DAY)),
   (23,'starter','active', DATE_ADD(UTC_TIMESTAMP(), INTERVAL 20 DAY));"
echo "  seeded 7 users across every subscription state"

echo "=== Starting PHP server on :$PORT ==="
php -S "127.0.0.1:$PORT" -t public >/tmp/php-tiers.log 2>&1 &
SERVER_PID=$!
trap 'kill $SERVER_PID 2>/dev/null' EXIT
for _ in $(seq 1 40); do curl -s -o /dev/null "$BASE/login.php" && break; sleep 0.25; done

echo; echo "=== 1. Entitlement comes from a VALID subscription ==="
login_as free@tier.test;    check "free stays free"           "$(api | jget tier)" "free"
login_as starter@tier.test; check "starter resolves"          "$(api | jget tier)" "starter"
login_as pro@tier.test;     check "pro resolves"              "$(api | jget tier)" "pro"
login_as lapsed@tier.test;  check "expired pro falls to free" "$(api | jget tier)" "free"
# Changed deliberately in step 6. A cancelled plan keeps working until the
# period the customer already paid for runs out — cancelling stops the
# renewal, it does not buy back the remainder of the month. This user's
# period end is 20 days out, so they are still pro.
login_as cancelled@tier.test
check "cancelled pro keeps access through the paid period" "$(api | jget tier)" "pro"
q "UPDATE subscriptions SET current_period_end = DATE_SUB(UTC_TIMESTAMP(), INTERVAL 1 DAY)
    WHERE user_id=21 AND tier='pro';" >/dev/null
login_as cancelled@tier.test
check "and drops to free once that period ends" "$(api | jget tier)" "free"
q "UPDATE subscriptions SET current_period_end = DATE_ADD(UTC_TIMESTAMP(), INTERVAL 20 DAY)
    WHERE user_id=21 AND tier='pro';" >/dev/null
login_as pastdue@tier.test; check "past-due starter falls to free" "$(api | jget tier)" "free"
login_as stacked@tier.test; check "several valid plans grants the best one" "$(api | jget tier)" "pro"

echo; echo "=== 2. A lapse changes the feed, not just the label ==="
login_as lapsed@tier.test
J=$(api)
check "lapsed user is on the delayed feed" "$(echo "$J" | jget delayed)" "true"
check "lapsed user capped at 3 alerts"     "$(echo "$J" | jget count)"   "3"
login_as pro@tier.test
check "valid pro is not delayed"           "$(api | jget delayed)"       "false"
check "valid pro sees all 5"               "$(api | jget count)"         "5"

echo; echo "=== 3. Expiry is a moment in time, not a flag ==="
# Wind the pro user's period end back past now; the next request must downgrade.
q "UPDATE subscriptions SET current_period_end = DATE_SUB(UTC_TIMESTAMP(), INTERVAL 1 MINUTE)
    WHERE user_id=12 AND tier='pro';" >/dev/null
login_as pro@tier.test
check "a plan that just expired downgrades immediately" "$(api | jget tier)" "free"
q "UPDATE subscriptions SET current_period_end = DATE_ADD(UTC_TIMESTAMP(), INTERVAL 20 DAY)
    WHERE user_id=12 AND tier='pro';" >/dev/null
login_as pro@tier.test
check "restoring the period restores the tier" "$(api | jget tier)" "pro"

echo; echo "=== 4. Tier cannot be talked up from the client ==="
login_as free@tier.test
check "?tier=pro is ignored"            "$(api '?tier=pro' | jget tier)"          "free"
check "?tier=pro does not lift the cap" "$(api '?tier=pro' | jget count)"         "3"
check "?limit=50 is ignored"            "$(api '?limit=50' | jget count)"         "3"
check "?delay_minutes=0 is ignored"     "$(api '?delay_minutes=0' | jget count)"  "3"
check "?delayed=false is ignored"       "$(api '?delayed=false' | jget delayed)"  "true"
POSTED=$(curl -s -o /dev/null -w '%{http_code}' -c "$JAR" -b "$JAR" \
         -X POST "$BASE/api/alerts.php" -d "tier=pro")
check "POSTing a tier is refused outright" "$POSTED" "405"
# Forged cookies must ride ALONGSIDE the real session, not replace it —
# sending a bare Cookie header would just drop the session and get a 401,
# which proves nothing about whether a tier cookie would be believed.
printf '127.0.0.1\tFALSE\t/\tFALSE\t0\ttier\tpro\n' >> "$JAR"
printf '127.0.0.1\tFALSE\t/\tFALSE\t0\toddssmart_tier\tpro\n' >> "$JAR"
printf '127.0.0.1\tFALSE\t/\tFALSE\t0\tsubscription\tpro\n' >> "$JAR"
J=$(api)
check "the session still authenticates with the extra cookies" "$(echo "$J" | jget ok)" "true"
check "a forged tier cookie changes nothing" "$(echo "$J" | jget tier)" "free"
check "and the feed stays capped"            "$(echo "$J" | jget count)" "3"

echo; echo "=== 5. Editing your own row is the only thing that works ==="
q "UPDATE subscriptions SET tier='pro' WHERE user_id=10 AND tier='free';" >/dev/null
login_as free@tier.test
check "a genuine database change does take effect" "$(api | jget tier)" "pro"
q "UPDATE subscriptions SET tier='free' WHERE user_id=10 AND tier='pro';" >/dev/null
login_as free@tier.test
check "and reverting takes effect too" "$(api | jget tier)" "free"

echo; echo "=== 6. The dashboard reflects the tier ==="
login_as free@tier.test
P=$(page dashboard.php)
contains "free sees the upgrade banner"   "$P" "upgrade-banner"
contains "free is told about the delay"   "$P" "10 minutes after they fire"
absent   "free sees no lapse notice"      "$P" "no longer active"

login_as pro@tier.test
P=$(page dashboard.php)
absent   "pro sees no upgrade banner"     "$P" "upgrade-banner"
contains "pro is told the feed is live"   "$P" "Real-time feed"

login_as lapsed@tier.test
P=$(page dashboard.php)
contains "lapsed user is told their plan ended" "$P" "no longer active"
contains "lapsed user offered reactivation"     "$P" "Reactivate"
contains "and is on the delayed feed"           "$P" "upgrade-banner"

# Still inside the paid period, so no lapse notice and no delayed feed.
login_as cancelled@tier.test
P=$(page dashboard.php)
absent   "cancelled-but-paid user sees no lapse notice" "$P" "no longer active"
contains "and is still on the live feed"                "$P" "Real-time feed"
# Once the period ends, they are told.
q "UPDATE subscriptions SET current_period_end = DATE_SUB(UTC_TIMESTAMP(), INTERVAL 1 DAY)
    WHERE user_id=21 AND tier='pro';" >/dev/null
login_as cancelled@tier.test
contains "expired cancellation is explained" "$(page dashboard.php)" "it was cancelled"
q "UPDATE subscriptions SET current_period_end = DATE_ADD(UTC_TIMESTAMP(), INTERVAL 20 DAY)
    WHERE user_id=21 AND tier='pro';" >/dev/null
login_as pastdue@tier.test
contains "past-due user told the payment failed" "$(page dashboard.php)" "did not go through"

echo; echo "=== 7. The upgrade page agrees with the gating ==="
login_as free@tier.test
P=$(page upgrade.php)
contains "prices come from the tier table" "$P" "\$25"
contains "pro price shown"                 "$P" "\$59"
contains "free marked as the current plan" "$P" "Your plan"
contains "starter offered"                 "$P" "Choose Starter"
contains "pro offered"                     "$P" "Choose Pro"

login_as pro@tier.test
P=$(page upgrade.php)
absent   "pro is not offered an upgrade to pro" "$P" "Choose Pro"
contains "lower tiers shown as included"        "$P" "Included in your plan"

echo; echo "=== 8. Account page reports the plan honestly ==="
login_as pro@tier.test
P=$(page account.php)
check "account page is 200" \
  "$(curl -s -o /dev/null -w '%{http_code}' -c "$JAR" -b "$JAR" "$BASE/account.php")" "200"
contains "shows the tier"        "$P" "Pro"
contains "shows the price"       "$P" "\$59/month"
contains "shows the renewal date" "$P" "Renews on"
contains "says the feed is live"  "$P" "live feed with no delay"

login_as lapsed@tier.test
P=$(page account.php)
contains "lapsed account shows free"        "$P" "Free"
contains "and mentions the previous plan"   "$P" "no longer active"

echo; echo "=== 9. Account edits are guarded and take effect ==="
login_as pro@tier.test
NOTOKEN=$(curl -s -c "$JAR" -b "$JAR" -X POST "$BASE/account.php" \
          -d "action=profile" -d "display_name=Hacked")
contains "profile edit without CSRF is refused" "$NOTOKEN" "session expired"
check "and nothing was written" \
  "$(q "SELECT display_name FROM users WHERE id=12;")" "Pro User"

T=$(page account.php | csrf_from)
curl -s -o /dev/null -c "$JAR" -b "$JAR" -X POST "$BASE/account.php" \
  --data-urlencode "csrf_token=$T" --data-urlencode "action=profile" \
  --data-urlencode "display_name=Renamed" --data-urlencode "telegram_handle=@newhandle1"
check "display name saved"     "$(q "SELECT display_name FROM users WHERE id=12;")" "Renamed"
check "telegram handle saved"  "$(q "SELECT telegram_handle FROM users WHERE id=12;")" "@newhandle1"

T=$(page account.php | csrf_from)
BADTG=$(curl -s -c "$JAR" -b "$JAR" -X POST "$BASE/account.php" \
        --data-urlencode "csrf_token=$T" --data-urlencode "action=profile" \
        --data-urlencode "telegram_handle=no")
contains "malformed telegram handle rejected" "$BADTG" "5-32 letters"
check "and the stored handle is untouched" \
  "$(q "SELECT telegram_handle FROM users WHERE id=12;")" "@newhandle1"

echo; echo "=== 10. Password change ==="
OLDHASH=$(q "SELECT password_hash FROM users WHERE id=12;")
T=$(page account.php | csrf_from)
WRONG=$(curl -s -c "$JAR" -b "$JAR" -X POST "$BASE/account.php" \
        --data-urlencode "csrf_token=$T" --data-urlencode "action=password" \
        --data-urlencode "current_password=WrongPass1!" \
        --data-urlencode "new_password=BrandNew123!" \
        --data-urlencode "confirm_password=BrandNew123!")
contains "wrong current password refused" "$WRONG" "not correct"
check "hash unchanged" "$(q "SELECT password_hash='$OLDHASH' FROM users WHERE id=12;")" "1"

T=$(page account.php | csrf_from)
SHORT=$(curl -s -c "$JAR" -b "$JAR" -X POST "$BASE/account.php" \
        --data-urlencode "csrf_token=$T" --data-urlencode "action=password" \
        --data-urlencode "current_password=TierPass123!" \
        --data-urlencode "new_password=abc" --data-urlencode "confirm_password=abc")
contains "short new password refused" "$SHORT" "at least 8 characters"

T=$(page account.php | csrf_from)
GOOD=$(curl -s -c "$JAR" -b "$JAR" -X POST "$BASE/account.php" \
       --data-urlencode "csrf_token=$T" --data-urlencode "action=password" \
       --data-urlencode "current_password=TierPass123!" \
       --data-urlencode "new_password=BrandNew123!" \
       --data-urlencode "confirm_password=BrandNew123!")
contains "password change confirmed" "$GOOD" "has been changed"
check "hash actually changed" "$(q "SELECT password_hash='$OLDHASH' FROM users WHERE id=12;")" "0"
check "the new password verifies" \
  "$(php -r 'echo password_verify("BrandNew123!", $argv[1]) ? "yes":"no";' \
      "$(q "SELECT password_hash FROM users WHERE id=12;")")" "yes"

echo; echo "=== 11. No PHP diagnostics ==="
WARN=$(grep -iE "PHP (Warning|Notice|Fatal|Deprecated)" /tmp/php-tiers.log | head -5)
[ -z "$WARN" ] && ok "server log is clean" || { no "PHP diagnostics in the log"; echo "$WARN"; }

echo; echo "=========================================="
echo "  PASSED: $PASS    FAILED: $FAIL"
echo "=========================================="
[ "$FAIL" -eq 0 ]
