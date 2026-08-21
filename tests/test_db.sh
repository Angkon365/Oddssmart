#!/usr/bin/env bash
# Verification suite for build order step 1 (database).
# Usage: tests/test_db.sh [dbname]
set -u
DB="${1:-oddssmart_test}"
PASS=0; FAIL=0
ok(){ echo "  PASS: $1"; PASS=$((PASS+1)); }
no(){ echo "  FAIL: $1"; FAIL=$((FAIL+1)); }
q(){ mysql -N -B "$DB" -e "$1" 2>&1; }
check(){ [ "$2" = "$3" ] && ok "$1" || no "$1 (expected '$3', got '$2')"; }

echo "=== Rebuilding $DB from sql/schema.sql + sql/seed.sql ==="
mysql -e "DROP DATABASE IF EXISTS $DB; CREATE DATABASE $DB CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;" || exit 1
mysql "$DB" < sql/schema.sql || { echo "schema import FAILED"; exit 1; }
mysql "$DB" < sql/seed.sql   || { echo "seed import FAILED";   exit 1; }

echo; echo "=== 1. Tables exist ==="
for t in users subscriptions matches alerts user_alert_views; do
  check "table $t exists" "$(q "SHOW TABLES LIKE '$t';")" "$t"
done

echo; echo "=== 2. Seed row counts ==="
check "1 test user"      "$(q 'SELECT COUNT(*) FROM users;')"            "1"
check "1 subscription"   "$(q 'SELECT COUNT(*) FROM subscriptions;')"    "1"
check "4 matches"        "$(q 'SELECT COUNT(*) FROM matches;')"          "4"
check "5 alerts"         "$(q 'SELECT COUNT(*) FROM alerts;')"           "5"
check "1 alert view"     "$(q 'SELECT COUNT(*) FROM user_alert_views;')" "1"

echo; echo "=== 3. Column defaults ==="
check "sport defaults to football on matches" \
  "$(q "INSERT INTO matches (external_id,home_team,away_team) VALUES ('def-test','A','B');
        SELECT sport FROM matches WHERE external_id='def-test';")" "football"
check "sport defaults to football on alerts" \
  "$(q "INSERT INTO alerts (alert_type,home_team,away_team) VALUES ('t','A','B');
        SELECT sport FROM alerts WHERE alert_type='t';")" "football"
check "alerts.tier_required defaults to starter" \
  "$(q "SELECT tier_required FROM alerts WHERE alert_type='t';")" "starter"
check "subscriptions.tier defaults to free" \
  "$(q "INSERT INTO users (email,password_hash) VALUES ('def@x.io','h');
        INSERT INTO subscriptions (user_id) VALUES (LAST_INSERT_ID());
        SELECT tier FROM subscriptions WHERE user_id=(SELECT id FROM users WHERE email='def@x.io');")" "free"
check "users.email_verified defaults to 0" \
  "$(q "SELECT email_verified FROM users WHERE email='def@x.io';")" "0"

echo; echo "=== 4. Constraints reject bad data ==="
check "duplicate email rejected" \
  "$(q "INSERT INTO users (email,password_hash) VALUES ('test@oddssmart.local','x');" | grep -c 'Duplicate entry')" "1"
check "duplicate (sport,external_id) rejected" \
  "$(q "INSERT INTO matches (sport,external_id,home_team) VALUES ('football','sofa-11405123','X');" | grep -c 'Duplicate entry')" "1"
check "same external_id allowed for a different sport (cricket-ready)" \
  "$(q "INSERT INTO matches (sport,external_id,home_team) VALUES ('cricket','sofa-11405123','X');
        SELECT COUNT(*) FROM matches WHERE external_id='sofa-11405123';")" "2"
check "invalid tier enum rejected" \
  "$(q "INSERT INTO subscriptions (user_id,tier) VALUES (1,'platinum');" | grep -ci 'incorrect\|truncated\|invalid')" "1"
check "orphan subscription rejected (FK)" \
  "$(q "INSERT INTO subscriptions (user_id) VALUES (99999);" | grep -c 'foreign key')" "1"
check "NULL email rejected" \
  "$(q "INSERT INTO users (email,password_hash) VALUES (NULL,'x');" | grep -c 'cannot be null')" "1"

echo; echo "=== 5. Referential actions ==="
q "INSERT INTO users (id,email,password_hash) VALUES (900,'cascade@x.io','h');
   INSERT INTO subscriptions (user_id,tier) VALUES (900,'pro');
   DELETE FROM users WHERE id=900;" >/dev/null
check "ON DELETE CASCADE removes subscription with user" \
  "$(q 'SELECT COUNT(*) FROM subscriptions WHERE user_id=900;')" "0"
