<?php
/**
 * OddsSmart — PayPal Subscriptions API client (spec section 8).
 *
 * Covers the three things the site needs: an OAuth token, reading a
 * subscription back from PayPal, and verifying a webhook signature.
 *
 * Every outbound call goes through paypal_http(). Tests replace that
 * transport with a stub so the whole flow — including signature
 * verification — can be exercised without live credentials. The seam is
 * the transport only; the request building, response handling and
 * verification logic under test are exactly what runs in production.
 */
declare(strict_types=1);

if (!defined('ODDSSMART')) {
    http_response_code(403);
    exit('Direct access denied.');
}

require_once __DIR__ . '/tiers.php';

/** Live or sandbox base URL, from PAYPAL_ENV. */
function paypal_api_base(): string
{
    return env('PAYPAL_ENV', 'sandbox') === 'live'
        ? 'https://api-m.paypal.com'
        : 'https://api-m.sandbox.paypal.com';
}

/** The JS SDK is served from a different host per environment. */
function paypal_is_live(): bool
{
    return env('PAYPAL_ENV', 'sandbox') === 'live';
}

/** Are the credentials present? Without them the buttons stay inert. */
function paypal_is_configured(): bool
{
    return env('PAYPAL_CLIENT_ID') !== null
        && env('PAYPAL_SECRET') !== null;
}

/** The PayPal plan id backing a tier, or null when unconfigured. */
function paypal_plan_id(string $tier): ?string
{
    return match ($tier) {
        'starter' => env('PAYPAL_PLAN_STARTER'),
        'pro'     => env('PAYPAL_PLAN_PRO'),
        default   => null,
    };
}

/** Reverse of paypal_plan_id(): which tier does this plan grant? */
function paypal_tier_for_plan(?string $planId): ?string
{
    if ($planId === null || $planId === '') {
        return null;
    }
    foreach (['starter', 'pro'] as $tier) {
        if (paypal_plan_id($tier) === $planId) {
            return $tier;
        }
    }
    return null;
}

/**
 * One HTTP call to PayPal.
 *
 * Returns ['status' => int, 'body' => array|string, 'error' => ?string].
 * A network failure comes back as status 0 with an error string rather
 * than an exception, so callers handle "PayPal is unreachable" the same
 * way they handle "PayPal said no".
 *
 * $GLOBALS['ODDSSMART_HTTP'] lets the test suite substitute a transport.
 * It is never set by application code.
 */
function paypal_http(string $method, string $url, array $opts = []): array
{
    if (isset($GLOBALS['ODDSSMART_HTTP']) && is_callable($GLOBALS['ODDSSMART_HTTP'])) {
        return ($GLOBALS['ODDSSMART_HTTP'])($method, $url, $opts);
    }

    $ch = curl_init($url);
    $headers = $opts['headers'] ?? [];

    curl_setopt_array($ch, [
        CURLOPT_RETURNTRANSFER => true,
        CURLOPT_CUSTOMREQUEST  => $method,
        CURLOPT_TIMEOUT        => 20,
        CURLOPT_CONNECTTIMEOUT => 10,
        CURLOPT_SSL_VERIFYPEER => true,
        CURLOPT_SSL_VERIFYHOST => 2,
    ]);

    if (isset($opts['basic_auth'])) {
        curl_setopt($ch, CURLOPT_USERPWD, $opts['basic_auth']);
    }
    if (isset($opts['body'])) {
        curl_setopt($ch, CURLOPT_POSTFIELDS, $opts['body']);
    }
    if ($headers !== []) {
        $lines = [];
        foreach ($headers as $key => $value) {
            $lines[] = $key . ': ' . $value;
        }
        curl_setopt($ch, CURLOPT_HTTPHEADER, $lines);
    }

    $raw    = curl_exec($ch);
    $status = (int) curl_getinfo($ch, CURLINFO_HTTP_CODE);
    $err    = curl_error($ch);
    curl_close($ch);

    if ($raw === false) {
        error_log('OddsSmart PayPal transport failure: ' . $err);
        return ['status' => 0, 'body' => '', 'error' => $err];
    }

    $decoded = json_decode((string) $raw, true);
    return [
        'status' => $status,
        'body'   => is_array($decoded) ? $decoded : (string) $raw,
        'error'  => null,
    ];
}

/**
 * An OAuth2 access token, cached for the life of the request.
 * Returns null when credentials are missing or PayPal refuses.
 */
function paypal_access_token(bool $forceRefresh = false): ?string
{
    static $token = null;
    if ($token !== null && !$forceRefresh) {
        return $token;
    }
    if (!paypal_is_configured()) {
        return null;
    }

    $res = paypal_http('POST', paypal_api_base() . '/v1/oauth2/token', [
        'basic_auth' => env('PAYPAL_CLIENT_ID') . ':' . env('PAYPAL_SECRET'),
        'headers'    => ['Content-Type' => 'application/x-www-form-urlencoded'],
        'body'       => 'grant_type=client_credentials',
    ]);

    if ($res['status'] !== 200 || !is_array($res['body']) || empty($res['body']['access_token'])) {
        error_log('OddsSmart: PayPal token request failed (status ' . $res['status'] . ')');
        return null;
    }

    $token = (string) $res['body']['access_token'];
    return $token;
}

