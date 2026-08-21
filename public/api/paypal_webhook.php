<?php
/**
 * POST /api/paypal_webhook.php — PayPal subscription events (spec section 8).
 *
 * This is the authoritative path for subscription state. The browser can
 * tell us a checkout finished, but only PayPal can tell us money moved,
 * so the tier a user gets is decided here.
 *
 * Unauthenticated by necessity — PayPal has no session. The signature is
 * what authenticates it, and verification fails closed.
 */
declare(strict_types=1);

require_once __DIR__ . '/../includes/config.php';
require_once __DIR__ . '/../includes/db.php';
require_once __DIR__ . '/../includes/tiers.php';
require_once __DIR__ . '/../includes/paypal.php';
require_once __DIR__ . '/../includes/subscriptions.php';

header('Content-Type: application/json; charset=utf-8');
header('Cache-Control: no-store');

/**
 * Answer and stop.
 *
 * PayPal retries anything that is not 2xx. An event we have deliberately
 * decided not to act on is therefore answered 200, not 4xx — otherwise
 * PayPal redelivers it every few minutes forever. Only a genuinely
 * unverified or malformed request gets a failure status.
 */
function hook_out(string $result, int $status = 200, array $extra = []): never
{
    http_response_code($status);
    echo json_encode(['result' => $result] + $extra, JSON_UNESCAPED_SLASHES);
    exit;
}

if (($_SERVER['REQUEST_METHOD'] ?? '') !== 'POST') {
    header('Allow: POST');
    hook_out('method_not_allowed', 405);
}

$rawBody = file_get_contents('php://input');
if (!is_string($rawBody) || $rawBody === '' || strlen($rawBody) > 1048576) {
    hook_out('bad_request', 400);
}

// --- Authenticate the request (spec section 10) -----------------------
if (!paypal_verify_webhook(paypal_request_headers(), $rawBody)) {
    // 401 so PayPal surfaces it in the dashboard rather than retrying
    // quietly, and so a forged request gets nothing useful back.
    error_log('OddsSmart: rejected an unverified PayPal webhook');
    hook_out('signature_invalid', 401);
}

$event = json_decode($rawBody, true);
if (!is_array($event) || empty($event['id']) || empty($event['event_type'])) {
    hook_out('bad_payload', 400);
}

$eventId   = (string) $event['id'];
$eventType = (string) $event['event_type'];
$resource  = is_array($event['resource'] ?? null) ? $event['resource'] : [];

// --- Idempotency ------------------------------------------------------
// PayPal redelivers until it gets a 2xx and replays after outages, so the
// same event arrives more than once as a matter of course. Claim the id
// first; if the insert collides, another delivery already has it.
$resourceId = (string) ($resource['id'] ?? '');
try {
    db_query(
        'INSERT INTO paypal_webhook_events (event_id, event_type, resource_id, payload)
         VALUES (?, ?, ?, ?)',
        [$eventId, $eventType, $resourceId !== '' ? $resourceId : null, $rawBody]
    );
} catch (PDOException $e) {
    if ($e->getCode() !== '23000') {
        error_log('OddsSmart: webhook store failed: ' . $e->getMessage());
        hook_out('storage_error', 500);
    }

    // We have seen this event id before. Whether that means "already
    // handled" depends on how the previous attempt ended: an event that
    // reached a settled state is a genuine duplicate and must not be
    // applied twice, but one still marked received or error is a delivery
    // that died part-way, and PayPal is retrying precisely so we can
    // finish it. Short-circuiting those would silently drop the event.
    $prior = (string) db_value(
        'SELECT status FROM paypal_webhook_events WHERE event_id = ?',
        [$eventId]
    );
    if (in_array($prior, ['processed', 'ignored'], true)) {
        hook_out('duplicate_ignored');
    }
    db_query(
        "UPDATE paypal_webhook_events
            SET status = 'received', error_detail = NULL, payload = ?
          WHERE event_id = ?",
        [$rawBody, $eventId]
    );
}

/** Close the event out with an outcome. */
function finish(string $eventId, string $status, string $result, ?string $detail = null): never
{
    db_query(
        'UPDATE paypal_webhook_events
            SET status = ?, processed_at = UTC_TIMESTAMP(), error_detail = ?
          WHERE event_id = ?',
        [$status, $detail, $eventId]
    );
    hook_out($result);
}

