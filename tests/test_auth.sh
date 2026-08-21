#!/usr/bin/env bash
# End-to-end verification for build order step 2 (auth).
# Drives a real PHP server over HTTP with curl — no mocking.
#
#   tests/test_auth.sh
set -u
cd "$(dirname "$0")/.."

PORT=8089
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

# Pull the CSRF token out of a rendered form.
csrf_from(){ grep -o 'name="csrf_token" value="[a-f0-9]*"' | head -1 | grep -o '[a-f0-9]\{64\}'; }
# Fetch a page and return its CSRF token, persisting the session cookie.
get_csrf(){ curl -s -c "$JAR" -b "$JAR" "$BASE/$1" | csrf_from; }
status_of(){ curl -s -o /dev/null -w '%{http_code}' -c "$JAR" -b "$JAR" "$BASE/$1"; }
location_of(){ curl -s -o /dev/null -w '%{redirect_url}' -c "$JAR" -b "$JAR" "$BASE/$1"; }

echo "=== Resetting database ==="
./tests/setup_local_db.sh "$DB" oddssmart devpass >/dev/null 2>&1 || { echo "db setup failed"; exit 1; }
rm -f storage/mail.log

echo "=== Starting PHP server on :$PORT ==="
php -S "127.0.0.1:$PORT" -t public >/tmp/php-server.log 2>&1 &
SERVER_PID=$!
trap 'kill $SERVER_PID 2>/dev/null' EXIT
for _ in $(seq 1 40); do
  curl -s -o /dev/null "$BASE/login.php" && break
  sleep 0.25
done

echo; echo "=== 1. Pages render ==="
check "register.php returns 200" "$(status_of register.php)" "200"
check "login.php returns 200"    "$(status_of login.php)"    "200"
check "verify.php returns 200"   "$(status_of verify.php)"   "200"

echo; echo "=== 2. Includes are not directly executable ==="
for f in db session mailer header footer; do
  check "includes/$f.php refuses direct access" "$(status_of "includes/$f.php")" "403"
done

echo; echo "=== 3. Auth guard protects the dashboard ==="
rm -f "$JAR"
check "anonymous dashboard redirects" "$(status_of dashboard.php)" "302"
contains "redirect target is login" "$(location_of dashboard.php)" "/login.php"

echo; echo "=== 4. CSRF is enforced ==="
POST_NO_TOKEN=$(curl -s -c "$JAR" -b "$JAR" -X POST "$BASE/register.php" \
  -d "email=csrf@test.io&password=Str0ngPass!&password_confirm=Str0ngPass!")
contains "register without a CSRF token is rejected" "$POST_NO_TOKEN" "session expired"
check "no user created by tokenless POST" \
  "$(q "SELECT COUNT(*) FROM users WHERE email='csrf@test.io';")" "0"

BAD=$(curl -s -c "$JAR" -b "$JAR" -X POST "$BASE/register.php" \
  -d "csrf_token=$(printf 'a%.0s' $(seq 1 64))&email=csrf2@test.io&password=Str0ngPass!&password_confirm=Str0ngPass!")
contains "register with a forged CSRF token is rejected" "$BAD" "session expired"
check "no user created by forged token" \
  "$(q "SELECT COUNT(*) FROM users WHERE email='csrf2@test.io';")" "0"

echo; echo "=== 5. Registration validation ==="
rm -f "$JAR"; TOKEN=$(get_csrf register.php)
[ -n "$TOKEN" ] && ok "CSRF token present in the register form" || no "no CSRF token in register form"

reg(){ curl -s -c "$JAR" -b "$JAR" -X POST "$BASE/register.php" \
        -d "csrf_token=$1" -d "email=$2" -d "password=$3" -d "password_confirm=$4" \
        --data-urlencode "telegram_handle=${5:-}"; }

R=$(reg "$TOKEN" "not-an-email" "Str0ngPass!" "Str0ngPass!")
contains "invalid email rejected" "$R" "valid email address"

TOKEN=$(get_csrf register.php)
R=$(reg "$TOKEN" "short@test.io" "abc" "abc")
contains "short password rejected" "$R" "at least 8 characters"

