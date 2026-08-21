<?php
/**
 * Account — plan, Telegram handle and password (spec section 6).
 *
 * Cancelling a subscription needs PayPal and arrives in build order
 * step 6; everything a user can change without touching billing is here.
 */
declare(strict_types=1);

require_once __DIR__ . '/includes/config.php';
require_once __DIR__ . '/includes/db.php';
require_once __DIR__ . '/includes/session.php';
require_once __DIR__ . '/includes/tiers.php';
require_once __DIR__ . '/includes/paypal.php';

$user = require_verified();

$errors  = [];
$notice  = null;

if ($_SERVER['REQUEST_METHOD'] === 'POST') {
    if ($err = csrf_guard()) {
        $errors[] = $err;
    } else {
        $action = (string) ($_POST['action'] ?? '');

        if ($action === 'profile') {
            $name     = trim((string) ($_POST['display_name'] ?? ''));
            $telegram = clean_telegram((string) ($_POST['telegram_handle'] ?? ''));

            if (mb_strlen($name) > 100) {
                $errors[] = 'Display name must be 100 characters or fewer.';
            }
            if ($telegram === false) {
                $errors[] = 'Telegram handle must be 5-32 letters, numbers or underscores.';
            }
            if (!$errors) {
                db_query(
                    'UPDATE users SET display_name = ?, telegram_handle = ? WHERE id = ?',
                    [($name !== '' ? $name : null), $telegram, $user['id']]
                );
                $notice = 'Your details have been saved.';
            }
        } elseif ($action === 'password') {
            $currentPw = (string) ($_POST['current_password'] ?? '');
            $newPw     = (string) ($_POST['new_password'] ?? '');
            $confirmPw = (string) ($_POST['confirm_password'] ?? '');

            $hash = (string) db_value('SELECT password_hash FROM users WHERE id = ?', [$user['id']]);

            if (!password_verify($currentPw, $hash)) {
                $errors[] = 'Your current password is not correct.';
            }
            if ($pwErr = password_problem($newPw)) {
                $errors[] = $pwErr;
            }
            if ($newPw !== $confirmPw) {
                $errors[] = 'The two new passwords do not match.';
            }
            if (!$errors) {
                db_query(
                    'UPDATE users SET password_hash = ? WHERE id = ?',
                    [password_hash($newPw, PASSWORD_BCRYPT), $user['id']]
                );
                // A password change should not leave an old session id in play.
                session_regenerate_id(true);
                $notice = 'Your password has been changed.';
            }
        }
    }
    // Re-read so the page reflects what was just written.
    $user = require_verified();
}

$tier   = current_tier();
$paid   = last_paid_subscription((int) $user['id']);
$rules  = tier_rules($tier);

