<?php
/**
 * Upgrade — the tier comparison and the choice of plan (spec section 8).
 *
 * The plans and their contents come from includes/tiers.php, the same
 * source the dashboard gates on, so this page cannot promise something
 * the feed does not deliver. PayPal's subscribe buttons replace the
 * placeholder actions in build order step 6.
 */
declare(strict_types=1);

require_once __DIR__ . '/includes/config.php';
require_once __DIR__ . '/includes/db.php';
require_once __DIR__ . '/includes/session.php';
require_once __DIR__ . '/includes/tiers.php';
require_once __DIR__ . '/includes/paypal.php';

$user    = require_verified();
$current = current_tier();
$lapsed  = last_paid_subscription((int) $user['id']);

// Checkout only renders when PayPal is actually configured. Half-set
// credentials would otherwise produce buttons that fail on click.
$checkoutReady = paypal_is_configured()
    && (paypal_plan_id('starter') !== null || paypal_plan_id('pro') !== null);

$pageTitle = 'Upgrade';
$pageDescription = 'Compare the Free, Starter and Pro plans and switch to real-time alerts.';
$noIndex = true;
require __DIR__ . '/includes/header.php';
?>
<div class="upgrade-page">
  <h1>Choose your plan</h1>
  <p class="section-sub">
    You are on the <strong><?= e(tier_label($current)) ?></strong> plan.
    <?php if (tier_is_delayed($current)): ?>
      Upgrading switches your dashboard from the delayed sample to the live feed.
    <?php else: ?>
      Your dashboard is on the live feed.
    <?php endif; ?>
  </p>

  <?php if ($lapsed !== null && (int) $lapsed['is_current'] !== 1): ?>
    <div class="notice notice-info">
      Your previous <?= e(tier_label($lapsed['tier'])) ?> plan
      <?= $lapsed['status'] === 'cancelled' ? 'was cancelled' : 'is no longer active' ?>.
      Picking a plan below starts a new subscription.
    </div>
  <?php endif; ?>

  <div class="plans">
    <?php foreach (TIER_ORDER as $tier): ?>
      <?php
        $meta      = TIER_META[$tier];
        $isCurrent = $tier === $current;
        $isDown    = tier_rank($tier) < tier_rank($current);
        $featured  = $tier === 'starter';
      ?>
      <div class="plan<?= $featured ? ' plan-featured' : '' ?><?= $isCurrent ? ' plan-current' : '' ?>">
        <?php if ($isCurrent): ?>
          <span class="plan-flag plan-flag-current">Your plan</span>
        <?php elseif ($featured): ?>
          <span class="plan-flag">Most popular</span>
        <?php endif; ?>

        <h3><?= e($meta['label']) ?></h3>
        <p class="price">
          $<?= (int) $meta['price'] ?><span>/mo</span>
        </p>
        <p class="plan-blurb"><?= e($meta['blurb']) ?></p>

        <ul>
          <?php foreach ($meta['features'] as $feature): ?>
            <li><?= e($feature) ?></li>
          <?php endforeach; ?>
          <?php foreach ($meta['missing'] as $missing): ?>
            <li class="muted"><?= e($missing) ?></li>
          <?php endforeach; ?>
        </ul>

        <?php if ($isCurrent): ?>
          <span class="btn btn-ghost btn-block plan-btn-disabled">Current plan</span>
        <?php elseif ($isDown): ?>
          <span class="btn btn-ghost btn-block plan-btn-disabled">Included in your plan</span>
        <?php elseif ($checkoutReady && paypal_plan_id($tier) !== null): ?>
          <div class="paypal-button"
               id="paypal-<?= e($tier) ?>"
               data-plan-id="<?= e((string) paypal_plan_id($tier)) ?>"
               data-tier="<?= e($tier) ?>"></div>
        <?php else: ?>
          <span class="btn btn-primary btn-block plan-btn-disabled">
            Choose <?= e($meta['label']) ?>
          </span>
        <?php endif; ?>
      </div>
    <?php endforeach; ?>
  </div>

  <div id="checkout-status" class="notice" hidden></div>

  <?php if (!$checkoutReady): ?>
    <div class="notice notice-info" style="margin-top:26px">
      <strong>Checkout is not connected.</strong>
      Set PAYPAL_CLIENT_ID, PAYPAL_SECRET and the plan ids in
      <code>.env</code> to enable the subscribe buttons. See DEPLOYMENT.md.
    </div>
  <?php endif; ?>
</div>

<?php if ($checkoutReady): ?>
  <script>
    window.ODDSSMART_CHECKOUT = {
      csrf: <?= json_encode(csrf_token(), JSON_HEX_TAG | JSON_HEX_AMP) ?>,
      userId: <?= (int) $user['id'] ?>
    };
  </script>
  <script src="https://www.paypal.com/sdk/js?client-id=<?= e(rawurlencode((string) env('PAYPAL_CLIENT_ID'))) ?>&vault=true&intent=subscription&currency=USD"
          data-sdk-integration-source="button-factory"></script>
  <script src="/assets/checkout.js" defer></script>
<?php endif; ?>
<?php require __DIR__ . '/includes/footer.php'; ?>