TOKEN=$(get_csrf register.php)
R=$(reg "$TOKEN" "mismatch@test.io" "Str0ngPass!" "Different1!")
contains "password mismatch rejected" "$R" "do not match"

TOKEN=$(get_csrf register.php)
LONGPW=$(printf 'x%.0s' $(seq 1 80))
R=$(reg "$TOKEN" "longpw@test.io" "$LONGPW" "$LONGPW")
contains "over-72-byte password rejected (bcrypt truncation)" "$R" "72 characters or fewer"

TOKEN=$(get_csrf register.php)
R=$(reg "$TOKEN" "badtg@test.io" "Str0ngPass!" "Str0ngPass!" "bad handle!")
contains "malformed telegram handle rejected" "$R" "5-32 letters"

check "no invalid registrations reached the database" \
  "$(q "SELECT COUNT(*) FROM users WHERE email LIKE '%@test.io';")" "0"

echo; echo "=== 6. Successful registration ==="
TOKEN=$(get_csrf register.php)
R=$(reg "$TOKEN" "newuser@test.io" "Str0ngPass!" "Str0ngPass!" "@newuser99")
contains "confirmation screen shown" "$R" "Check your email"
check "user row created" "$(q "SELECT COUNT(*) FROM users WHERE email='newuser@test.io';")" "1"
check "user starts unverified" "$(q "SELECT email_verified FROM users WHERE email='newuser@test.io';")" "0"
check "verify token is 64 hex chars" \
  "$(q "SELECT CHAR_LENGTH(verify_token) FROM users WHERE email='newuser@test.io';")" "64"
check "telegram handle normalised with @" \
  "$(q "SELECT telegram_handle FROM users WHERE email='newuser@test.io';")" "@newuser99"
check "free subscription auto-created" \
  "$(q "SELECT tier FROM subscriptions s JOIN users u ON u.id=s.user_id WHERE u.email='newuser@test.io';")" "free"

HASH=$(q "SELECT password_hash FROM users WHERE email='newuser@test.io';")
case "$HASH" in
  '$2y$'*) ok "password stored as a bcrypt hash";;
  *)       no "password not bcrypt-hashed (got '${HASH:0:12}...')";;
esac
absent "plaintext password never stored" "$HASH" "Str0ngPass!"

echo; echo "=== 7. Email enumeration is not possible ==="
TOKEN=$(get_csrf register.php)
DUP=$(reg "$TOKEN" "newuser@test.io" "Another1Pass!" "Another1Pass!")
contains "duplicate registration gives the same neutral response" "$DUP" "Check your email"
check "duplicate did not create a second row" \
  "$(q "SELECT COUNT(*) FROM users WHERE email='newuser@test.io';")" "1"
check "duplicate did not overwrite the original password" \
  "$(q "SELECT password_hash='$HASH' FROM users WHERE email='newuser@test.io';")" "1"

# The decisive test: in production the new-address and existing-address
# responses must be byte-for-byte identical, or the difference itself
# tells an attacker which addresses are registered.
echo "  (comparing responses byte-for-byte in production mode)"
sed -i 's/^APP_ENV=development/APP_ENV=production/' .env
rm -f "$JAR"; TOKEN=$(get_csrf register.php)
BODY_NEW=$(reg "$TOKEN" "enum-probe@test.io" "Str0ngPass!" "Str0ngPass!")
TOKEN=$(get_csrf register.php)
BODY_DUP=$(reg "$TOKEN" "enum-probe@test.io" "Str0ngPass!" "Str0ngPass!")
sed -i 's/^APP_ENV=production/APP_ENV=development/' .env
if [ "$BODY_NEW" = "$BODY_DUP" ]; then
  ok "new-address and existing-address responses are byte-identical"
else
  no "responses differ, leaking whether the address exists"
  diff <(printf '%s' "$BODY_NEW") <(printf '%s' "$BODY_DUP") | head -12
