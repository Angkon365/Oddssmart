#!/usr/bin/env bash
# Spin up a local MySQL/MariaDB copy of the OddsSmart database for development.
# Mirrors what you will do on Hostinger, minus the control-panel clicks.
#
#   tests/setup_local_db.sh [dbname] [dbuser] [dbpass]
set -euo pipefail
DB="${1:-oddssmart}"; USER="${2:-oddssmart}"; PASS="${3:-devpass}"
cd "$(dirname "$0")/.."

mysql -e "DROP DATABASE IF EXISTS \`$DB\`;
          CREATE DATABASE \`$DB\` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;"
for host in localhost 127.0.0.1; do
  mysql -e "CREATE USER IF NOT EXISTS '$USER'@'$host' IDENTIFIED BY '$PASS';
            GRANT ALL PRIVILEGES ON \`$DB\`.* TO '$USER'@'$host';"
done
mysql -e "FLUSH PRIVILEGES;"
mysql "$DB" < sql/schema.sql
mysql "$DB" < sql/seed.sql
echo "Database '$DB' ready (user '$USER')."
echo "Test login: test@oddssmart.local / TestPass123!"
