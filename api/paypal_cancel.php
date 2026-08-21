<?php
/**
 * POST /api/paypal_cancel.php — cancel the caller's subscription.
 *
 * Cancelling stops the renewal. It does not claw back the remainder of a
 * period the customer has already paid for, so the tier keeps working
 * until current_period_end.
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

function cancel_out(array $payload, int $status = 200): never
{
    http_response_code($status);
    echo json_encode($payload, JSON_UNESCAPED_SLASHES | JSON_HEX_TAG | JSON_HEX_AMP);
    exit;
}

if (($_SERVER['REQUEST_METHOD'] ?? '') !== 'POST') {
    header('Allow: POST');
    cancel_out(['ok' => false, 'error' => 'method_not_allowed'], 405);
}
if (!is_logged_in()) {
    cancel_out(['ok' => false, 'error' => 'not_authenticated'], 401);
}
$user = current_user();
if ($user === null || (int) $user['email_verified'] !== 1) {
    cancel_out(['ok' => false, 'error' => 'not_authenticated'], 401);
}

$body = json_decode((string) file_get_contents('php://input'), true);
$body = is_array($body) ? $body : $_POST;
if (!csrf_valid($body['csrf_token'] ?? null)) {
    cancel_out(['ok' => false, 'error' => 'csrf_failed'], 403);
}

// Only ever cancels the caller's own subscription — the id is looked up
// from their account, never taken from the request.
$sub = last_paid_subscription((int) $user['id']);
if ($sub === null || (int) $sub['is_current'] !== 1) {
    cancel_out(['ok' => false, 'error' => 'no_active_subscription'], 400);
}

$paypalId = (string) ($sub['paypal_subscription_id'] ?? '');
if ($paypalId !== '' && !paypal_cancel_subscription($paypalId, 'Cancelled from the OddsSmart account page')) {
    error_log('OddsSmart: PayPal refused to cancel subscription ' . $paypalId);
    cancel_out([
        'ok'    => false,
        'error' => 'paypal_refused',
        'message' => 'We could not reach PayPal to cancel. Please try again shortly.',
    ], 502);
}

db_query("UPDATE subscriptions SET status = 'cancelled' WHERE id = ?", [$sub['id']]);

$until = $sub['current_period_end'] !== null
    ? date('j M Y', strtotime((string) $sub['current_period_end']))
    : null;

cancel_out([
    'ok'      => true,
    'until'   => $until,
    'message' => $until !== null
        ? 'Cancelled. Your ' . tier_label((string) $sub['tier']) . ' access continues until ' . $until . '.'
        : 'Your subscription has been cancelled.',
]);
