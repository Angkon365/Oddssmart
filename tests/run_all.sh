#!/usr/bin/env bash
# Every suite, in build order. Exits non-zero if any of them fail.
#
#   tests/run_all.sh
set -u
cd "$(dirname "$0")/.."
FAILED=0

run(){ echo; echo "########## $1 ##########"; shift; "$@" || FAILED=1; }

run "DATABASE (step 1)"  ./tests/test_db.sh oddshawk_test
run "AUTH (step 2)"      ./tests/test_auth.sh
run "DASHBOARD (step 4)" ./tests/test_dashboard.sh
run "TIERS (step 5)"     ./tests/test_tiers.sh
run "PAYPAL (step 6)"    ./tests/test_paypal.sh

echo
if [ "$FAILED" -eq 0 ]; then echo "ALL SUITES PASSED"; else echo "SOME SUITES FAILED"; fi
echo "Browser coverage of the polling loop is separate and needs playwright-core:"
echo "  node tests/browser_dashboard.js"
exit "$FAILED"
