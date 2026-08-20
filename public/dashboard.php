<?php
/**
 * Dashboard — the live alert feed (spec section 6).
 *
 * The first paint is rendered server-side so the feed is readable without
 * JavaScript and there is no empty flash on load; assets/dashboard.js then
 * polls api/alerts.php every 30 seconds and re-renders in place.
 */
declare(strict_types=1);

require_once __DIR__ . '/includes/config.php';
require_once __DIR__ . '/includes/db.php';
require_once __DIR__ . '/includes/session.php';
require_once __DIR__ . '/includes/alerts.php';

$user = require_verified();
$tier = current_tier();

$rules  = tier_rules($tier);
$alerts = fetch_alerts_for_user((int) $user['id'], $tier);
$hidden = hidden_alert_count((int) $user['id'], $tier);

// Someone whose plan ran out should be told, not quietly demoted.
$lapsed    = last_paid_subscription((int) $user['id']);
$showLapse = $lapsed !== null && (int) $lapsed['is_current'] !== 1;

// Same rule as the polling endpoint: what has been shown is now seen.
mark_alerts_seen((int) $user['id'], array_column($alerts, 'id'));

$pageTitle = 'Dashboard';
$pageDescription = 'Your live feed of red-card odds drops.';
$noIndex = true;
require __DIR__ . '/includes/header.php';
?>
<div class="dash-head">
  <div>
    <h1>Live alerts</h1>
    <p class="dash-sub">
      <?php if ($rules['delay_minutes'] > 0): ?>
        Free tier — the last <?= (int) $rules['limit'] ?> alerts, shown
        <?= (int) $rules['delay_minutes'] ?> minutes after they fire.
      <?php else: ?>
        Real-time feed. New alerts appear here the moment they fire.
      <?php endif; ?>
    </p>
  </div>
  <div class="dash-status">
    <span class="live-dot" id="live-dot" aria-hidden="true"></span>
    <span id="feed-status">Updated just now</span>
  </div>
</div>

<?php if ($showLapse): ?>
  <div class="notice notice-error lapse-notice">
    <strong>Your <?= e(tier_label($lapsed['tier'])) ?> plan is no longer active</strong>
    <?php if ($lapsed['status'] === 'past_due'): ?>
      — the last payment did not go through, so you are back on the free feed.
    <?php elseif ($lapsed['status'] === 'cancelled'): ?>
      — it was cancelled, so you are back on the free feed.
    <?php else: ?>
      — it ended on
      <?= e(date('j M Y', strtotime((string) $lapsed['current_period_end']))) ?>,
      so you are back on the free feed.
    <?php endif; ?>
    <a href="/upgrade.php">Reactivate</a>
  </div>
<?php endif; ?>

<?php if ($rules['delay_minutes'] > 0): ?>
  <div class="upgrade-banner" id="upgrade-banner">
    <div>
      <strong>You are on the delayed feed.</strong>
      <?php if ($hidden > 0): ?>
        <span id="hidden-count-text">
          <?= (int) $hidden ?> alert<?= $hidden === 1 ? '' : 's' ?>
          from the last 24 hours <?= $hidden === 1 ? 'is' : 'are' ?> hidden from this view.
        </span>
      <?php else: ?>
        <span id="hidden-count-text">Starter and Pro see every alert the moment it fires.</span>
      <?php endif; ?>
    </div>
    <a class="btn btn-primary" href="/upgrade.php">Upgrade</a>
  </div>
<?php endif; ?>

<div id="alert-feed" class="alert-feed" data-tier="<?= e($tier) ?>">
  <?php if ($alerts === []): ?>
    <div class="empty-state" id="empty-state">
      <p class="empty-title">No alerts yet</p>
      <p>
        Red cards are rare — a quiet feed is normal between fixtures.
        This page updates itself, so leave it open during matches.
      </p>
    </div>
  <?php else: ?>
    <?php foreach ($alerts as $alert): ?>
      <?php
        $delta = odds_delta($alert['odds_before'], $alert['odds_after']);
      ?>
      <article class="alert-card<?= $alert['is_new'] ? ' is-new' : '' ?>"
               data-alert-id="<?= (int) $alert['id'] ?>">
        <div class="alert-top">
          <span class="alert-badge">RED CARD DROP</span>
          <span class="alert-age" data-fired-at="<?= e($alert['fired_at']) ?>">
            <?= e(relative_time($alert['age_seconds'])) ?>
          </span>
        </div>
        <p class="alert-match">
          <?= e($alert['home_team']) ?>
          <span class="alert-score"><?= e($alert['score'] ?? '') ?></span>
          <?= e($alert['away_team']) ?>
        </p>
        <p class="alert-meta">
          <?= e($alert['league'] ?? '') ?>
          <?php if ($alert['minute'] !== null): ?>
            · <?= (int) $alert['minute'] ?>'
          <?php endif; ?>
        </p>
        <?php if ($alert['trigger_detail'] !== null && $alert['trigger_detail'] !== ''): ?>
          <p class="alert-detail"><?= e($alert['trigger_detail']) ?></p>
        <?php endif; ?>
        <?php if ($alert['odds_before'] !== null && $alert['odds_after'] !== null): ?>
          <p class="alert-odds">
            <span class="odds-before"><?= e(number_format($alert['odds_before'], 2)) ?></span>
            <span class="odds-arrow">&rarr;</span>
            <span class="odds-after"><?= e(number_format($alert['odds_after'], 2)) ?></span>
            <?php if ($delta !== null): ?>
              <span class="odds-delta"><?= e($delta) ?></span>
            <?php endif; ?>
          </p>
        <?php endif; ?>
      </article>
    <?php endforeach; ?>
  <?php endif; ?>
</div>

<noscript>
  <p class="notice notice-info" style="margin-top:20px">
    JavaScript is off, so this feed will not refresh on its own.
    Reload the page to see new alerts.
  </p>
</noscript>

<script src="/assets/dashboard.js" defer></script>
<?php require __DIR__ . '/includes/footer.php'; ?>
