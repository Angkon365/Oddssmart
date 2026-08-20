<?php
/**
 * Error pages (spec section 9, step 8).
 *
 * One template for every HTTP error, wired up through .htaccess
 * ErrorDocument so a missing page or a server fault still arrives inside
 * the site rather than as Apache's bare default.
 *
 * Deliberately does not touch the database: a 500 is quite often the
 * database being unreachable, and an error page that itself errors is
 * how a small outage becomes a blank white screen.
 */
declare(strict_types=1);

require_once __DIR__ . '/includes/config.php';

$code = (int) ($_GET['code'] ?? 0);

// REDIRECT_STATUS is what Apache sets when it hands off to ErrorDocument.
if ($code === 0) {
    $code = (int) ($_SERVER['REDIRECT_STATUS'] ?? 404);
}

$pages = [
    400 => ['Bad request',        'That request could not be understood. Check the address and try again.'],
    401 => ['Please log in',      'You need to be logged in to see that page.'],
    403 => ['Not allowed',        'You do not have access to that page.'],
    404 => ['Page not found',     'That page does not exist. It may have moved, or the link may be wrong.'],
    405 => ['Method not allowed', 'That action is not available on this page.'],
    429 => ['Too many requests',  'You have made a lot of requests in a short time. Please wait a moment.'],
    500 => ['Something broke',    'Something went wrong on our end. It has been logged and we are looking at it.'],
    502 => ['Service unavailable','We could not reach part of the service. Please try again shortly.'],
    503 => ['Temporarily down',   'The service is briefly unavailable. Please try again in a minute.'],
];

if (!isset($pages[$code])) {
    $code = 500;
}
[$heading, $message] = $pages[$code];

http_response_code($code);
header('Content-Type: text/html; charset=utf-8');
header('X-Content-Type-Options: nosniff');
header('X-Frame-Options: DENY');

/** Minimal escaper — session.php's e() is not loaded here on purpose. */
function esc(string $value): string
{
    return htmlspecialchars($value, ENT_QUOTES | ENT_SUBSTITUTE, 'UTF-8');
}
?>
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title><?= esc($heading) ?> · <?= esc(APP_NAME) ?></title>
<meta name="robots" content="noindex">
<meta name="theme-color" content="#0d1117">
<link rel="stylesheet" href="/assets/style.css">
</head>
<body>
<header class="site-header">
  <div class="wrap header-inner">
    <a class="brand" href="/"><span class="brand-mark" aria-hidden="true">◈</span><?= esc(APP_NAME) ?></a>
  </div>
</header>
<main class="wrap">
  <div class="error-page">
    <p class="error-code"><?= esc((string) $code) ?></p>
    <h1><?= esc($heading) ?></h1>
    <p class="error-message"><?= esc($message) ?></p>
    <div class="error-actions">
      <a class="btn btn-primary" href="/">Back to the home page</a>
      <?php if (in_array($code, [401, 403], true)): ?>
        <a class="btn btn-ghost" href="/login.php">Log in</a>
      <?php else: ?>
        <a class="btn btn-ghost" href="/dashboard.php">Go to the dashboard</a>
      <?php endif; ?>
    </div>
  </div>
</main>
<footer class="site-footer">
  <div class="wrap"><p>&copy; <?= date('Y') ?> <?= esc(APP_NAME) ?>.</p></div>
</footer>
</body>
</html>
