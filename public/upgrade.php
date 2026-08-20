<?php
/**
 * Upgrade — placeholder.
 * Build order step 6 replaces this with the PayPal subscribe buttons.
 */
declare(strict_types=1);

require_once __DIR__ . '/includes/config.php';
require_once __DIR__ . '/includes/db.php';
require_once __DIR__ . '/includes/session.php';

$user = require_verified();

$pageTitle = 'Upgrade';
require __DIR__ . '/includes/header.php';
?>
<div class="card auth-card">
  <h1>Upgrade</h1>
  <p class="auth-sub">You are currently on the <strong><?= e(current_tier()) ?></strong> tier.</p>
  <div class="notice notice-info">
    PayPal checkout arrives in build order step 6. Pricing is on the
    <a href="/#pricing">home page</a> in the meantime.
  </div>
</div>
<?php require __DIR__ . '/includes/footer.php'; ?>
