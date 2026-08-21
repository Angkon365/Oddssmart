<?php
/**
 * Deployment diagnostic — run this once on the live server.
 *
 * Checks the things that actually go wrong on shared hosting: a .env in
 * the wrong place, a missing PDO driver, an un-imported schema, sessions
 * that cannot be written, .htaccess that never uploaded.
 *
 * Gated behind SETUP_TOKEN in .env, because it reports details about the
 * server that should not be public. With no token set it behaves as if
 * the file does not exist, so an accidental upload is not a disclosure.
 *
 *     https://yourdomain.com/setup-check.php?token=YOUR_SETUP_TOKEN
 *
 * DELETE THIS FILE once the deployment is working.
 */
declare(strict_types=1);

require_once __DIR__ . '/includes/config.php';

$expected = env('SETUP_TOKEN');
$supplied = (string) ($_GET['token'] ?? '');

// No token configured, or the wrong one: behave as if the page is absent
// rather than confirming it exists.
if ($expected === null || $expected === '' || !hash_equals($expected, $supplied)) {
    http_response_code(404);
    header('Content-Type: text/plain; charset=utf-8');
    exit("Not found\n");
}

header('Content-Type: text/plain; charset=utf-8');
header('X-Robots-Tag: noindex');
header('Cache-Control: no-store');

$pass = 0;
$fail = 0;
$warn = 0;

function ok(string $label, string $detail = ''): void
{
    global $pass;
    $pass++;
    printf("  PASS  %-42s %s\n", $label, $detail);
}

function bad(string $label, string $detail, string $fix = ''): void
{
    global $fail;
    $fail++;
    printf("  FAIL  %-42s %s\n", $label, $detail);
    if ($fix !== '') {
        printf("        -> %s\n", $fix);
    }
}

function warn(string $label, string $detail, string $fix = ''): void
{
    global $warn;
    $warn++;
    printf("  WARN  %-42s %s\n", $label, $detail);
    if ($fix !== '') {
        printf("        -> %s\n", $fix);
    }
}

function heading(string $text): void
{
    echo "\n" . str_repeat('=', 68) . "\n  $text\n" . str_repeat('=', 68) . "\n";
}

echo str_repeat('=', 68) . "\n";
echo "  OddsSmart deployment check — " . gmdate('Y-m-d H:i') . " UTC\n";
echo str_repeat('=', 68) . "\n";

// ---------------------------------------------------------------- PHP
heading('PHP');

if (PHP_VERSION_ID >= 80000) {
    ok('PHP version', PHP_VERSION);
} else {
    bad('PHP version', PHP_VERSION, 'Needs PHP 8.0+. Change it in the Hostinger control panel.');
}

foreach (['pdo_mysql' => 'database access',
          'mbstring'  => 'text handling',
          'openssl'   => 'HTTPS and token generation',
          'curl'      => 'PayPal API calls',
          'json'      => 'API responses'] as $ext => $why) {
    if (extension_loaded($ext)) {
        ok("extension: $ext", $why);
    } else {
        bad("extension: $ext", "missing — needed for $why",
            'Enable it in the control panel PHP settings.');
    }
}

// ------------------------------------------------------- configuration
heading('Configuration');

$envPath = APP_ROOT . '/.env';
if (is_readable($envPath)) {
    ok('.env found', $envPath);
} else {
    bad('.env found', "not readable at $envPath",
        'Create it one level ABOVE public_html.');
}

// The file must not be reachable over HTTP.
$docRoot = realpath($_SERVER['DOCUMENT_ROOT'] ?? '');
$envReal = realpath($envPath);
if ($envReal === false) {
    warn('.env outside the web root', 'could not resolve the path');
} elseif ($docRoot !== false && str_starts_with($envReal, $docRoot)) {
    bad('.env outside the web root', 'it is INSIDE ' . $docRoot,
        'Move it one level up. Anyone could fetch your database password.');
} else {
    ok('.env outside the web root', 'not under ' . ($docRoot ?: 'the document root'));
}

if (APP_ENV === 'production') {
    ok('APP_ENV', 'production');
} else {
    bad('APP_ENV', APP_ENV, 'Set APP_ENV=production, or errors are shown to visitors.');
}

if (APP_URL !== '') {
    ok('APP_URL', APP_URL);
} else {
    bad('APP_URL', 'not set', 'Verification links need it to be absolute.');
}

if (env_bool('FORCE_HTTPS', false)) {
    ok('FORCE_HTTPS', 'on');
} else {
    warn('FORCE_HTTPS', 'off', 'Turn it on once the SSL certificate is active.');
}

// -------------------------------------------------------------- HTTPS
heading('HTTPS');

if (request_is_https()) {
    ok('this request', 'served over HTTPS');
} else {
    warn('this request', 'plain HTTP',
         'Expected if you loaded the page over http:// deliberately.');
}

// --------------------------------------------------------------- data
heading('Database');