$pageTitle = 'Account';
$pageDescription = 'Manage your OddsSmart plan, Telegram handle and password.';
$noIndex = true;
require __DIR__ . '/includes/header.php';
?>
<div class="account-page">
  <h1>Account</h1>

  <?php if ($notice !== null): ?>
    <div class="notice notice-success"><?= e($notice) ?></div>
  <?php endif; ?>
  <?php if ($errors): ?>
    <div class="notice notice-error">
      <ul><?php foreach ($errors as $err): ?><li><?= e($err) ?></li><?php endforeach; ?></ul>
    </div>
  <?php endif; ?>

  <section class="card account-card">
    <h2>Your plan</h2>
    <p class="plan-line">
      <span class="tier-chip tier-<?= e($tier) ?>"><?= e(tier_label($tier)) ?></span>
      <?php if (tier_is_paid($tier)): ?>
        <span class="plan-price">$<?= tier_price($tier) ?>/month</span>
      <?php else: ?>
        <span class="plan-price">Free</span>
      <?php endif; ?>
    </p>
    <p class="account-detail">
      <?php if ($rules['delay_minutes'] > 0): ?>
        Dashboard shows the last <?= (int) $rules['limit'] ?> alerts,
        <?= (int) $rules['delay_minutes'] ?> minutes after they fire.
      <?php else: ?>
        Dashboard shows the live feed with no delay.
      <?php endif; ?>
    </p>

    <?php if ($paid !== null && (int) $paid['is_current'] === 1 && $paid['current_period_end']): ?>
      <p class="account-detail">
        Renews on <?= e(date('j M Y', strtotime((string) $paid['current_period_end']))) ?>.
      </p>
    <?php elseif ($paid !== null): ?>
      <p class="account-detail">
        Your previous <?= e(tier_label($paid['tier'])) ?> plan is no longer active.
      </p>
    <?php endif; ?>

    <?php if (tier_rank($tier) < tier_rank('pro')): ?>
      <a class="btn btn-primary" href="/upgrade.php">
        <?= tier_is_paid($tier) ? 'Change plan' : 'Upgrade' ?>
      </a>
    <?php endif; ?>
    <?php if ($paid !== null && (int) $paid['is_current'] === 1
              && $paid['status'] !== 'cancelled'): ?>
      <div class="cancel-block">
        <button type="button" id="cancel-sub" class="btn btn-ghost">Cancel subscription</button>
        <p class="account-detail account-fine">
          Cancelling stops the renewal. Your
          <?= e(tier_label((string) $paid['tier'])) ?> access continues until
          <?= $paid['current_period_end']
                ? e(date('j M Y', strtotime((string) $paid['current_period_end'])))
                : 'the end of the paid period' ?>.
        </p>
        <p id="cancel-status" class="notice" hidden></p>
      </div>
    <?php elseif ($paid !== null && $paid['status'] === 'cancelled'
                  && (int) $paid['is_current'] === 1): ?>
      <p class="account-detail account-fine">
        This plan is cancelled and will not renew. Access continues until
        <?= e(date('j M Y', strtotime((string) $paid['current_period_end']))) ?>.
      </p>
    <?php endif; ?>
  </section>

  <section class="card account-card">
    <h2>Your details</h2>
    <p class="account-detail">Signed in as <strong><?= e($user['email']) ?></strong></p>
    <form method="post" action="/account.php">
      <?= csrf_field() ?>
      <input type="hidden" name="action" value="profile">
      <div class="field">
        <label for="display_name">Display name</label>
        <input type="text" id="display_name" name="display_name"
               value="<?= e((string) $user['display_name']) ?>" maxlength="100">
      </div>
      <div class="field">
        <label for="telegram_handle">Telegram handle</label>
        <input type="text" id="telegram_handle" name="telegram_handle"
               value="<?= e((string) $user['telegram_handle']) ?>"
               placeholder="@yourhandle" maxlength="33">
        <p class="hint">Used to match you to the alerts group.</p>
      </div>
      <button type="submit" class="btn btn-primary">Save details</button>
    </form>
  </section>

  <section class="card account-card">
    <h2>Change password</h2>
    <form method="post" action="/account.php">
      <?= csrf_field() ?>
      <input type="hidden" name="action" value="password">
      <div class="field">
        <label for="current_password">Current password</label>
        <input type="password" id="current_password" name="current_password"
               required autocomplete="current-password">
      </div>
      <div class="field">
        <label for="new_password">New password</label>
        <input type="password" id="new_password" name="new_password"
               required autocomplete="new-password" minlength="<?= PASSWORD_MIN_LENGTH ?>">
        <p class="hint">At least <?= PASSWORD_MIN_LENGTH ?> characters.</p>
      </div>
      <div class="field">
        <label for="confirm_password">Confirm new password</label>
        <input type="password" id="confirm_password" name="confirm_password"
               required autocomplete="new-password">
      </div>
      <button type="submit" class="btn btn-primary">Change password</button>
    </form>
  </section>
</div>

<script>
  window.ODDSSMART_ACCOUNT = { csrf: <?= json_encode(csrf_token(), JSON_HEX_TAG | JSON_HEX_AMP) ?> };
</script>
<script src="/assets/account.js" defer></script>
<?php require __DIR__ . '/includes/footer.php'; ?>