// ----------------------------------------------------------------------
// Routing
// ----------------------------------------------------------------------
try {
    switch ($eventType) {

        // ---- A subscription became active ----------------------------
        case 'BILLING.SUBSCRIPTION.ACTIVATED':
        case 'BILLING.SUBSCRIPTION.RE-ACTIVATED':
        case 'BILLING.SUBSCRIPTION.UPDATED': {
            $subscriptionId = (string) ($resource['id'] ?? '');
            if ($subscriptionId === '') {
                finish($eventId, 'ignored', 'no_subscription_id');
            }

            // Re-read from PayPal rather than trusting the payload. The
            // event is signed, but reading back is what confirms the plan
            // and the paid-through date are what we think they are.
            $live = paypal_get_subscription($subscriptionId) ?? $resource;

            $tier = paypal_tier_for_plan((string) ($live['plan_id'] ?? ''));
            if ($tier === null) {
                finish($eventId, 'ignored', 'unknown_plan',
                       'plan_id=' . (string) ($live['plan_id'] ?? ''));
            }

            // custom_id carries the user id we set at checkout. Fall back
            // to an existing row so a subscription already linked to an
            // account is not orphaned by a missing custom_id.
            $userId = (int) ($live['custom_id'] ?? $resource['custom_id'] ?? 0);
            if ($userId === 0) {
                $existing = subscription_by_paypal_id($subscriptionId);
                $userId   = (int) ($existing['user_id'] ?? 0);
            }
            if ($userId === 0) {
                finish($eventId, 'error', 'no_user', 'subscription=' . $subscriptionId);
            }
            if (db_value('SELECT id FROM users WHERE id = ?', [$userId]) === null) {
                finish($eventId, 'error', 'unknown_user', 'user_id=' . $userId);
            }

            $status = strtoupper((string) ($live['status'] ?? 'ACTIVE'));
            if ($status !== 'ACTIVE') {
                // UPDATED can describe a suspended or expired subscription.
                set_subscription_status(
                    $subscriptionId,
                    $status === 'CANCELLED' ? 'cancelled'
                        : ($status === 'SUSPENDED' ? 'past_due' : 'expired')
                );
                finish($eventId, 'processed', 'status_synced', 'paypal_status=' . $status);
            }

            $periodEnd = paypal_datetime(
                $live['billing_info']['next_billing_time']
                    ?? $resource['billing_info']['next_billing_time']
                    ?? null
            );

            ensure_free_subscription($userId);
            activate_subscription($userId, $tier, $subscriptionId, $periodEnd);

            // Retire any earlier paid plan so the customer is not billed
            // twice. Local state only — cancelling at PayPal from inside a
            // webhook risks acting on a stale view of their account.
            foreach (other_active_paid_subscriptions($userId, $subscriptionId) as $old) {
                db_query("UPDATE subscriptions SET status = 'expired' WHERE id = ?", [$old['id']]);
                error_log(sprintf(
                    'OddsSmart: retired superseded subscription %d (paypal=%s) for user %d',
                    (int) $old['id'], (string) ($old['paypal_subscription_id'] ?? 'none'), $userId
                ));
            }

            finish($eventId, 'processed', 'activated');
        }

        // ---- Cancelled, suspended or run out --------------------------
        case 'BILLING.SUBSCRIPTION.CANCELLED':
        case 'BILLING.SUBSCRIPTION.EXPIRED':
        case 'BILLING.SUBSCRIPTION.SUSPENDED': {
            $subscriptionId = (string) ($resource['id'] ?? '');
            if ($subscriptionId === '') {
                finish($eventId, 'ignored', 'no_subscription_id');
            }
            $newStatus = match ($eventType) {
                'BILLING.SUBSCRIPTION.CANCELLED' => 'cancelled',
                'BILLING.SUBSCRIPTION.EXPIRED'   => 'expired',
                default                          => 'past_due',
            };
            if (!set_subscription_status($subscriptionId, $newStatus)) {
                finish($eventId, 'ignored', 'unknown_subscription',
                       'paypal=' . $subscriptionId);
            }
            finish($eventId, 'processed', $newStatus);
        }

        // ---- A payment failed -----------------------------------------
        case 'BILLING.SUBSCRIPTION.PAYMENT.FAILED': {
            $subscriptionId = (string) ($resource['id'] ?? '');
            if ($subscriptionId === '' || !set_subscription_status($subscriptionId, 'past_due')) {
                finish($eventId, 'ignored', 'unknown_subscription');
            }
            finish($eventId, 'processed', 'past_due');
        }

        // ---- A payment succeeded (renewal) -----------------------------
        case 'PAYMENT.SALE.COMPLETED': {
            // For subscription payments the subscription id arrives as
            // billing_agreement_id, not id — id is the sale.
            $subscriptionId = (string) ($resource['billing_agreement_id'] ?? '');
            if ($subscriptionId === '') {
                finish($eventId, 'ignored', 'not_a_subscription_payment');
            }
            $sub = subscription_by_paypal_id($subscriptionId);
            if ($sub === null) {
                finish($eventId, 'ignored', 'unknown_subscription',
                       'paypal=' . $subscriptionId);
            }

            // Read the paid-through date back from PayPal rather than
            // guessing a month forward from today.
            $live      = paypal_get_subscription($subscriptionId);
            $periodEnd = paypal_datetime($live['billing_info']['next_billing_time'] ?? null);

            // Always applied — a successful payment clears past_due even
            // when PayPal reports the same billing date it did before.
            $advanced = record_successful_payment($subscriptionId, $periodEnd);
            finish(
                $eventId,
                'processed',
                $periodEnd === null ? 'payment_noted_without_period' : 'period_extended',
                $advanced ? null : 'billing date unchanged'
            );
        }

        default:
            finish($eventId, 'ignored', 'unhandled_event_type', $eventType);
    }
} catch (Throwable $e) {
    error_log('OddsSmart: webhook handling failed for ' . $eventId . ': ' . $e->getMessage());
    db_query(
        "UPDATE paypal_webhook_events
            SET status = 'error', processed_at = UTC_TIMESTAMP(), error_detail = ?
          WHERE event_id = ?",
        [mb_substr($e->getMessage(), 0, 500), $eventId]
    );
    // 500 so PayPal retries. The row stays behind as status='error', which
    // the duplicate check above treats as retryable rather than settled.
    hook_out('handler_error', 500);
}
