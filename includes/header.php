<?php
/**
 * Shared page header. Set $pageTitle before including.
 */
if (!defined('ODDSSMART')) {
    http_response_code(403);
    exit('Direct access denied.');
}
$navUser = is_logged_in() ? current_user() : null;
?>
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title><?= e($pageTitle ?? APP_NAME) ?> · <?= e(APP_NAME) ?></title>
<meta name="description" content="<?= e($pageDescription ?? DEFAULT_DESCRIPTION) ?>">
<meta name="theme-color" content="#0d1117">
<meta name="color-scheme" content="dark">
<?php if (!empty($noIndex)): ?>
  <meta name="robots" content="noindex, nofollow">
<?php endif; ?>
<meta property="og:type" content="website">
<meta property="og:site_name" content="<?= e(APP_NAME) ?>">
<meta property="og:title" content="<?= e($pageTitle ?? APP_NAME) ?>">
<meta property="og:description" content="<?= e($pageDescription ?? DEFAULT_DESCRIPTION) ?>">
<link rel="stylesheet" href="/assets/style.css">
</head>
<body>
<a class="skip-link" href="#main">Skip to content</a>
<header class="site-header">
  <div class="wrap header-inner">
    <a class="brand" href="/">
      <span class="brand-mark" aria-hidden="true">◈</span><?= e(APP_NAME) ?>
    </a>
    <nav class="site-nav">
      <?php if ($navUser !== null): ?>
        <a href="/dashboard.php">Dashboard</a>
        <a href="/account.php">Account</a>
        <span class="tier-chip tier-<?= e($navUser['tier']) ?>"><?= e(ucfirst($navUser['tier'])) ?></span>
        <a class="btn btn-ghost" href="/logout.php">Log out</a>
      <?php else: ?>
        <a href="/#pricing">Pricing</a>
        <a href="/login.php">Log in</a>
        <a class="btn btn-primary" href="/register.php">Get started</a>
      <?php endif; ?>
    </nav>
  </div>
</header>
<main class="wrap" id="main">