/** A JSON call carrying the OAuth token. */
function paypal_call(string $method, string $path, ?array $payload = null): array
{
    $token = paypal_access_token();
    if ($token === null) {
        return ['status' => 0, 'body' => '', 'error' => 'no_access_token'];
    }
    $opts = [
        'headers' => [
            'Authorization' => 'Bearer ' . $token,
            'Content-Type'  => 'application/json',
        ],
    ];
    if ($payload !== null) {
        $opts['body'] = json_encode($payload, JSON_UNESCAPED_SLASHES);
    }
    return paypal_http($method, paypal_api_base() . $path, $opts);
}

/**
 * Read a subscription back from PayPal.
 *
 * The browser tells us an id after checkout; this is how we find out what
 * that id actually is. Nothing the client says about status, plan or
 * price is trusted.
 */
function paypal_get_subscription(string $subscriptionId): ?array
{
    if ($subscriptionId === '') {
        return null;
    }
    $res = paypal_call('GET', '/v1/billing/subscriptions/' . rawurlencode($subscriptionId));
    if ($res['status'] !== 200 || !is_array($res['body'])) {
        return null;
    }
    return $res['body'];
}

/** Ask PayPal to cancel a subscription. True when it accepted. */
function paypal_cancel_subscription(string $subscriptionId, string $reason = 'Cancelled by user'): bool
{
    $res = paypal_call(
        'POST',
        '/v1/billing/subscriptions/' . rawurlencode($subscriptionId) . '/cancel',
        ['reason' => mb_substr($reason, 0, 127)]
    );
    // PayPal answers 204 No Content on success.
    return $res['status'] === 204 || $res['status'] === 200;
}

/**
 * Verify a webhook actually came from PayPal (spec section 10).
 *
 * Fails closed: anything other than an explicit SUCCESS from PayPal is
 * treated as unverified, including a missing webhook id, absent headers,
 * or PayPal being unreachable. An unverified webhook must never be
 * allowed to change a subscription.
 */
function paypal_verify_webhook(array $headers, string $rawBody): bool
{
    $webhookId = env('PAYPAL_WEBHOOK_ID');
    if ($webhookId === null || $webhookId === '') {
        error_log('OddsSmart: PAYPAL_WEBHOOK_ID is not set — webhook rejected');
        return false;
    }

    $required = [
        'auth_algo'         => $headers['PAYPAL-AUTH-ALGO']        ?? null,
        'cert_url'          => $headers['PAYPAL-CERT-URL']         ?? null,
        'transmission_id'   => $headers['PAYPAL-TRANSMISSION-ID']  ?? null,
        'transmission_sig'  => $headers['PAYPAL-TRANSMISSION-SIG'] ?? null,
        'transmission_time' => $headers['PAYPAL-TRANSMISSION-TIME']?? null,
    ];
    foreach ($required as $key => $value) {
        if ($value === null || $value === '') {
            error_log('OddsSmart: webhook missing ' . $key);
            return false;
        }
    }

    // PayPal only signs its own certificates; a cert_url pointing anywhere
    // else is an attempt to have us validate against an attacker's key.
    $host = parse_url((string) $required['cert_url'], PHP_URL_HOST);
    if (!is_string($host) || !preg_match('/(^|\.)paypal\.com$/', $host)) {
        error_log('OddsSmart: webhook cert_url host rejected: ' . var_export($host, true));
        return false;
    }

    $event = json_decode($rawBody, true);
    if (!is_array($event)) {
        return false;
    }

    $res = paypal_call('POST', '/v1/notifications/verify-webhook-signature', [
        'auth_algo'         => $required['auth_algo'],
        'cert_url'          => $required['cert_url'],
        'transmission_id'   => $required['transmission_id'],
        'transmission_sig'  => $required['transmission_sig'],
        'transmission_time' => $required['transmission_time'],
        'webhook_id'        => $webhookId,
        'webhook_event'     => $event,
    ]);

    if ($res['status'] !== 200 || !is_array($res['body'])) {
        error_log('OddsSmart: webhook verification call failed (status ' . $res['status'] . ')');
        return false;
    }
    return ($res['body']['verification_status'] ?? '') === 'SUCCESS';
}

/** Pull the PAYPAL-* headers out of $_SERVER, however the SAPI cased them. */
function paypal_request_headers(): array
{
    $out = [];
    foreach ($_SERVER as $key => $value) {
        if (str_starts_with($key, 'HTTP_PAYPAL_')) {
            $name = str_replace('_', '-', substr($key, 5));
            $out[strtoupper($name)] = (string) $value;
        }
    }
    return $out;
}

/**
 * Convert a PayPal timestamp to a MySQL DATETIME in UTC, or null.
 * PayPal sends RFC 3339, e.g. 2026-09-19T10:00:00Z.
 */
function paypal_datetime(?string $value): ?string
{
    if ($value === null || $value === '') {
        return null;
    }
    $ts = strtotime($value);
    return $ts === false ? null : gmdate('Y-m-d H:i:s', $ts);
}
