<?php
/**
 * OddsSmart — sessions, CSRF, auth guards and login rate limiting.
 *
 * Implements the rules in spec section 7. Include after config.php and
 * db.php; calling this file starts the session.
 */
declare(strict_types=1);

if (!defined('ODDSSMART')) {
    http_response_code(403);
    exit('Direct access denied.');
}

const SESSION_IDLE_TIMEOUT = 60 * 60 * 12;  // 12h without activity ends the session
const LOGIN_MAX_ATTEMPTS   = 5;             // per email FROM ONE IP (spec section 7)
const LOGIN_LOCKOUT_MINS   = 15;
const LOGIN_MAX_PER_IP     = 20;            // one IP against any mix of accounts
const LOGIN_MAX_PER_EMAIL  = 50;            // distributed-brute-force backstop
const PASSWORD_MIN_LENGTH  = 8;
const PASSWORD_MAX_LENGTH  = 72;            // bcrypt silently truncates past 72 bytes

// ---------------------------------------------------------------------
// Session start-up
// ---------------------------------------------------------------------

function start_session(): void
{
    if (session_status() === PHP_SESSION_ACTIVE) {
        return;
    }

    session_set_cookie_params([
        'lifetime' => 0,
        'path'     => '/',
        'domain'   => '',
        'secure'   => request_is_https(),
        'httponly' => true,          // no JavaScript access to the session cookie
        'samesite' => 'Lax',         // survives the PayPal return redirect
    ]);
    session_name('oddssmart_session');
    session_start();

    // Drop sessions that have been idle too long.
    if (isset($_SESSION['last_active']) && (time() - (int) $_SESSION['last_active']) > SESSION_IDLE_TIMEOUT) {
        destroy_session();
        session_start();
    }
    $_SESSION['last_active'] = time();
}

function destroy_session(): void
{
    $_SESSION = [];
    if (ini_get('session.use_cookies')) {
        $p = session_get_cookie_params();
        setcookie(session_name(), '', [
            'expires'  => time() - 42000,
            'path'     => $p['path'],
            'domain'   => $p['domain'],
            'secure'   => $p['secure'],
            'httponly' => $p['httponly'],
            'samesite' => $p['samesite'] ?? 'Lax',
        ]);
    }
    session_destroy();
}

// ---------------------------------------------------------------------
// CSRF (spec section 7 — required on every form)
// ---------------------------------------------------------------------

function csrf_token(): string
{
    if (empty($_SESSION['csrf_token'])) {
        $_SESSION['csrf_token'] = bin2hex(random_bytes(32));
    }
    return $_SESSION['csrf_token'];
}

/** Hidden input to drop straight into a <form>. */
function csrf_field(): string
{
    return '<input type="hidden" name="csrf_token" value="' . e(csrf_token()) . '">';
}

/** Constant-time check of a submitted token. */
function csrf_valid(?string $token): bool
{
    return !empty($_SESSION['csrf_token'])
        && is_string($token)
        && hash_equals($_SESSION['csrf_token'], $token);
}

/**
 * Guard a POST handler. Returns an error string on failure, null on success.
 * Kept as a return value rather than an exit so pages can re-render the
 * form with the message in place.
 */
function csrf_guard(): ?string
{
    if (!csrf_valid($_POST['csrf_token'] ?? null)) {
        return 'Your session expired or the form was tampered with. Please try again.';
    }
    return null;
}

// ---------------------------------------------------------------------
// Output escaping
// ---------------------------------------------------------------------

/** Escape for HTML output. Used everywhere user data reaches a template. */
function e(?string $value): string
{
    return htmlspecialchars((string) $value, ENT_QUOTES | ENT_SUBSTITUTE, 'UTF-8');
}

// ---------------------------------------------------------------------
// Current user
// ---------------------------------------------------------------------

function is_logged_in(): bool
{
    return !empty($_SESSION['user_id']);
}

/**
 * The logged-in user joined to their subscription tier, or null.
 * Re-read per request so a tier change from the PayPal webhook takes
 * effect immediately rather than waiting for the session to expire.
 */