try {
    require_once __DIR__ . '/includes/db.php';
    $pdo = db();
    ok('connection', env('DB_USER', '?') . '@' . env('DB_HOST', '?') . '/' . env('DB_NAME', '?'));

    $expectedTables = ['users', 'subscriptions', 'matches', 'alerts',
                       'user_alert_views', 'login_attempts', 'paypal_webhook_events'];
    $found = $pdo->query('SHOW TABLES')->fetchAll(PDO::FETCH_COLUMN);
    $missing = array_diff($expectedTables, $found);

    if ($missing === []) {
        ok('schema', count($expectedTables) . ' tables present');
    } else {
        bad('schema', 'missing: ' . implode(', ', $missing),
            'Import sql/schema.sql through phpMyAdmin.');
    }

    $userCount = (int) $pdo->query('SELECT COUNT(*) FROM users')->fetchColumn();
    if ($userCount === 0) {
        ok('users table', 'empty, as expected on a fresh install');
    } else {
        $testAccount = (int) $pdo->query(
            "SELECT COUNT(*) FROM users WHERE email = 'test@oddssmart.local'"
        )->fetchColumn();
        if ($testAccount > 0) {
            bad('seed data', 'the development test account is present',
                'sql/seed.sql was imported into production. Delete that user — '
                . 'its password is published in the repository.');
        } else {
            ok('users table', $userCount . ' account(s)');
        }
    }
} catch (Throwable $e) {
    bad('connection', $e->getMessage(),
        'Check DB_HOST, DB_NAME, DB_USER and DB_PASS in .env.');
}

// ----------------------------------------------------------- runtime
heading('Runtime');

$sessionPath = session_save_path() ?: sys_get_temp_dir();
if (is_writable($sessionPath)) {
    ok('session storage writable', $sessionPath);
} else {
    bad('session storage writable', $sessionPath . ' is not writable',
        'Logins will fail silently. Set session.save_path to a writable directory.');
}

$storage = APP_ROOT . '/storage';
if (!is_dir($storage)) {
    warn('storage directory', 'absent', 'Only needed for the development mail log.');
} elseif (is_writable($storage)) {
    ok('storage directory writable', $storage);
} else {
    warn('storage directory writable', 'not writable', 'Harmless in production.');
}

if (function_exists('mail')) {
    ok('mail() available', 'verification emails can be sent');
} else {
    bad('mail() available', 'disabled',
        'Verification emails cannot be sent, so nobody can activate an account.');
}

// -------------------------------------------------------------- files
heading('Files and web server');

foreach (['.htaccess', 'index.php', 'login.php', 'dashboard.php',
          'api/alerts.php', 'api/paypal_webhook.php',
          'includes/.htaccess', 'assets/style.css'] as $file) {
    if (file_exists(__DIR__ . '/' . $file)) {
        ok("present: $file");
    } else {
        bad("present: $file", 'missing',
            $file === '.htaccess'
                ? 'FTP clients hide dotfiles. Without it you lose HTTPS forcing and the error pages.'
                : 'Re-upload it.');
    }
}

if (function_exists('apache_get_modules')) {
    $mods = apache_get_modules();
    foreach (['mod_rewrite' => 'HTTPS redirect',
              'mod_headers' => 'security headers'] as $mod => $why) {
        in_array($mod, $mods, true)
            ? ok("apache: $mod", $why)
            : warn("apache: $mod", "not detected — $why may not apply");
    }
} else {
    warn('apache modules', 'cannot be inspected under this SAPI',
         'Normal on LiteSpeed, which Hostinger often uses. Not a problem.');
}

// ------------------------------------------------------------- PayPal
heading('PayPal');

foreach (['PAYPAL_CLIENT_ID' => 'client id',
          'PAYPAL_SECRET' => 'secret',
          'PAYPAL_WEBHOOK_ID' => 'webhook id',
          'PAYPAL_PLAN_STARTER' => 'Starter plan id',
          'PAYPAL_PLAN_PRO' => 'Pro plan id'] as $key => $label) {
    env($key) !== null
        ? ok("configured: $label")
        : warn("configured: $label", 'not set', 'Needed before taking payments.');
}

$paypalEnv = env('PAYPAL_ENV', 'sandbox');
$paypalEnv === 'live'
    ? warn('PAYPAL_ENV', 'live — real money', 'Confirm sandbox testing is finished.')
    : ok('PAYPAL_ENV', $paypalEnv);

// -------------------------------------------------------------- verdict
heading('Result');
printf("\n  %d passed, %d failed, %d warnings\n\n", $pass, $fail, $warn);

if ($fail === 0) {
    echo "  Nothing blocking. Register a test account to confirm the\n";
    echo "  end-to-end flow, then DELETE THIS FILE.\n";
} else {
    echo "  Fix the failures above before opening the site to users.\n";
}
echo "\n  Delete setup-check.php when you are done with it.\n";