fi
check "only one row for the probed address" \
  "$(q "SELECT COUNT(*) FROM users WHERE email='enum-probe@test.io';")" "1"

echo; echo "=== 8. Unverified users cannot reach the dashboard ==="
rm -f "$JAR"; TOKEN=$(get_csrf login.php)
LOGIN=$(curl -s -o /dev/null -w '%{redirect_url}' -c "$JAR" -b "$JAR" -X POST "$BASE/login.php" \
        -d "csrf_token=$TOKEN" -d "email=newuser@test.io" -d "password=Str0ngPass!")
contains "unverified login is diverted to verify.php" "$LOGIN" "/verify.php"
contains "dashboard still blocked while unverified" "$(location_of dashboard.php)" "/verify.php"

echo; echo "=== 9. Verification ==="
VTOKEN=$(q "SELECT verify_token FROM users WHERE email='newuser@test.io';")
contains "verification link written to the dev mail log" "$(cat storage/mail.log 2>/dev/null)" "$VTOKEN"
V=$(curl -s -c "$JAR" -b "$JAR" "$BASE/verify.php?token=$VTOKEN")
contains "verify page confirms success" "$V" "Email confirmed"
check "user is now verified" "$(q "SELECT email_verified FROM users WHERE email='newuser@test.io';")" "1"
check "token cleared after use" \
  "$(q "SELECT verify_token IS NULL FROM users WHERE email='newuser@test.io';")" "1"
REPLAY=$(curl -s -c "$JAR" -b "$JAR" "$BASE/verify.php?token=$VTOKEN")
contains "used token cannot be replayed" "$REPLAY" "not valid"
BOGUS=$(curl -s "$BASE/verify.php?token=deadbeef")
contains "malformed token rejected" "$BOGUS" "not valid"

echo; echo "=== 10. Verified login and session ==="
rm -f "$JAR"; TOKEN=$(get_csrf login.php)
SID_BEFORE=$(grep -o 'oddssmart_session[[:space:]]*[A-Za-z0-9,-]*' "$JAR" | awk '{print $2}')
curl -s -o /dev/null -c "$JAR" -b "$JAR" -X POST "$BASE/login.php" \
  -d "csrf_token=$TOKEN" -d "email=newuser@test.io" -d "password=Str0ngPass!"
SID_AFTER=$(grep -o 'oddssmart_session[[:space:]]*[A-Za-z0-9,-]*' "$JAR" | awk '{print $2}')
[ -n "$SID_BEFORE" ] && [ "$SID_BEFORE" != "$SID_AFTER" ] \
  && ok "session id regenerated on login (fixation defence)" \
  || no "session id did not change on login ('$SID_BEFORE' -> '$SID_AFTER')"

check "dashboard now reachable" "$(status_of dashboard.php)" "200"
DASH=$(curl -s -c "$JAR" -b "$JAR" "$BASE/dashboard.php")
contains "dashboard renders the alert feed" "$DASH" "Live alerts"
contains "dashboard loads its polling script" "$DASH" "/assets/dashboard.js"
contains "session cookie is HttpOnly" \
  "$(curl -s -D - -o /dev/null "$BASE/login.php" | tr -d '\r')" "HttpOnly"

echo; echo "=== 11. Logout ==="
curl -s -o /dev/null -c "$JAR" -b "$JAR" "$BASE/logout.php"
check "dashboard blocked again after logout" "$(status_of dashboard.php)" "302"

echo; echo "=== 12. Wrong password and rate limiting ==="
q "DELETE FROM login_attempts;" >/dev/null
rm -f "$JAR"; TOKEN=$(get_csrf login.php)
W=$(curl -s -c "$JAR" -b "$JAR" -X POST "$BASE/login.php" \
    -d "csrf_token=$TOKEN" -d "email=newuser@test.io" -d "password=WrongPass1!")
contains "wrong password rejected" "$W" "Invalid email or password"
absent "error does not reveal which field was wrong" "$W" "password is incorrect"
check "failure recorded" "$(q "SELECT COUNT(*) FROM login_attempts WHERE email='newuser@test.io';")" "1"

