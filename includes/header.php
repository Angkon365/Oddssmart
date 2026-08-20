<?php
/**
 * Shared page header. Set $pageTitle before including.
 */
if (!defined('ODDSHAWK')) {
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
<link rel="stylesheet" href="/assets/style.css">
</head>
<body>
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
<main class="wrap">
