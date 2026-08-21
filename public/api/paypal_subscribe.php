<?php
/**
 * POST /api/paypal_subscribe.php — called when the browser returns from
 * PayPal checkout (spec section 8).
 *
 * The webhook is what really grants a tier. This endpoint exists so the
 * user is not left staring at a stale page while that arrives: it reads
 * the subscription back from PayPal and, if PayPal says it is active,
 * applies the same transition the webhook would.
 *
 * Nothing the browser sends is trusted beyond the subscription id, and
 * even that is only used to ask PayPal what it actually is.
 */
declare(strict_types=1);

require_once __DIR__ . '/../includes/config.php';
require_once __DIR__ . '/../includes/db.php';
require_once __DIR__ . '/../includes/session.php';
require_once __DIR__ . '/../includes/tiers.php';
require_once __DIR__ . '/../includes/paypal.php';
require_once __DIR__ . '/../includes/subscriptions.php';

header('Content-Type: application/json; charset=utf-8');
header('Cache-Control: no-store');

function sub_out(array $payload, int $status = 200): never
{
    http_response_code($status);
    echo json_encode($payload, JSON_UNESCAPED_SLASHES | JSON_HEX_TAG | JSON_HEX_AMP);
    exit;
}

if (($_SERVER['REQUEST_METHOD'] ?? '') !== 'POST') {
    header('Allow: POST');
    sub_out(['ok' => false, 'error' => 'method_not_allowed'], 405);
}
if (!is_logged_in()) {
    sub_out(['ok' => false, 'error' => 'not_authenticated'], 401);
}

$user = current_user();
if ($user === null || (int) $user['email_verified'] !== 1) {
    sub_out(['ok' => false, 'error' => 'not_authenticated'], 401);
}

// State-changing, so it carries a CSRF token (spec section 7).
$body = json_decode((string) file_get_contents('php://input'), true);
$body = is_array($body) ? $body : $_POST;
if (!csrf_valid($body['csrf_token'] ?? null)) {
    sub_out(['ok' => false, 'error' => 'csrf_failed'], 403);
}

$subscriptionId = trim((string) ($body['subscription_id'] ?? ''));
// PayPal subscription ids look like I-BW452GLLEP1G. Reject anything else
// before it reaches an API call.
if ($subscriptionId === '' || preg_match('/^[A-Za-z0-9\-]{6,64}$/', $subscriptionId) !== 1) {
    sub_out(['ok' => false, 'error' => 'bad_subscription_id'], 400);
}

$live = paypal_get_subscription($subscriptionId);
if ($live === null) {
    // Could not confirm. The webhook will still settle this, so this is
    // not an error the user needs to act on.
    sub_out([
        'ok'      => true,
        'settled' => false,
        'message' => 'Payment received. Your plan will activate shortly.',
    ]);
}

$tier = paypal_tier_for_plan((string) ($live['plan_id'] ?? ''));
if ($tier === null) {
    error_log('OddsSmart: checkout returned an unknown plan: ' . (string) ($live['plan_id'] ?? ''));
    sub_out(['ok' => false, 'error' => 'unknown_plan'], 400);
}

// The subscription must belong to the person asking. custom_id is set at
// checkout; without this check anyone could claim someone else's id.
$ownerId = (int) ($live['custom_id'] ?? 0);
if ($ownerId !== 0 && $ownerId !== (int) $user['id']) {
    error_log(sprintf(
        'OddsSmart: user %d tried to claim subscription %s belonging to user %d',
        (int) $user['id'], $subscriptionId, $ownerId
    ));
    sub_out(['ok' => false, 'error' => 'not_your_subscription'], 403);
}
$existing = subscription_by_paypal_id($subscriptionId);
if ($existing !== null && (int) $existing['user_id'] !== (int) $user['id']) {
    sub_out(['ok' => false, 'error' => 'not_your_subscription'], 403);
}

$status = strtoupper((string) ($live['status'] ?? ''));
if ($status !== 'ACTIVE') {
    sub_out([
        'ok'      => true,
        'settled' => false,
        'message' => 'PayPal is still processing this subscription. It will activate shortly.',
    ]);
}

$periodEnd = paypal_datetime($live['billing_info']['next_billing_time'] ?? null);

ensure_free_subscription((int) $user['id']);
activate_subscription((int) $user['id'], $tier, $subscriptionId, $periodEnd);

// Retire an earlier paid plan, and ask PayPal to stop billing it. Doing
// this here rather than in the webhook keeps it tied to a deliberate user
// action, and stops the customer paying for two plans at once.
foreach (other_active_paid_subscriptions((int) $user['id'], $subscriptionId) as $old) {
    $oldPaypalId = (string) ($old['paypal_subscription_id'] ?? '');
    if ($oldPaypalId !== '') {
        paypal_cancel_subscription($oldPaypalId, 'Replaced by a new OddsSmart plan');
    }
    db_query("UPDATE subscriptions SET status = 'expired' WHERE id = ?", [$old['id']]);
}

sub_out([
    'ok'      => true,
    'settled' => true,
    'tier'    => $tier,
    'message' => 'Your ' . tier_label($tier) . ' plan is active.',
]);