for i in 2 3 4 5; do
  TOKEN=$(get_csrf login.php)
  curl -s -o /dev/null -c "$JAR" -b "$JAR" -X POST "$BASE/login.php" \
    -d "csrf_token=$TOKEN" -d "email=newuser@test.io" -d "password=WrongPass$i!"
done
check "5 failures recorded" "$(q "SELECT COUNT(*) FROM login_attempts WHERE email='newuser@test.io';")" "5"

TOKEN=$(get_csrf login.php)
LOCKED=$(curl -s -c "$JAR" -b "$JAR" -X POST "$BASE/login.php" \
         -d "csrf_token=$TOKEN" -d "email=newuser@test.io" -d "password=Str0ngPass!")
contains "account locked after 5 failures" "$LOCKED" "Too many failed attempts"
absent "correct password refused while locked" "$LOCKED" "Dashboard"

echo "  (ageing the failures past the 15-minute window)"
q "UPDATE login_attempts SET attempted_at = DATE_SUB(UTC_TIMESTAMP(), INTERVAL 16 MINUTE)
    WHERE email='newuser@test.io';" >/dev/null
rm -f "$JAR"; TOKEN=$(get_csrf login.php)
UNLOCK=$(curl -s -o /dev/null -w '%{redirect_url}' -c "$JAR" -b "$JAR" -X POST "$BASE/login.php" \
         -d "csrf_token=$TOKEN" -d "email=newuser@test.io" -d "password=Str0ngPass!")
contains "lockout lifts after the window expires" "$UNLOCK" "/dashboard.php"
check "successful login clears the failure history" \
  "$(q "SELECT COUNT(*) FROM login_attempts WHERE email='newuser@test.io';")" "0"

echo; echo "=== 12b. Lockout cannot be weaponised against a victim ==="
# A third party burning 5 attempts must not lock the real owner out.
q "DELETE FROM login_attempts;" >/dev/null
q "INSERT INTO login_attempts (email, ip_address, attempted_at) VALUES
     ('newuser@test.io','203.0.113.9',UTC_TIMESTAMP()),
     ('newuser@test.io','203.0.113.9',UTC_TIMESTAMP()),
     ('newuser@test.io','203.0.113.9',UTC_TIMESTAMP()),
     ('newuser@test.io','203.0.113.9',UTC_TIMESTAMP()),
     ('newuser@test.io','203.0.113.9',UTC_TIMESTAMP());" >/dev/null
check "attacker's 5 failures are on record" \
  "$(q "SELECT COUNT(*) FROM login_attempts WHERE email='newuser@test.io';")" "5"
rm -f "$JAR"; TOKEN=$(get_csrf login.php)
VICTIM=$(curl -s -o /dev/null -w '%{redirect_url}' -c "$JAR" -b "$JAR" -X POST "$BASE/login.php" \
         -d "csrf_token=$TOKEN" -d "email=newuser@test.io" -d "password=Str0ngPass!")
contains "victim can still log in from their own address" "$VICTIM" "/dashboard.php"
q "DELETE FROM login_attempts;" >/dev/null

echo; echo "=== 12c. Distributed-guessing backstop still trips ==="
q "INSERT INTO login_attempts (email, ip_address, attempted_at)
   SELECT 'newuser@test.io', CONCAT('198.51.100.', seq), UTC_TIMESTAMP()
     FROM (SELECT 1 seq UNION SELECT 2 UNION SELECT 3 UNION SELECT 4 UNION SELECT 5
           UNION SELECT 6 UNION SELECT 7 UNION SELECT 8 UNION SELECT 9 UNION SELECT 10) a
     CROSS JOIN (SELECT 1 UNION SELECT 2 UNION SELECT 3 UNION SELECT 4 UNION SELECT 5) b;" >/dev/null
check "50 failures spread across 10 addresses" \
  "$(q "SELECT COUNT(*) FROM login_attempts WHERE email='newuser@test.io';")" "50"
