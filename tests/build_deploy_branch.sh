#!/usr/bin/env bash
# Build the branch Hostinger deploys from.
#
# Hostinger's Git integration clones the repository ROOT into the target
# directory. This repo keeps the website under public/, alongside the
# poller, the tests and the SQL — none of which belong in public_html.
# Pointing Hostinger at the main branch would produce
# public_html/public/index.php and a site that 404s everywhere.
#
# So this produces a "deploy" branch whose root IS public/: index.php sits
# at the top, and nothing else ships. Hostinger then clones it straight
# into public_html with the right shape.
#
# git subtree split is used rather than copying files, so the deploy
# branch keeps the history of the files it contains.
#
#   tests/build_deploy_branch.sh          build or refresh it
#   tests/build_deploy_branch.sh --push   and push it
set -euo pipefail
cd "$(dirname "$0")/.."

SOURCE_BRANCH="$(git rev-parse --abbrev-ref HEAD)"
DEPLOY_BRANCH="deploy"

if [ -n "$(git status --porcelain)" ]; then
    echo "Working tree is dirty. Commit or stash first."
    exit 1
fi

echo "Building '$DEPLOY_BRANCH' from public/ on '$SOURCE_BRANCH' ..."
git branch -D "$DEPLOY_BRANCH" >/dev/null 2>&1 || true
git subtree split --prefix=public -b "$DEPLOY_BRANCH" >/dev/null

echo
echo "Contents of $DEPLOY_BRANCH (this is what lands in public_html):"
git ls-tree -r --name-only "$DEPLOY_BRANCH" | sed 's/^/  /'

# The whole point is that index.php is at the root.
if ! git ls-tree --name-only "$DEPLOY_BRANCH" | grep -qx "index.php"; then
    echo
    echo "ERROR: index.php is not at the root of $DEPLOY_BRANCH."
    exit 1
fi

# Nothing server-side should ever ship to a web root.
for unwanted in poller tests sql BUILD_SPEC.md DEPLOYMENT.md README.md .env; do
    if git ls-tree -r --name-only "$DEPLOY_BRANCH" | grep -qx "$unwanted"; then
        echo
        echo "ERROR: $unwanted is in $DEPLOY_BRANCH and must not be."
        exit 1
    fi
done

echo
echo "Checks passed: index.php at the root, no server-side files included."

if [ "${1:-}" = "--push" ]; then
    echo
    echo "Pushing ..."
    git push -f origin "$DEPLOY_BRANCH"
    echo "Pushed. Point Hostinger at the '$DEPLOY_BRANCH' branch."
else
    echo
    echo "To publish it:"
    echo "  git push -f origin $DEPLOY_BRANCH"
fi
