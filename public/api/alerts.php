<?php
/**
 * GET /api/alerts.php — the dashboard's polling endpoint (spec section 6).
 *
 * Returns the alerts the caller's tier entitles them to, newest first,
 * as JSON. Free tiers get the last 3 on a 10-minute delay; Starter and
 * Pro get the live feed.
 */
declare(strict_types=1);

require_once __DIR__ . '/../includes/config.php';
require_once __DIR__ . '/../includes/db.php';
require_once __DIR__ . '/../includes/session.php';
require_once __DIR__ . '/../includes/alerts.php';

header('Content-Type: application/json; charset=utf-8');
header('Cache-Control: no-store, no-cache, must-revalidate');
header('X-Content-Type-Options: nosniff');

/** Emit a JSON response and stop. */
function json_out(array $payload, int $status = 200): never
{
    http_response_code($status);
    // HEX_TAG/AMP/APOS/QUOT escape < > & ' " into \uXXXX. Not needed for a
    // fetch() that JSON.parses the body, but it means this response stays
    // inert even if it is ever embedded in a page or served with the wrong
    // content type.
    echo json_encode(
        $payload,
        JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE
            | JSON_HEX_TAG | JSON_HEX_AMP | JSON_HEX_APOS | JSON_HEX_QUOT
    );
    exit;
}

// Reads only. Anything that changes state would need a CSRF token.
if (($_SERVER['REQUEST_METHOD'] ?? 'GET') !== 'GET') {
    header('Allow: GET');
    json_out(['ok' => false, 'error' => 'method_not_allowed'], 405);
}

// The guards used by the pages redirect to a login screen, which is no use
// to a fetch(). Answer with JSON the dashboard's JavaScript can act on.
if (!is_logged_in()) {
    json_out(['ok' => false, 'error' => 'not_authenticated'], 401);
}

$user = current_user();
if ($user === null) {
    json_out(['ok' => false, 'error' => 'not_authenticated'], 401);
}
if ((int) $user['email_verified'] !== 1) {
    json_out(['ok' => false, 'error' => 'email_not_verified'], 403);
}

$tier  = current_tier();
$rules = tier_rules($tier);

// Optional ?sport= filter, so the same endpoint serves cricket later.
$sport = null;
if (isset($_GET['sport'])) {
    $candidate = trim((string) $_GET['sport']);
    // Validated rather than passed through, even though it is bound.
    if ($candidate !== '' && preg_match('/^[a-z_]{1,20}$/', $candidate) === 1) {
        $sport = $candidate;
    }
}

$alerts = fetch_alerts_for_user((int) $user['id'], $tier, $sport);

// Everything the caller is being shown counts as seen from here on, so the
// next poll can flag only what has genuinely arrived since.
mark_alerts_seen((int) $user['id'], array_column($alerts, 'id'));

// Decorate for display so the browser does no formatting logic of its own.
foreach ($alerts as &$alert) {
    $alert['age_label']  = relative_time($alert['age_seconds']);
    $alert['odds_delta'] = odds_delta($alert['odds_before'], $alert['odds_after']);
}
unset($alert);

json_out([
    'ok'             => true,
    'tier'           => $tier,
    'delayed'        => $rules['delay_minutes'] > 0,
    'delay_minutes'  => $rules['delay_minutes'],
    'limit'          => $rules['limit'],
    'count'          => count($alerts),
    'hidden_count'   => hidden_alert_count((int) $user['id'], $tier, $sport),
    'server_time'    => gmdate('Y-m-d\TH:i:s\Z'),
    'alerts'         => $alerts,
]);