function current_user(): ?array
{
    static $user = null;
    static $loaded = false;

    if ($loaded) {
        return $user;
    }
    $loaded = true;

    if (!is_logged_in()) {
        return null;
    }

    // A subscription only confers its tier while it is BOTH in a granting
    // state and inside its paid period. Checking status alone would keep
    // serving a pro feed to someone whose billing period ended weeks ago;
    // free rows carry a NULL period end, so they never expire.
    //
    // 'cancelled' still grants until the period runs out. The customer has
    // already paid for those days — cancelling stops the renewal, it does
    // not buy back the remainder of the month. 'past_due' grants nothing,
    // because that payment did not succeed, and a cancelled row without a
    // period end grants nothing either rather than granting forever.
    //
    // Ordered by tier rank so a user holding several valid subscriptions
    // gets the best one, rather than whichever happens to have the
    // highest id.
    $user = db_one(
        "SELECT u.id, u.email, u.display_name, u.telegram_handle,
                u.email_verified, u.created_at,
                COALESCE(s.tier, 'free') AS tier,
                s.id                     AS subscription_id,
                s.status                 AS entitling_status,
                s.current_period_end
           FROM users u
           LEFT JOIN subscriptions s
                  ON s.user_id = u.id
                 AND (
                       (s.status = 'active'
                        AND (s.current_period_end IS NULL
                             OR s.current_period_end > UTC_TIMESTAMP()))
                    OR (s.status = 'cancelled'
                        AND s.current_period_end IS NOT NULL
                        AND s.current_period_end > UTC_TIMESTAMP())
                     )
          WHERE u.id = ?
          ORDER BY FIELD(s.tier, 'free', 'starter', 'pro') DESC, s.id DESC
          LIMIT 1",
        [$_SESSION['user_id']]
    );

    // Session points at a deleted user — clear it out.
    if ($user === null) {
        destroy_session();
        session_start();
    }
    return $user;
}

/** The effective tier for gating: free | starter | pro. */
function current_tier(): string
{
    $user = current_user();
    return $user['tier'] ?? 'free';
}

/**
 * The user's most recent PAID subscription, whatever state it is in.
 *
 * current_user() deliberately reports only what the user is entitled to
 * right now. This reports what they last bought, so the interface can
 * tell someone their plan lapsed instead of silently demoting them.
 * Returns null when they have never held a paid plan.
 */
function last_paid_subscription(?int $userId = null): ?array
{
    $userId ??= (int) ($_SESSION['user_id'] ?? 0);
    if ($userId === 0) {
        return null;
    }
    return db_one(
        "SELECT id, tier, status, paypal_subscription_id, current_period_end,
                (
                    (status = 'active'
                     AND (current_period_end IS NULL
                          OR current_period_end > UTC_TIMESTAMP()))
                 OR (status = 'cancelled'
                     AND current_period_end IS NOT NULL
                     AND current_period_end > UTC_TIMESTAMP())
                ) AS is_current
           FROM subscriptions
          WHERE user_id = ?
            AND tier <> 'free'
          ORDER BY id DESC
          LIMIT 1",
        [$userId]
    );
}

/**
 * Did a paid plan lapse — expired, cancelled or a failed payment — while
 * the user is now being served a lower tier?
 */
function subscription_has_lapsed(?int $userId = null): bool
{
    $sub = last_paid_subscription($userId);
    if ($sub === null) {
        return false;
    }
    return (int) $sub['is_current'] !== 1;
}

/** Log a user in: fixate-proof the session and record who they are. */
function login_user(int $userId): void
{
    session_regenerate_id(true);   // spec section 7
    $_SESSION['user_id']     = $userId;
    $_SESSION['last_active'] = time();
    unset($_SESSION['csrf_token']);   // fresh token for the new session
}

// ---------------------------------------------------------------------
// Access guards
// ---------------------------------------------------------------------

function redirect(string $path): never
{
    header('Location: ' . $path);
    exit;
}

/** Require a logged-in user, bouncing to login with a return path. */
function require_login(): array
{
    if (!is_logged_in()) {
        $next = urlencode($_SERVER['REQUEST_URI'] ?? '/dashboard.php');
        redirect('/login.php?next=' . $next);
    }
    $user = current_user();
    if ($user === null) {
        redirect('/login.php');
    }
    return $user;
}

/** Require a verified email before dashboard access (spec section 7). */
function require_verified(): array
{
    $user = require_login();
    if ((int) $user['email_verified'] !== 1) {
        redirect('/verify.php?pending=1');
    }
    return $user;
}

// ---------------------------------------------------------------------
// Login rate limiting (spec section 7)
// ---------------------------------------------------------------------

function client_ip(): string
{
    $ip = $_SERVER['REMOTE_ADDR'] ?? '0.0.0.0';
    return substr($ip, 0, 45);
}

function record_failed_login(string $email): void
{
    db_query(
        'INSERT INTO login_attempts (email, ip_address) VALUES (?, ?)',
        [mb_strtolower(trim($email)), client_ip()]
    );
}

/**
 * Wipe this IP's failure history for an account after a successful login,
 * so a legitimate user who mistyped a few times starts clean.
 *
 * Deliberately scoped to the IP: clearing globally would let an attacker
 * who guesses one password reset the distributed backstop for that email.
 */
function clear_failed_logins(string $email): void
{
    db_query(
        'DELETE FROM login_attempts WHERE email = ? AND ip_address = ?',
        [mb_strtolower(trim($email)), client_ip()]
    );
}

/**
 * Failed attempts for this email FROM THE CURRENT IP inside the window.
 *
 * Scoped to the IP on purpose. Counting an email's failures globally lets
 * any stranger lock a chosen victim out of their paid account for as long
 * as they care to keep sending five requests every fifteen minutes, and
 * the owner has no way back in. Scoping to the source means an attacker
 * can only ever lock out themselves.
 */
