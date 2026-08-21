#!/usr/bin/env bash
# Build the archive that goes onto Hostinger.
#
# Produces build/oddssmart-deploy.tar.gz containing:
#   public_html/   -> the CONTENTS of public/, ready to extract into public_html
#   sql/           -> the schema to import (seed data deliberately excluded)
#   .env.example   -> to copy above public_html and fill in
#
#   tests/make_deploy_package.sh
set -euo pipefail
cd "$(dirname "$0")/.."

OUT="build"
STAGE="$OUT/stage"
rm -rf "$STAGE"
mkdir -p "$STAGE/public_html" "$STAGE/sql"

# The website itself. public/ contents go at the top of public_html.
cp -R public/. "$STAGE/public_html/"

# Schema only. seed.sql creates a test account whose password is in the
# repository, so it must never reach a live site.
cp sql/schema.sql "$STAGE/sql/"

cp .env.example "$STAGE/"
cp DEPLOYMENT.md "$STAGE/"

# Anything that should not be served.
find "$STAGE/public_html" -name '.DS_Store' -delete
rm -rf "$STAGE/public_html/storage"

cat > "$STAGE/READ_ME_FIRST.txt" <<'TXT'
OddsSmart deployment package
===========================

WHERE THINGS GO

  public_html/   ->  the CONTENTS of this folder go into your public_html.
                     public_html/index.php must exist afterwards. If you end
                     up with public_html/public_html/index.php, everything
                     will 404.

  .env.example   ->  copy to ".env" ONE LEVEL ABOVE public_html, then fill
                     it in. Never place it inside public_html: it holds your
                     database password and would be downloadable.

  sql/schema.sql ->  import through phpMyAdmin. Seven tables should result.

DO NOT import sql/seed.sql. It is not in this package on purpose — it
creates a test account whose password is published in the repository.

AFTER UPLOADING

  1. Set SETUP_TOKEN=something-long-and-random in .env
  2. Visit  https://yourdomain.com/setup-check.php?token=THAT_TOKEN
  3. Fix anything it reports as FAIL
  4. Register a real account and confirm the email arrives
  5. DELETE setup-check.php

Full instructions are in DEPLOYMENT.md.
TXT

mkdir -p "$OUT"
tar -czf "$OUT/oddssmart-deploy.tar.gz" -C "$STAGE" .
rm -rf "$STAGE"

echo "Built $OUT/oddssmart-deploy.tar.gz"
echo "  $(tar -tzf "$OUT/oddssmart-deploy.tar.gz" | wc -l | tr -d ' ') entries, $(du -h "$OUT/oddssmart-deploy.tar.gz" | cut -f1)"
