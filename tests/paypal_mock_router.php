<?php
/**
 * Test-only router for the PHP built-in server.
 *
 *   php -S 127.0.0.1:PORT -t public tests/paypal_mock_router.php
 *
 * Installs a stub PayPal transport before dispatching, so the real
 * webhook, subscribe and cancel handlers run end to end without
 * credentials or network access. Only the HTTP transport is replaced —
 * request building, signature verification, routing and every database
 * transition under test are the production code paths.
 *
 * Behaviour is driven by a JSON control file named in PAYPAL_MOCK_FILE,
 * which the test suite rewrites between scenarios.
 *
 * This file lives in tests/ and is never deployed.
 */
declare(strict_types=1);

$controlPath = getenv('PAYPAL_MOCK_FILE') ?: sys_get_temp_dir() . '/paypal_mock.json';

$GLOBALS['ODDSSMART_HTTP'] = function (string $method, string $url, array $opts) use ($controlPath): array {
    $control = [];
    if (is_readable($controlPath)) {
        $decoded = json_decode((string) file_get_contents($controlPath), true);
        $control = is_array($decoded) ? $decoded : [];
    }

    // Record every outbound call so tests can assert on what was sent.
    $logPath = $controlPath . '.calls';
    file_put_contents(
        $logPath,
        json_encode(
            ['method' => $method, 'url' => $url, 'body' => $opts['body'] ?? null],
            JSON_UNESCAPED_SLASHES
        ) . "\n",
        FILE_APPEND | LOCK_EX
    );

    // --- OAuth token -------------------------------------------------
    if (str_contains($url, '/v1/oauth2/token')) {
        if (($control['token_fails'] ?? false) === true) {
            return ['status' => 401, 'body' => ['error' => 'invalid_client'], 'error' => null];
        }
        return ['status' => 200, 'body' => [
            'access_token' => 'STUB-TOKEN', 'token_type' => 'Bearer', 'expires_in' => 32400,
        ], 'error' => null];
    }

    // --- Webhook signature verification --------------------------------
    if (str_contains($url, '/v1/notifications/verify-webhook-signature')) {
        if (($control['verify_unreachable'] ?? false) === true) {
            return ['status' => 0, 'body' => '', 'error' => 'connection refused'];
        }
        return ['status' => 200, 'body' => [
            'verification_status' => $control['verify'] ?? 'SUCCESS',
        ], 'error' => null];
    }

    // --- Cancel a subscription -----------------------------------------
    if (preg_match('#/v1/billing/subscriptions/([^/]+)/cancel$#', $url, $m) === 1) {
        $status = (int) ($control['cancel_status'] ?? 204);
        return ['status' => $status, 'body' => '', 'error' => null];
    }

    // --- Read a subscription -------------------------------------------
    if (preg_match('#/v1/billing/subscriptions/([^/?]+)$#', $url, $m) === 1) {
        $id   = rawurldecode($m[1]);
        $subs = $control['subscriptions'] ?? [];
        if (!isset($subs[$id])) {
            return ['status' => 404, 'body' => ['name' => 'RESOURCE_NOT_FOUND'], 'error' => null];
        }
        return ['status' => 200, 'body' => $subs[$id], 'error' => null];
    }

    return ['status' => 404, 'body' => ['name' => 'UNSTUBBED', 'url' => $url], 'error' => null];
};

// --- Dispatch -----------------------------------------------------------
$path = parse_url((string) ($_SERVER['REQUEST_URI'] ?? '/'), PHP_URL_PATH);
$path = is_string($path) ? $path : '/';
if ($path === '/') {
    $path = '/index.php';
}

$docRoot = dirname(__DIR__) . '/public';
$target  = realpath($docRoot . $path);

// Let the built-in server handle static assets itself.
if ($target !== false && is_file($target) && !str_ends_with($target, '.php')) {
    return false;
}
if ($target === false || !str_starts_with($target, $docRoot) || !is_file($target)) {
    http_response_code(404);
    echo 'Not found';
    return true;
}

require $target;
return true;