rm -f "$JAR"; TOKEN=$(get_csrf login.php)
BACKSTOP=$(curl -s -c "$JAR" -b "$JAR" -X POST "$BASE/login.php" \
           -d "csrf_token=$TOKEN" -d "email=newuser@test.io" -d "password=Str0ngPass!")
contains "global backstop locks the account after 50 spread failures" "$BACKSTOP" "Too many failed attempts"
q "DELETE FROM login_attempts;" >/dev/null

echo; echo "=== 12d. Open redirect via ?next= ==="
login_next(){
  rm -f "$JAR"; local T; T=$(get_csrf login.php)
  curl -s -o /dev/null -w '%{redirect_url}' -c "$JAR" -b "$JAR" -X POST "$BASE/login.php" \
    --data-urlencode "csrf_token=$T" --data-urlencode "email=newuser@test.io" \
    --data-urlencode "password=Str0ngPass!" --data-urlencode "next=$1"
  curl -s -o /dev/null -c "$JAR" -b "$JAR" "$BASE/logout.php"
}
for payload in '/\evil.com' '//evil.com' 'https://evil.com' '/\t/evil.com' '/etc/passwd'; do
  R=$(login_next "$payload")
  case "$R" in
    *evil.com*|*passwd*) no "next='$payload' escaped to an external origin ($R)";;
    *)                   ok "next='$payload' forced back to a local page";;
  esac
done
R=$(login_next '/account.php')
contains "a legitimate next= is still honoured" "$R" "/account.php"

echo; echo "=== 12e. Verification resend is throttled ==="
rm -f "$JAR"; TOKEN=$(get_csrf register.php)
reg "$TOKEN" "resend@test.io" "Str0ngPass!" "Str0ngPass!" >/dev/null
rm -f "$JAR"; TOKEN=$(get_csrf login.php)
curl -s -o /dev/null -c "$JAR" -b "$JAR" -X POST "$BASE/login.php" \
  -d "csrf_token=$TOKEN" -d "email=resend@test.io" -d "password=Str0ngPass!"
resend(){ local T; T=$(curl -s -c "$JAR" -b "$JAR" "$BASE/verify.php?pending=1" | csrf_from);
          curl -s -c "$JAR" -b "$JAR" -X POST "$BASE/verify.php" \
            -d "csrf_token=$T" -d "action=resend"; }