q "DELETE FROM matches WHERE id=1;" >/dev/null
check "ON DELETE SET NULL keeps alert, nulls match_id" \
  "$(q "SELECT COUNT(*) FROM alerts WHERE match_id IS NULL AND home_team='Brighton';")" "2"
check "deleting a user cascades away its alert views" \
  "$(q "INSERT INTO users (id,email,password_hash) VALUES (901,'uav@x.io','h');
        INSERT INTO user_alert_views (user_id,alert_id) VALUES (901,2);
        DELETE FROM users WHERE id=901;
        SELECT COUNT(*) FROM user_alert_views WHERE user_id=901;")" "0"
# Uses a throwaway alert so the seeded fixture counts stay intact for section 6.
check "deleting an alert cascades away its alert views" \
  "$(q "INSERT INTO alerts (id,alert_type,home_team,away_team) VALUES (902,'throwaway','A','B');
        INSERT INTO user_alert_views (user_id,alert_id) VALUES (1,902);
        DELETE FROM alerts WHERE id=902;
        SELECT COUNT(*) FROM user_alert_views WHERE alert_id=902;")" "0"
check "alert view referencing a missing alert is rejected" \
  "$(q "INSERT INTO user_alert_views (user_id,alert_id) VALUES (1,99999);" | grep -c 'foreign key')" "1"

echo; echo "=== 5b. matches.updated_at self-maintains on UPDATE ==="
q "UPDATE matches SET updated_at='2020-01-01 00:00:00' WHERE external_id='sofa-11405871';" >/dev/null
check "stale timestamp planted" \
  "$(q "SELECT YEAR(updated_at) FROM matches WHERE external_id='sofa-11405871';")" "2020"
q "UPDATE matches SET minute=minute+1 WHERE external_id='sofa-11405871';" >/dev/null
check "UPDATE refreshes updated_at without touching the column" \
  "$(q "SELECT updated_at > '2021-01-01' FROM matches WHERE external_id='sofa-11405871';")" "1"

echo; echo "=== 6. Queries the app will actually run ==="
check "pro user resolves to tier 'pro'" \
  "$(q "SELECT s.tier FROM users u JOIN subscriptions s ON s.user_id=u.id
        WHERE u.email='test@oddssmart.local' AND s.status='active';")" "pro"
check "recent-alerts feed returns newest first" \
  "$(q "SELECT home_team FROM alerts WHERE alert_type='red_card_drop' ORDER BY fired_at DESC LIMIT 1;")" "Brighton"
check "free tier: 3 alerts older than 10 min" \
  "$(q "SELECT COUNT(*) FROM (SELECT id FROM alerts WHERE alert_type='red_card_drop'
        AND fired_at <= DATE_SUB(UTC_TIMESTAMP(), INTERVAL 10 MINUTE)
        ORDER BY fired_at DESC LIMIT 3) t;")" "3"
check "unseen-alert count for test user" \
  "$(q "SELECT COUNT(*) FROM alerts a WHERE a.alert_type='red_card_drop'
        AND NOT EXISTS (SELECT 1 FROM user_alert_views v WHERE v.user_id=1 AND v.alert_id=a.id);")" "4"
check "sport filter isolates football" \
  "$(q "SELECT COUNT(*) FROM alerts WHERE sport='football' AND alert_type='red_card_drop';")" "5"

echo; echo "=== 7. Indexes present ==="
check "idx_alerts_fired_at" "$(q "SHOW INDEX FROM alerts WHERE Key_name='idx_alerts_fired_at';" | wc -l)" "1"
check "uniq_event on matches" "$(q "SHOW INDEX FROM matches WHERE Key_name='uniq_event';" | wc -l)" "2"

echo; echo "=== 8. utf8mb4 handles non-ASCII team names ==="
check "accented/CJK team name round-trips" \
  "$(q "INSERT INTO matches (external_id,home_team,away_team) VALUES ('utf-1','Beşiktaş','Bayern München');
        SELECT home_team FROM matches WHERE external_id='utf-1';")" "Beşiktaş"

echo; echo "=== 9. Seed is re-runnable (idempotent) ==="
mysql "$DB" < sql/seed.sql 2>&1 | grep -v '^$' | head -3
check "re-import still yields exactly 5 alerts" "$(q 'SELECT COUNT(*) FROM alerts;')" "5"
check "re-import still yields exactly 1 user"   "$(q 'SELECT COUNT(*) FROM users;')"  "1"

echo; echo "=========================================="
echo "  PASSED: $PASS    FAILED: $FAIL"
echo "=========================================="
[ "$FAIL" -eq 0 ]
