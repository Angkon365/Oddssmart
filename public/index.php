<?php
/**
 * Landing page — the pitch, how it works, pricing, Telegram link.
 * Spec section 6 (public pages) and section 8 (tiers).
 */
declare(strict_types=1);

require_once __DIR__ . '/includes/config.php';
require_once __DIR__ . '/includes/db.php';
require_once __DIR__ . '/includes/session.php';

$telegramUrl = env('TELEGRAM_GROUP_URL', '');

$pageTitle = 'Red-card odds-drop alerts for football';
$pageDescription = 'When a team goes down to ten men, bookmaker odds swing within seconds. '
                 . 'OddsSmart watches every live football match and alerts you to the drop '
                 . 'before the market settles. Free Telegram group, real-time paid dashboard.';
require __DIR__ . '/includes/header.php';
?>

<section class="hero">
  <p class="eyebrow">Live football · in-play signal</p>
  <h1>When a red card lands,<br>the odds move before the market does.</h1>
  <p class="lede">
    A sending-off is the sharpest in-play swing in football. Prices on the
    ten-man side lengthen within seconds — and for a short window, before the
    market settles, that gap is value. OddsSmart watches every live match and
    tells you the moment it happens.
  </p>
  <div class="hero-cta">
    <a class="btn btn-primary btn-lg" href="/register.php">Start free</a>
    <?php if ($telegramUrl !== ''): ?>
      <a class="btn btn-ghost btn-lg" href="<?= e($telegramUrl) ?>" rel="noopener" target="_blank">
        Join the free Telegram group
      </a>
    <?php endif; ?>
  </div>
  <p class="hero-note">No card required for the free tier.</p>
</section>

<section class="alert-demo" aria-label="Example alert">
  <div class="demo-card">
    <div class="demo-head">
      <span class="demo-badge">RED CARD DROP</span>
      <span class="demo-time">58'</span>
    </div>
    <p class="demo-match">Brighton <span>1 - 1</span> Aston Villa</p>
    <p class="demo-league">Premier League</p>
    <p class="demo-detail">
      Away team red card (56') — Aston Villa win odds drifted
      <span class="odds-before">3.10</span>
      <span class="odds-arrow">&rarr;</span>
      <span class="odds-after">4.75</span>
      <span class="odds-delta">+53%</span>
    </p>
  </div>
</section>

<section class="how" id="how">
  <h2>How it works</h2>
  <ol class="steps">
    <li>
      <span class="step-n">1</span>
      <h3>We watch the odds</h3>
      <p>Every live football match is polled continuously, tracking how each side's price moves minute to minute.</p>
    </li>
    <li>
      <span class="step-n">2</span>
      <h3>We catch the drop</h3>
      <p>When a price lengthens sharply, we cross-check the match feed for a red card in the same window.</p>
    </li>
    <li>
      <span class="step-n">3</span>
      <h3>You get the alert</h3>
      <p>Drop plus red card means it is the real signal, not noise. It hits your dashboard and Telegram immediately.</p>
    </li>
  </ol>
</section>

<section class="pricing" id="pricing">
  <h2>Pricing</h2>
  <p class="section-sub">Start free. Upgrade when the alerts start paying for themselves.</p>

  <div class="plans">
    <div class="plan">
      <h3>Free</h3>
      <p class="price">$0<span>/mo</span></p>
      <ul>
        <li>Telegram group access</li>
        <li>Dashboard: last 3 alerts</li>
        <li>10-minute delay</li>
        <li class="muted">No real-time alerts</li>
      </ul>
      <a class="btn btn-ghost btn-block" href="/register.php">Create account</a>
    </div>

    <div class="plan plan-featured">
      <span class="plan-flag">Most popular</span>
      <h3>Starter</h3>
      <p class="price">$25<span>/mo</span></p>
      <ul>
        <li>Real-time dashboard alerts</li>
        <li>Full alert history</li>
        <li>Football coverage</li>
        <li>Email alerts</li>
      </ul>
      <a class="btn btn-primary btn-block" href="/register.php">Get Starter</a>
    </div>

    <div class="plan">
      <h3>Pro</h3>
      <p class="price">$59<span>/mo</span></p>
      <ul>
        <li>Everything in Starter</li>
        <li>Priority delivery</li>
        <li>Advanced filters</li>
        <li>Cricket when it lands</li>
      </ul>
      <a class="btn btn-ghost btn-block" href="/register.php">Get Pro</a>
    </div>
  </div>
</section>

<?php if ($telegramUrl !== ''): ?>
<section class="cta-band">
  <h2>See the alerts before you pay for them</h2>
  <p>The free Telegram group gets a sample of every day's red-card drops.</p>
  <a class="btn btn-primary btn-lg" href="<?= e($telegramUrl) ?>" rel="noopener" target="_blank">
    Join the Telegram group
  </a>
</section>
<?php endif; ?>

<?php require __DIR__ . '/includes/footer.php'; ?>
