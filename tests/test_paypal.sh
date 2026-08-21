#!/usr/bin/env bash
# Verification for build order step 6 (PayPal subscriptions).
#
# Runs the real webhook, subscribe and cancel handlers against a stubbed
# PayPal transport, so signature verification, idempotency and every
# subscription transition are exercised without live credentials.
#
#   tests/test_paypal.sh
set -u
cd "$(dirname "$0")/.."

PORT=8096
BASE="http://127.0.0.1:$PORT"
JAR=$(mktemp -d)/cookies.txt
MOCK=$(mktemp -d)/paypal_mock.json
DB=oddssmart
PASS=0; FAIL=0

ok(){ echo "  PASS: $1"; PASS=$((PASS+1)); }
no(){ echo "  FAIL: $1"; FAIL=$((FAIL+1)); }
check(){ [ "$2" = "$3" ] && ok "$1" || no "$1 (expected '$3', got '$2')"; }
contains(){ case "$2" in *"$3"*) ok "$1";; *) no "$1 (missing '$3')";; esac; }
absent(){ case "$2" in *"$3"*) no "$1 (unexpectedly found '$3')";; *) ok "$1";; esac; }
q(){ mysql -N -B "$DB" -e "$1" 2>/dev/null; }
jget(){ php -r '$d=json_decode(file_get_contents("php://stdin"),true); $v=$d;
                foreach (explode(".", $argv[1]) as $p) { $v = $v[$p] ?? null; }
                if (is_bool($v)) { echo $v ? "true":"false"; }
                elseif (is_array($v)) { echo count($v); }
                else { echo $v === null ? "null" : $v; }' "$1"; }
# Pages carry the token either as a form input or, where there is no
# form, in the inline JS config. Accept both.
# Forms render it as an input; pages without a form (upgrade.php) render
# it into a JS object literal as `csrf: "..."`. Accept either shape.
csrf_from(){ grep -oE '(name="csrf_token" value="|csrf"?: *")[a-f0-9]{64}' \
             | grep -oE '[a-f0-9]{64}' | head -1; }

PLAN_STARTER="P-STARTER-TEST"
PLAN_PRO="P-PRO-TEST"

# Point the mock at a subscription fixture.
stub(){  # stub <verify> <sub_id> <plan_id> <status> <user_id> <next_billing>
  php -r '
    $c = ["verify" => $argv[1], "subscriptions" => []];
    if ($argv[2] !== "") {
      $c["subscriptions"][$argv[2]] = [
        "id" => $argv[2], "plan_id" => $argv[3], "status" => $argv[4],
        "custom_id" => $argv[5],
        "billing_info" => ["next_billing_time" => $argv[6]],
      ];
    }
    file_put_contents($argv[7], json_encode($c));
  ' "$1" "$2" "$3" "$4" "$5" "$6" "$MOCK"
}
stub_raw(){ printf '%s' "$1" > "$MOCK"; }

# Deliver a webhook with PayPal's signature headers present.
hook(){  # hook <json>
  curl -s -X POST "$BASE/api/paypal_webhook.php" \
    -H 'Content-Type: application/json' \
    -H 'PAYPAL-AUTH-ALGO: SHA256withRSA' \
    -H 'PAYPAL-CERT-URL: https://api.sandbox.paypal.com/v1/notifications/certs/CERT-abc' \
    -H 'PAYPAL-TRANSMISSION-ID: txn-0001' \
    -H 'PAYPAL-TRANSMISSION-SIG: c2ln' \
    -H 'PAYPAL-TRANSMISSION-TIME: 2026-08-20T10:00:00Z' \
    --data "$1"
}
hook_status(){ curl -s -o /dev/null -w '%{http_code}' -X POST "$BASE/api/paypal_webhook.php" \
    -H 'Content-Type: application/json' \
    -H 'PAYPAL-AUTH-ALGO: SHA256withRSA' \
    -H 'PAYPAL-CERT-URL: https://api.sandbox.paypal.com/v1/notifications/certs/CERT-abc' \
    -H 'PAYPAL-TRANSMISSION-ID: txn-0001' \
    -H 'PAYPAL-TRANSMISSION-SIG: c2ln' \
    -H 'PAYPAL-TRANSMISSION-TIME: 2026-08-20T10:00:00Z' \
    --data "$1"; }

activated_event(){ # <event_id> <sub_id> <plan> <user>
  printf '{"id":"%s","event_type":"BILLING.SUBSCRIPTION.ACTIVATED","resource":{"id":"%s","plan_id":"%s","custom_id":"%s","status":"ACTIVE"}}' "$1" "$2" "$3" "$4"
}
tier_of(){ q "SELECT COALESCE(s.tier,'free') FROM users u
   LEFT JOIN subscriptions s ON s.user_id=u.id
     AND ((s.status='active' AND (s.current_period_end IS NULL OR s.current_period_end > UTC_TIMESTAMP()))
       OR (s.status='cancelled' AND s.current_period_end IS NOT NULL AND s.current_period_end > UTC_TIMESTAMP()))
   WHERE u.id=$1 ORDER BY FIELD(s.tier,'free','starter','pro') DESC, s.id DESC LIMIT 1"; }

echo "=== Resetting database ==="
./tests/setup_local_db.sh "$DB" oddssmart devpass >/dev/null 2>&1 || exit 1
HASH=$(php -r 'echo password_hash("PayPass123!", PASSWORD_BCRYPT);')
q "INSERT INTO users (id,email,password_hash,display_name,email_verified) VALUES
   (30,'buyer@pay.test','$HASH','Buyer',1),
   (31,'other@pay.test','$HASH','Other',1);
   INSERT INTO subscriptions (user_id,tier,status) VALUES (30,'free','active'),(31,'free','active');"

echo "=== Starting server with the stub transport ==="
cat > /tmp/paypal-test.env <<EOF
APP_ENV=development
APP_URL=$BASE
APP_NAME=OddsSmart
FORCE_HTTPS=false
DB_HOST=127.0.0.1
DB_PORT=3306
DB_NAME=$DB
DB_USER=oddssmart
DB_PASS=devpass
MAIL_FROM=no-reply@oddssmart.local
MAIL_FROM_NAME=OddsSmart
PAYPAL_ENV=sandbox
PAYPAL_CLIENT_ID=stub-client-id
PAYPAL_SECRET=stub-secret
PAYPAL_WEBHOOK_ID=WH-STUB-1
PAYPAL_PLAN_STARTER=$PLAN_STARTER
PAYPAL_PLAN_PRO=$PLAN_PRO
EOF
cp .env /tmp/paypal-env-backup 2>/dev/null || true
cp /tmp/paypal-test.env .env

PAYPAL_MOCK_FILE="$MOCK" php -S "127.0.0.1:$PORT" -t public tests/paypal_mock_router.php \
  >/tmp/php-paypal.log 2>&1 &
SERVER_PID=$!
restore(){ kill $SERVER_PID 2>/dev/null; [ -f /tmp/paypal-env-backup ] && cp /tmp/paypal-env-backup .env; }
trap restore EXIT
for _ in $(seq 1 40); do curl -s -o /dev/null "$BASE/login.php" && break; sleep 0.25; done

FUTURE=$(date -u -d '+30 days' '+%Y-%m-%dT%H:%M:%SZ')

echo; echo "=== 1. The webhook refuses anything it cannot verify ==="
stub "FAILURE" "I-AAA111" "$PLAN_PRO" "ACTIVE" "30" "$FUTURE"
check "a bad signature is rejected 401" "$(hook_status "$(activated_event evt-bad I-AAA111 "$PLAN_PRO" 30)")" "401"
check "and nothing was granted" "$(tier_of 30)" "free"
check "and the event was not recorded" "$(q "SELECT COUNT(*) FROM paypal_webhook_events;")" "0"

stub "SUCCESS" "I-AAA111" "$PLAN_PRO" "ACTIVE" "30" "$FUTURE"
NOSIG=$(curl -s -o /dev/null -w '%{http_code}' -X POST "$BASE/api/paypal_webhook.php" \
        -H 'Content-Type: application/json' --data "$(activated_event evt-nosig I-AAA111 "$PLAN_PRO" 30)")
check "missing signature headers rejected 401" "$NOSIG" "401"

# A cert_url pointing away from PayPal must never be validated against.
EVIL=$(curl -s -o /dev/null -w '%{http_code}' -X POST "$BASE/api/paypal_webhook.php" \
       -H 'Content-Type: application/json' \
       -H 'PAYPAL-AUTH-ALGO: SHA256withRSA' \
       -H 'PAYPAL-CERT-URL: https://evil.example.com/certs/CERT' \
       -H 'PAYPAL-TRANSMISSION-ID: txn-evil' \
       -H 'PAYPAL-TRANSMISSION-SIG: c2ln' \
       -H 'PAYPAL-TRANSMISSION-TIME: 2026-08-20T10:00:00Z' \
       --data "$(activated_event evt-evil I-AAA111 "$PLAN_PRO" 30)")
check "a non-PayPal cert_url is rejected" "$EVIL" "401"

stub_raw '{"verify":"SUCCESS","verify_unreachable":true}'
check "PayPal being unreachable fails closed" \
  "$(hook_status "$(activated_event evt-unreach I-AAA111 "$PLAN_PRO" 30)")" "401"
check "still nothing granted" "$(tier_of 30)" "free"

echo; echo "=== 2. A verified activation grants the tier ==="
stub "SUCCESS" "I-AAA111" "$PLAN_PRO" "ACTIVE" "30" "$FUTURE"
R=$(hook "$(activated_event evt-001 I-AAA111 "$PLAN_PRO" 30)")
check "handler reports activation" "$(echo "$R" | jget result)" "activated"
check "user is now pro"            "$(tier_of 30)" "pro"
check "paypal id stored" \
  "$(q "SELECT paypal_subscription_id FROM subscriptions WHERE user_id=30 AND tier='pro';")" "I-AAA111"
check "period end stored from PayPal, not guessed" \
  "$(q "SELECT DATE(current_period_end) FROM subscriptions WHERE paypal_subscription_id='I-AAA111';")" \
  "$(date -u -d '+30 days' '+%Y-%m-%d')"
check "event marked processed" \
  "$(q "SELECT status FROM paypal_webhook_events WHERE event_id='evt-001';")" "processed"

echo; echo "=== 3. Redelivery is harmless ==="
BEFORE=$(q "SELECT COUNT(*) FROM subscriptions WHERE user_id=30;")
R=$(hook "$(activated_event evt-001 I-AAA111 "$PLAN_PRO" 30)")
check "replay is recognised" "$(echo "$R" | jget result)" "duplicate_ignored"
check "no extra subscription row created" "$(q "SELECT COUNT(*) FROM subscriptions WHERE user_id=30;")" "$BEFORE"
check "still exactly one pro row" \
  "$(q "SELECT COUNT(*) FROM subscriptions WHERE user_id=30 AND tier='pro';")" "1"

echo; echo "=== 4. Unknown plans and users are refused, not guessed ==="
stub "SUCCESS" "I-BBB222" "P-SOMETHING-ELSE" "ACTIVE" "30" "$FUTURE"
R=$(hook "$(activated_event evt-002 I-BBB222 P-SOMETHING-ELSE 30)")
check "an unrecognised plan grants nothing" "$(echo "$R" | jget result)" "unknown_plan"
check "event closed as ignored" \
  "$(q "SELECT status FROM paypal_webhook_events WHERE event_id='evt-002';")" "ignored"

stub "SUCCESS" "I-CCC333" "$PLAN_PRO" "ACTIVE" "9999" "$FUTURE"
R=$(hook "$(activated_event evt-003 I-CCC333 "$PLAN_PRO" 9999)")
check "an unknown user grants nothing" "$(echo "$R" | jget result)" "unknown_user"
check "no subscription row was created" \
  "$(q "SELECT COUNT(*) FROM subscriptions WHERE paypal_subscription_id='I-CCC333';")" "0"

echo; echo "=== 5. Renewal extends the paid period ==="
q "UPDATE subscriptions SET current_period_end = DATE_ADD(UTC_TIMESTAMP(), INTERVAL 2 DAY)
    WHERE paypal_subscription_id='I-AAA111';" >/dev/null
NEXT=$(date -u -d '+32 days' '+%Y-%m-%dT%H:%M:%SZ')
stub "SUCCESS" "I-AAA111" "$PLAN_PRO" "ACTIVE" "30" "$NEXT"
R=$(hook "$(printf '{"id":"evt-004","event_type":"PAYMENT.SALE.COMPLETED","resource":{"id":"SALE-1","billing_agreement_id":"I-AAA111","amount":{"total":"59.00","currency":"USD"}}}')")
check "payment extends the period" "$(echo "$R" | jget result)" "period_extended"
check "period end moved forward" \
  "$(q "SELECT DATE(current_period_end) FROM subscriptions WHERE paypal_subscription_id='I-AAA111';")" \
  "$(date -u -d '+32 days' '+%Y-%m-%d')"

# An out-of-order or replayed payment must never shorten a paid period.
STALE=$(date -u -d '+5 days' '+%Y-%m-%dT%H:%M:%SZ')
stub "SUCCESS" "I-AAA111" "$PLAN_PRO" "ACTIVE" "30" "$STALE"
hook "$(printf '{"id":"evt-005","event_type":"PAYMENT.SALE.COMPLETED","resource":{"id":"SALE-2","billing_agreement_id":"I-AAA111"}}')" >/dev/null
check "a stale payment does not shorten the period" \
  "$(q "SELECT DATE(current_period_end) FROM subscriptions WHERE paypal_subscription_id='I-AAA111';")" \
  "$(date -u -d '+32 days' '+%Y-%m-%d')"

echo; echo "=== 6. Failed payment drops the tier ==="
stub "SUCCESS" "I-AAA111" "$PLAN_PRO" "ACTIVE" "30" "$FUTURE"
R=$(hook "$(printf '{"id":"evt-006","event_type":"BILLING.SUBSCRIPTION.PAYMENT.FAILED","resource":{"id":"I-AAA111"}}')")
check "handler reports past_due" "$(echo "$R" | jget result)" "past_due"
check "status is past_due" \
  "$(q "SELECT status FROM subscriptions WHERE paypal_subscription_id='I-AAA111';")" "past_due"
check "an unpaid subscription grants nothing" "$(tier_of 30)" "free"

# A later successful payment must bring them back.
stub "SUCCESS" "I-AAA111" "$PLAN_PRO" "ACTIVE" "30" "$NEXT"
hook "$(printf '{"id":"evt-007","event_type":"PAYMENT.SALE.COMPLETED","resource":{"id":"SALE-3","billing_agreement_id":"I-AAA111"}}')" >/dev/null
check "a successful payment restores access" "$(tier_of 30)" "pro"

echo; echo "=== 7. Cancellation keeps the period already paid for ==="
stub "SUCCESS" "I-AAA111" "$PLAN_PRO" "CANCELLED" "30" "$NEXT"
R=$(hook "$(printf '{"id":"evt-008","event_type":"BILLING.SUBSCRIPTION.CANCELLED","resource":{"id":"I-AAA111"}}')")
check "handler reports cancelled" "$(echo "$R" | jget result)" "cancelled"
check "status recorded as cancelled" \
  "$(q "SELECT status FROM subscriptions WHERE paypal_subscription_id='I-AAA111';")" "cancelled"
check "access continues through the paid period" "$(tier_of 30)" "pro"
q "UPDATE subscriptions SET current_period_end = DATE_SUB(UTC_TIMESTAMP(), INTERVAL 1 DAY)
    WHERE paypal_subscription_id='I-AAA111';" >/dev/null
check "and stops once that period ends" "$(tier_of 30)" "free"

echo; echo "=== 8. Checkout return: only your own subscription ==="
q "DELETE FROM subscriptions WHERE user_id IN (30,31);
   INSERT INTO subscriptions (user_id,tier,status) VALUES (30,'free','active'),(31,'free','active');" >/dev/null
login(){ rm -f "$JAR"; local t; t=$(curl -s -c "$JAR" -b "$JAR" "$BASE/login.php" | csrf_from)
         curl -s -o /dev/null -c "$JAR" -b "$JAR" -X POST "$BASE/login.php" \
           -d "csrf_token=$t" -d "email=$1" -d "password=PayPass123!"; }
subscribe(){ local t; t=$(curl -s -c "$JAR" -b "$JAR" "$BASE/upgrade.php" | csrf_from)
             curl -s -c "$JAR" -b "$JAR" -X POST "$BASE/api/paypal_subscribe.php" \
               -H 'Content-Type: application/json' \
               --data "{\"csrf_token\":\"$t\",\"subscription_id\":\"$1\"}"; }

stub "SUCCESS" "I-DDD444" "$PLAN_STARTER" "ACTIVE" "30" "$FUTURE"
login other@pay.test
R=$(subscribe "I-DDD444")
check "user 31 cannot claim user 30's subscription" "$(echo "$R" | jget error)" "not_your_subscription"
check "user 31 is still free" "$(tier_of 31)" "free"

login buyer@pay.test
R=$(subscribe "I-DDD444")
check "the rightful owner is granted the tier" "$(echo "$R" | jget tier)" "starter"
check "and reports it settled" "$(echo "$R" | jget settled)" "true"
check "user 30 is now starter" "$(tier_of 30)" "starter"

echo; echo "=== 9. Checkout return is guarded ==="
NOAUTH=$(curl -s -X POST "$BASE/api/paypal_subscribe.php" -H 'Content-Type: application/json' \
         --data '{"subscription_id":"I-DDD444"}')
check "anonymous callers rejected" "$(echo "$NOAUTH" | jget error)" "not_authenticated"
login buyer@pay.test
BADCSRF=$(curl -s -c "$JAR" -b "$JAR" -X POST "$BASE/api/paypal_subscribe.php" \
          -H 'Content-Type: application/json' \
          --data '{"csrf_token":"deadbeef","subscription_id":"I-DDD444"}')
check "a bad CSRF token is rejected" "$(echo "$BADCSRF" | jget error)" "csrf_failed"
T=$(curl -s -c "$JAR" -b "$JAR" "$BASE/upgrade.php" | csrf_from)
BADID=$(curl -s -c "$JAR" -b "$JAR" -X POST "$BASE/api/paypal_subscribe.php" \
        -H 'Content-Type: application/json' \
        --data "{\"csrf_token\":\"$T\",\"subscription_id\":\"'; DROP TABLE users; --\"}")
check "a malformed subscription id is refused" "$(echo "$BADID" | jget error)" "bad_subscription_id"
check "users table intact" "$(q 'SELECT COUNT(*) FROM users;')" "3"

echo; echo "=== 10. Upgrading retires the old plan ==="
stub "SUCCESS" "I-EEE555" "$PLAN_PRO" "ACTIVE" "30" "$FUTURE"
rm -f "$MOCK.calls"
login buyer@pay.test
R=$(subscribe "I-EEE555")
check "upgrade to pro succeeds" "$(echo "$R" | jget tier)" "pro"
check "the old starter row is retired" \
  "$(q "SELECT status FROM subscriptions WHERE paypal_subscription_id='I-DDD444';")" "expired"
check "user is on pro, not both" "$(tier_of 30)" "pro"
contains "the old plan was cancelled at PayPal too" \
  "$(cat "$MOCK.calls" 2>/dev/null)" "I-DDD444/cancel"

echo; echo "=== 11. Cancelling from the account page ==="
stub "SUCCESS" "I-EEE555" "$PLAN_PRO" "ACTIVE" "30" "$FUTURE"
login buyer@pay.test
T=$(curl -s -c "$JAR" -b "$JAR" "$BASE/account.php" | csrf_from)
R=$(curl -s -c "$JAR" -b "$JAR" -X POST "$BASE/api/paypal_cancel.php" \
    -H 'Content-Type: application/json' --data "{\"csrf_token\":\"$T\"}")
check "cancel succeeds" "$(echo "$R" | jget ok)" "true"
contains "user told when access ends" "$(echo "$R" | jget message)" "continues until"
check "row marked cancelled" \
  "$(q "SELECT status FROM subscriptions WHERE paypal_subscription_id='I-EEE555';")" "cancelled"
check "access continues for now" "$(tier_of 30)" "pro"
P=$(curl -s -c "$JAR" -b "$JAR" "$BASE/account.php")
contains "account page says it will not renew" "$P" "will not renew"

# PayPal refusing the cancel must not leave the local row out of step.
q "UPDATE subscriptions SET status='active' WHERE paypal_subscription_id='I-EEE555';" >/dev/null
stub_raw "{\"verify\":\"SUCCESS\",\"cancel_status\":500,\"subscriptions\":{\"I-EEE555\":{\"id\":\"I-EEE555\",\"plan_id\":\"$PLAN_PRO\",\"status\":\"ACTIVE\",\"custom_id\":\"30\",\"billing_info\":{\"next_billing_time\":\"$FUTURE\"}}}}"
login buyer@pay.test
T=$(curl -s -c "$JAR" -b "$JAR" "$BASE/account.php" | csrf_from)
R=$(curl -s -c "$JAR" -b "$JAR" -X POST "$BASE/api/paypal_cancel.php" \
    -H 'Content-Type: application/json' --data "{\"csrf_token\":\"$T\"}")
check "a PayPal failure is reported, not swallowed" "$(echo "$R" | jget error)" "paypal_refused"
check "and the row stays active rather than drifting" \
  "$(q "SELECT status FROM subscriptions WHERE paypal_subscription_id='I-EEE555';")" "active"

echo; echo "=== 12. The upgrade page renders real checkout ==="
stub "SUCCESS" "" "" "" "" ""
login buyer@pay.test
P=$(curl -s -c "$JAR" -b "$JAR" "$BASE/upgrade.php")
contains "PayPal SDK is loaded"        "$P" "paypal.com/sdk/js"
contains "client id passed to the SDK" "$P" "client-id=stub-client-id"
contains "subscription intent set"     "$P" "intent=subscription"
contains "checkout script included"    "$P" "/assets/checkout.js"
absent  "no longer says checkout is unconnected" "$P" "Checkout is not connected"

echo; echo "=== 13. Without credentials the buttons stay inert ==="
sed -i 's/^PAYPAL_CLIENT_ID=.*/PAYPAL_CLIENT_ID=/' .env
P=$(curl -s -c "$JAR" -b "$JAR" "$BASE/upgrade.php")
absent   "SDK not loaded when unconfigured" "$P" "paypal.com/sdk/js"
contains "and the page says so"             "$P" "Checkout is not connected"
cp /tmp/paypal-test.env .env

echo; echo "=== 14. No PHP diagnostics ==="
WARN=$(grep -iE "PHP (Warning|Notice|Fatal|Deprecated)" /tmp/php-paypal.log | head -5)
[ -z "$WARN" ] && ok "server log is clean" || { no "PHP diagnostics in the log"; echo "$WARN"; }

echo; echo "=========================================="
echo "  PASSED: $PASS    FAILED: $FAIL"
echo "=========================================="
[ "$FAIL" -eq 0 ]
