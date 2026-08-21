<?php
/**
 * OddsSmart — subscription state transitions.
 *
 * The webhook and the post-checkout endpoint both change subscriptions,
 * so the transitions live here once. Every function is safe to run twice:
 * PayPal redelivers webhooks, and the browser can return from checkout at
 * the same moment the webhook lands.
 */
declare(strict_types=1);

if (!defined('ODDSSMART')) {
    http_response_code(403);
    exit('Direct access denied.');
}

require_once __DIR__ . '/tiers.php';

/** Find a subscription row by its PayPal id. */
function subscription_by_paypal_id(string $paypalId): ?array
{
    if ($paypalId === '') {
        return null;
    }
    return db_one(
        'SELECT * FROM subscriptions WHERE paypal_subscription_id = ? LIMIT 1',
        [$paypalId]
    );
}

/**
 * Record a subscription as active on a tier through a given date.
 *
 * Upserts on the PayPal id, so a replayed ACTIVATED event updates the
 * existing row instead of granting the user a second subscription.
 * Returns the subscription row id.
 */
function activate_subscription(
    int $userId,
    string $tier,
    string $paypalId,
    ?string $periodEnd
): int {
    $existing = subscription_by_paypal_id($paypalId);

    if ($existing !== null) {
        db_query(
            "UPDATE subscriptions
                SET user_id            = ?,
                    tier               = ?,
                    status             = 'active',
                    current_period_end = ?
              WHERE id = ?",
            [$userId, $tier, $periodEnd, $existing['id']]
        );
        return (int) $existing['id'];
    }

    db_query(
        "INSERT INTO subscriptions
            (user_id, tier, status, paypal_subscription_id, current_period_end)
         VALUES (?, ?, 'active', ?, ?)",
        [$userId, $tier, $paypalId, $periodEnd]
    );
    return (int) db()->lastInsertId();
}

/** Move a subscription to cancelled / expired / past_due / active. */
function set_subscription_status(string $paypalId, string $status): bool
{
    $allowed = ['active', 'cancelled', 'expired', 'past_due'];
    if (!in_array($status, $allowed, true)) {
        return false;
    }
    $stmt = db_query(
        'UPDATE subscriptions SET status = ? WHERE paypal_subscription_id = ?',
        [$status, $paypalId]
    );
    return $stmt->rowCount() > 0;
}

/**
 * Record that a subscription payment succeeded.
 *
 * Two separate things happen here, and they must not be conditional on
 * each other:
 *
 *  1. The subscription is paid up, so a past_due row goes back to active.
 *     This is unconditional. Tying it to the billing date moving forward
 *     locked customers out of plans they had paid for: PayPal retries a
 *     failed payment against the SAME next_billing_time, so the retry
 *     that finally succeeds carries a date that has not moved, and the
 *     row would have stayed past_due.
 *
 *  2. The paid-through date moves forward, and only forward. A replayed
 *     or out-of-order PAYMENT.SALE.COMPLETED must never shorten a period
 *     the customer has already paid for.
 *
 * Returns true when the paid-through date actually advanced.
 */
function record_successful_payment(string $paypalId, ?string $periodEnd): bool
{
    db_query(
        "UPDATE subscriptions
            SET status = 'active'
          WHERE paypal_subscription_id = ?
            AND status = 'past_due'",
        [$paypalId]
    );

    if ($periodEnd === null) {
        return false;
    }

    $stmt = db_query(
        "UPDATE subscriptions
            SET current_period_end = ?
          WHERE paypal_subscription_id = ?
            AND (current_period_end IS NULL OR current_period_end < ?)",
        [$periodEnd, $paypalId, $periodEnd]
    );
    return $stmt->rowCount() > 0;
}

/**
 * Other paid subscriptions the user still holds, ignoring one PayPal id.
 *
 * Used when a new plan activates: the old one has to be retired or the
 * customer is billed for both.
 */
function other_active_paid_subscriptions(int $userId, string $exceptPaypalId): array
{
    return db_all(
        "SELECT * FROM subscriptions
          WHERE user_id = ?
            AND tier <> 'free'
            AND status IN ('active', 'past_due')
            AND (paypal_subscription_id IS NULL OR paypal_subscription_id <> ?)",
        [$userId, $exceptPaypalId]
    );
}

/**
 * Make sure the user has the free row every account is supposed to carry,
 * so entitlement always has something to fall back to when a paid plan
 * ends. Registration creates it; this repairs accounts that predate a
 * change or were created by hand.
 */
function ensure_free_subscription(int $userId): void
{
    $has = db_value(
        "SELECT id FROM subscriptions
          WHERE user_id = ? AND tier = 'free' AND status = 'active' LIMIT 1",
        [$userId]
    );
    if ($has === null) {
        db_query(
            "INSERT INTO subscriptions (user_id, tier, status) VALUES (?, 'free', 'active')",
            [$userId]
        );
    }
}