function failed_login_count(string $email): int
{
    return (int) db_value(
        'SELECT COUNT(*) FROM login_attempts
          WHERE email = ?
            AND ip_address = ?
            AND attempted_at > DATE_SUB(UTC_TIMESTAMP(), INTERVAL ? MINUTE)',
        [mb_strtolower(trim($email)), client_ip(), LOGIN_LOCKOUT_MINS]
    );
}

/**
 * Failed attempts for this email from ANY address inside the window.
 *
 * The backstop against a botnet spreading guesses across many IPs to stay
 * under the per-IP cap. Set far above the per-IP limit so ordinary abuse
 * cannot reach it, which keeps it from becoming a denial-of-service lever
 * in its own right.
 */
function failed_login_count_email_global(string $email): int
{
    return (int) db_value(
        'SELECT COUNT(*) FROM login_attempts
          WHERE email = ?
            AND attempted_at > DATE_SUB(UTC_TIMESTAMP(), INTERVAL ? MINUTE)',
        [mb_strtolower(trim($email)), LOGIN_LOCKOUT_MINS]
    );
}

/** Failed attempts from this IP inside the lockout window. */
function failed_login_count_ip(): int
{
    return (int) db_value(
        'SELECT COUNT(*) FROM login_attempts
          WHERE ip_address = ?
            AND attempted_at > DATE_SUB(UTC_TIMESTAMP(), INTERVAL ? MINUTE)',
        [client_ip(), LOGIN_LOCKOUT_MINS]
    );
}

/**
 * Is this login attempt locked out?
 *
 * Three independent brakes:
 *   - 5 failures for this email from this IP  (the spec's rule, scoped)
 *   - 20 failures from this IP across any accounts
 *   - 50 failures for this email from anywhere (distributed backstop)
 */
function login_is_locked(string $email): bool
{
    return failed_login_count($email) >= LOGIN_MAX_ATTEMPTS
        || failed_login_count_ip() >= LOGIN_MAX_PER_IP
        || failed_login_count_email_global($email) >= LOGIN_MAX_PER_EMAIL;
}

/** Whole minutes until an account's lockout lifts (at least 1). */
function login_lock_remaining_mins(string $email): int
{
    $oldest = db_value(
        'SELECT MIN(attempted_at) FROM login_attempts
          WHERE email = ?
            AND ip_address = ?
            AND attempted_at > DATE_SUB(UTC_TIMESTAMP(), INTERVAL ? MINUTE)',
        [mb_strtolower(trim($email)), client_ip(), LOGIN_LOCKOUT_MINS]
    );
    if ($oldest === null) {
        return LOGIN_LOCKOUT_MINS;
    }
    $freeAt = strtotime((string) $oldest . ' UTC') + LOGIN_LOCKOUT_MINS * 60;
    return max(1, (int) ceil(($freeAt - time()) / 60));
}

// ---------------------------------------------------------------------
// Validation helpers (spec section 10 — validate all user input)
// ---------------------------------------------------------------------

/** Normalise and validate an email. Returns null when invalid. */
function clean_email(?string $raw): ?string
{
    $email = mb_strtolower(trim((string) $raw));
    if ($email === '' || mb_strlen($email) > 255) {
        return null;
    }
    return filter_var($email, FILTER_VALIDATE_EMAIL) ? $email : null;
}

/** Validate a password. Returns an error string, or null when acceptable. */
function password_problem(string $password): ?string
{
    $bytes = strlen($password);          // bytes, not characters — bcrypt counts bytes
    if ($bytes < PASSWORD_MIN_LENGTH) {
        return 'Password must be at least ' . PASSWORD_MIN_LENGTH . ' characters.';
    }
    if ($bytes > PASSWORD_MAX_LENGTH) {
        return 'Password must be ' . PASSWORD_MAX_LENGTH . ' characters or fewer.';
    }
    return null;
}

/**
 * Normalise a Telegram handle to @name.
 *
 * Returns null when blank (the field is optional) and false when the
 * handle is malformed, so a caller can tell "left empty" apart from
 * "typed something wrong" instead of silently discarding the input.
 */
function clean_telegram(?string $raw): string|false|null
{
    $handle = ltrim(trim((string) $raw), '@');
    if ($handle === '') {
        return null;
    }
    if (!preg_match('/^[A-Za-z0-9_]{5,32}$/', $handle)) {
        return false;
    }
    return '@' . $handle;
}

// ---------------------------------------------------------------------
// Bootstrap
// ---------------------------------------------------------------------

enforce_https();
start_session();

// Baseline security headers on every page.
header('X-Content-Type-Options: nosniff');
header('X-Frame-Options: DENY');
header('Referrer-Policy: strict-origin-when-cross-origin');