age_cooldown(){ q "UPDATE users SET verify_sent_at = DATE_SUB(UTC_TIMESTAMP(), INTERVAL 120 SECOND)
                    WHERE email='resend@test.io';" >/dev/null; }

# Registration already sent one email and started the clock, so a resend
# fired straight away is correctly refused.
R1=$(resend)
contains "resend right after signup is held by the cooldown" "$R1" "Please wait"
check "count still 1 after the blocked attempt" \
  "$(q "SELECT verify_send_count FROM users WHERE email='resend@test.io';")" "1"

age_cooldown
R2=$(resend)
contains "resend goes out once the cooldown lapses" "$R2" "on its way"
check "count incremented to 2" \
  "$(q "SELECT verify_send_count FROM users WHERE email='resend@test.io';")" "2"

R3=$(resend)
contains "an immediate repeat is blocked again" "$R3" "Please wait"

# Walk up to the hourly cap of 5.
for _ in 3 4 5; do age_cooldown; resend >/dev/null; done
check "count reached the hourly cap" \
  "$(q "SELECT verify_send_count FROM users WHERE email='resend@test.io';")" "5"

age_cooldown
CAPPED=$(resend)
contains "hourly cap blocks the next send" "$CAPPED" "Try again in an hour"
check "count did not climb past the cap" \
  "$(q "SELECT verify_send_count FROM users WHERE email='resend@test.io';")" "5"

# A fresh hour resets the allowance.
q "UPDATE users SET verify_sent_at = DATE_SUB(UTC_TIMESTAMP(), INTERVAL 2 HOUR)
    WHERE email='resend@test.io';" >/dev/null
FRESH=$(resend)
contains "allowance resets after an hour" "$FRESH" "on its way"
check "count restarts at 1" \
  "$(q "SELECT verify_send_count FROM users WHERE email='resend@test.io';")" "1"

echo; echo "=== 12f. Registration timing does not leak account existence ==="
sed -i 's/^APP_ENV=development/APP_ENV=production/' .env
time_reg(){
  rm -f "$JAR"; local T; T=$(get_csrf register.php)
  local start end
  start=$(date +%s%N)
  reg "$T" "$1" "Str0ngPass!" "Str0ngPass!" >/dev/null
  end=$(date +%s%N)
  echo $(( (end - start) / 1000000 ))
}
time_reg "timing-warm@test.io" >/dev/null          # warm caches
NEW_MS=0; DUP_MS=0
for i in 1 2 3; do
  NEW_MS=$(( NEW_MS + $(time_reg "timing-new-$i@test.io") ))
  DUP_MS=$(( DUP_MS + $(time_reg "timing-warm@test.io") ))
done
NEW_MS=$(( NEW_MS / 3 )); DUP_MS=$(( DUP_MS / 3 ))
sed -i 's/^APP_ENV=production/APP_ENV=development/' .env
DIFF=$(( NEW_MS > DUP_MS ? NEW_MS - DUP_MS : DUP_MS - NEW_MS ))
echo "  (new address ${NEW_MS}ms vs existing ${DUP_MS}ms, difference ${DIFF}ms)"
if [ "$DIFF" -lt 100 ]; then
  ok "response time does not distinguish new from existing (<100ms apart)"
else
  no "timing gap of ${DIFF}ms still distinguishes new from existing addresses"
fi
# Confirm the duplicate path really does warn the owner. Checked in
# development, where send_mail() writes to storage/mail.log instead of
# handing off to the MTA.
BEFORE=$(grep -c 'You already have an OddsSmart account' storage/mail.log 2>/dev/null || echo 0)
rm -f "$JAR"; TOKEN=$(get_csrf register.php)
reg "$TOKEN" "timing-warm@test.io" "Str0ngPass!" "Str0ngPass!" >/dev/null
AFTER=$(grep -c 'You already have an OddsSmart account' storage/mail.log 2>/dev/null || echo 0)
check "duplicate registration warns the real owner" "$(( AFTER - BEFORE ))" "1"
# In the log the To: line precedes the Subject: line, so look backwards.
check "the warning went to the address that owns the account" \
  "$(grep -B1 'Subject: You already have an OddsSmart account' storage/mail.log \
     | grep -c '^To: timing-warm@test.io$')" "1"

echo; echo "=== 13. SQL injection attempts ==="
rm -f "$JAR"; TOKEN=$(get_csrf login.php)
INJ=$(curl -s -c "$JAR" -b "$JAR" -X POST "$BASE/login.php" \
      --data-urlencode "csrf_token=$TOKEN" \
      --data-urlencode "email=' OR '1'='1" \
      --data-urlencode "password=' OR '1'='1")
contains "classic OR-1=1 login bypass fails" "$INJ" "Invalid email or password"
USERS_BEFORE=$(q "SELECT COUNT(*) FROM users;")
curl -s -o /dev/null "$BASE/verify.php?token=x%27%3B%20DROP%20TABLE%20users%3B%20--"
check "users table survives a DROP attempt" "$(q "SELECT COUNT(*) FROM users;")" "$USERS_BEFORE"

echo; echo "=== 14. XSS is escaped on output ==="
rm -f "$JAR"; TOKEN=$(get_csrf register.php)
X=$(curl -s -c "$JAR" -b "$JAR" -X POST "$BASE/register.php" \
    --data-urlencode "csrf_token=$TOKEN" \
    --data-urlencode "email=<script>alert(1)</script>@x.io" \
    --data-urlencode "password=Str0ngPass!" --data-urlencode "password_confirm=Str0ngPass!")
absent "script tag not reflected raw" "$X" "<script>alert(1)</script>"
contains "script tag HTML-escaped instead" "$X" "&lt;script&gt;"

echo; echo "=========================================="
echo "  PASSED: $PASS    FAILED: $FAIL"
echo "=========================================="
[ "$FAIL" -eq 0 ]
