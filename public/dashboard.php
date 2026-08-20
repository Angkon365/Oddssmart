<?php
/**
 * Dashboard — placeholder.
 *
 * Build order step 4 fills this in with the live alert feed and the
 * api/alerts.php polling. For now it exists so the step 2 auth guards
 * have a real destination to protect.
 */
declare(strict_types=1);

require_once __DIR__ . '/includes/config.php';
require_once __DIR__ . '/includes/db.php';
require_once __DIR__ . '/includes/session.php';

$user = require_verified();

$pageTitle = 'Dashboard';
require __DIR__ . '/includes/header.php';
?>
<div class="card" style="margin-top:32px">
  <h1>Welcome back<?= $user['display_name'] ? ', ' . e($user['display_name']) : '' ?></h1>
  <p class="auth-sub">
    You are signed in as <strong><?= e($user['email']) ?></strong>
    on the <strong><?= e($user['tier']) ?></strong> tier.
  </p>
  <div class="notice notice-info">
    The live alert feed arrives in build order step 4.
  </div>
</div>
<?php require __DIR__ . '/includes/footer.php'; ?>
