<?php
/**
 * OddsSmart — configuration bootstrap.
 *
 * Loads the .env file that lives OUTSIDE the web root (spec section 10)
 * and exposes it through env(). Every other include expects this file to
 * have been required first.
 */
declare(strict_types=1);

define('ODDSSMART', true);

/** Project root — one level above the web root (public/). */
define('APP_ROOT', dirname(__DIR__, 2));

/**
 * Parse a .env file into an associative array.
 *
 * Deliberately minimal: KEY=VALUE per line, # comments, optional quotes.
 * No dependency on a Composer package, because Hostinger shared hosting
 * is meant to work by uploading files with no build step (spec section 3).
 */
function load_env(string $path): array
{
    if (!is_readable($path)) {
        return [];
    }
    $vars = [];
    foreach (file($path, FILE_IGNORE_NEW_LINES | FILE_SKIP_EMPTY_LINES) as $line) {
        $line = trim($line);
        if ($line === '' || $line[0] === '#' || !str_contains($line, '=')) {
            continue;
        }
        [$key, $value] = explode('=', $line, 2);
        $key   = trim($key);
        $value = trim($value);

        // Strip surrounding quotes, then drop any trailing inline comment.
        if (strlen($value) >= 2
            && (($value[0] === '"' && str_ends_with($value, '"'))
             || ($value[0] === "'" && str_ends_with($value, "'")))) {
            $value = substr($value, 1, -1);
        } elseif (str_contains($value, ' #')) {
            $value = rtrim(substr($value, 0, strpos($value, ' #')));
        }
        $vars[$key] = $value;
    }
    return $vars;
}

$GLOBALS['ODDSSMART_ENV'] = load_env(APP_ROOT . '/.env');

/** Read a configuration value, with an optional fallback. */
function env(string $key, ?string $default = null): ?string
{
    $value = $GLOBALS['ODDSSMART_ENV'][$key] ?? getenv($key);
    if ($value === false || $value === null || $value === '') {
        return $default;
    }
    return $value;
}

/** True when an env flag is set to a truthy string. */
function env_bool(string $key, bool $default = false): bool
{
    $value = env($key);
    if ($value === null) {
        return $default;
    }
    return in_array(strtolower($value), ['1', 'true', 'yes', 'on'], true);
}

define('APP_ENV',   env('APP_ENV', 'production'));
define('APP_URL',   rtrim((string) env('APP_URL', ''), '/'));
define('APP_NAME',  env('APP_NAME', 'OddsSmart'));
define('IS_DEV',    APP_ENV === 'development');

/** Used for any page that does not set its own $pageDescription. */
const DEFAULT_DESCRIPTION =
    'Live alerts when a red card sends football odds moving. '
    . 'OddsSmart watches every live match and tells you the moment the price shifts.';

// Show errors while developing; never leak stack traces to real users.
error_reporting(E_ALL);
ini_set('display_errors', IS_DEV ? '1' : '0');
ini_set('log_errors', '1');

date_default_timezone_set('UTC');

/**
 * Is the current request already over HTTPS?
 * Hostinger terminates TLS at a proxy, so trust X-Forwarded-Proto too.
 */
function request_is_https(): bool
{
    if (($_SERVER['HTTPS'] ?? '') !== '' && strtolower((string) $_SERVER['HTTPS']) !== 'off') {
        return true;
    }
    if (strtolower((string) ($_SERVER['HTTP_X_FORWARDED_PROTO'] ?? '')) === 'https') {
        return true;
    }
    return ((int) ($_SERVER['SERVER_PORT'] ?? 0)) === 443;
}

/** Redirect http:// to https:// when FORCE_HTTPS is on (spec section 10). */
function enforce_https(): void
{
    if (PHP_SAPI === 'cli' || !env_bool('FORCE_HTTPS', false) || request_is_https()) {
        return;
    }
    $host = $_SERVER['HTTP_HOST'] ?? '';
    $uri  = $_SERVER['REQUEST_URI'] ?? '/';
    if ($host !== '') {
        header('Location: https://' . $host . $uri, true, 301);
        exit;
    }
}
