<?php
/**
 * Email verification via token link, plus the "waiting for verification"
 * screen with a resend button. Spec sections 6 and 7.
 */
declare(strict_types=1);

require_once __DIR__ . '/includes/config.php';
require_once __DIR__ . '/includes/db.php';
require_once __DIR__ . '/includes/session.php';
require_once __DIR__ . '/includes/mailer.php';

$state   = null;                 // verified | pending | invalid | resent
$devLink = null;

// How hard the resend button may be leaned on. Anyone who registers an
// address they do not own still gets a session for the unverified account
// (they need one to resend), so without these limits the button is a mail
// bomb pointed at whoever really owns the address.
const RESEND_COOLDOWN_SECONDS = 60;
const RESEND_MAX_PER_HOUR     = 5;

$throttleError = null;

// --- Resend, for a logged-in but still-unverified user ----------------
if ($_SERVER['REQUEST_METHOD'] === 'POST' && ($_POST['action'] ?? '') === 'resend') {
    if ($err = csrf_guard()) {
        $state = 'invalid';
    } else {
        $user = current_user();
        if ($user === null || (int) $user['email_verified'] === 1) {
            $state = 'verified';
        } else {
            $timing = db_one(
                'SELECT verify_send_count,
                        TIMESTAMPDIFF(SECOND, verify_sent_at, UTC_TIMESTAMP()) AS since_last
                   FROM users WHERE id = ?',
                [$user['id']]
            );
            $sinceLast = $timing['since_last'];      // null when never sent
            $sentCount = (int) ($timing['verify_send_count'] ?? 0);
            $windowOpen = $sinceLast !== null && (int) $sinceLast < 3600;

            if ($sinceLast !== null && (int) $sinceLast < RESEND_COOLDOWN_SECONDS) {
                $wait = RESEND_COOLDOWN_SECONDS - (int) $sinceLast;
                $throttleError = 'Please wait ' . $wait . ' more second'
                               . ($wait === 1 ? '' : 's') . ' before requesting another link.';
                $state = 'pending';
            } elseif ($windowOpen && $sentCount >= RESEND_MAX_PER_HOUR) {
                $throttleError = 'Too many verification emails requested. Try again in an hour.';
                $state = 'pending';
            } else {
                $token = bin2hex(random_bytes(32));
                db_query(
                    'UPDATE users
                        SET verify_token      = ?,
                            verify_sent_at    = UTC_TIMESTAMP(),
                            verify_send_count = ?
                      WHERE id = ?',
                    [$token, $windowOpen ? $sentCount + 1 : 1, $user['id']]
                );
                send_verification_email($user['email'], (string) $user['display_name'], $token);
                if (IS_DEV) {
                    $devLink = verify_link($token);
                }
                $state = 'resent';
            }
        }
    }
}

// --- Token arriving from the emailed link -----------------------------
if ($state === null && isset($_GET['token'])) {
    $token = (string) $_GET['token'];

    // Tokens are 64 hex chars; anything else cannot match, so reject it
    // without touching the database.
    if (preg_match('/^[a-f0-9]{64}$/', $token) !== 1) {
        $state = 'invalid';
    } else {
        $user = db_one(
            'SELECT id, email_verified FROM users WHERE verify_token = ?',
            [$token]
        );
        if ($user === null) {
            $state = 'invalid';
        } else {
            // Single-use: clearing the token stops the link being replayed.
            db_query(
                'UPDATE users SET email_verified = 1, verify_token = NULL WHERE id = ?',
                [$user['id']]
            );
            $state = 'verified';
        }
    }
}

if ($state === null) {
    $state = isset($_GET['pending']) ? 'pending' : 'invalid';
}

$currentUser = is_logged_in() ? current_user() : null;

$pageTitle = 'Verify your email';
$pageDescription = 'Confirm your email address to unlock your OddsSmart dashboard.';
$noIndex = true;
require __DIR__ . '/includes/header.php';
?>
<div class="card auth-card">
<?php if ($state === 'verified'): ?>
  <h1>Email confirmed</h1>
  <div class="notice notice-success">
    Your address is verified and your dashboard is unlocked.
  </div>
  <?php if ($currentUser !== null): ?>
    <a class="btn btn-primary btn-block" href="/dashboard.php">Go to dashboard</a>
  <?php else: ?>
    <a class="btn btn-primary btn-block" href="/login.php?registered=1">Log in</a>
  <?php endif; ?>

<?php elseif ($state === 'resent' || $state === 'pending'): ?>
  <h1>Confirm your email</h1>
  <?php if ($state === 'resent'): ?>
    <div class="notice notice-success">A fresh verification link is on its way.</div>
  <?php elseif ($throttleError !== null): ?>
    <div class="notice notice-error"><?= e($throttleError) ?></div>
  <?php else: ?>
    <div class="notice notice-info">
      Your dashboard unlocks once you confirm your email address.
      Check your inbox — and your spam folder.
    </div>
  <?php endif; ?>

  <?php if ($devLink !== null): ?>
    <div class="notice notice-info">
      <strong>Development mode</strong> — verification link:
      <a class="dev-link" href="<?= e($devLink) ?>"><?= e($devLink) ?></a>
    </div>
  <?php endif; ?>

  <?php if ($currentUser !== null && (int) $currentUser['email_verified'] !== 1): ?>
    <form method="post" action="/verify.php">
      <?= csrf_field() ?>
      <input type="hidden" name="action" value="resend">
      <button type="submit" class="btn btn-ghost btn-block">Resend the link</button>
    </form>
    <p class="form-foot">Sending to <strong><?= e($currentUser['email']) ?></strong></p>
  <?php else: ?>
    <p class="form-foot"><a href="/login.php">Log in</a> to resend the link.</p>
  <?php endif; ?>

<?php else: ?>
  <h1>Link not valid</h1>
  <div class="notice notice-error">
    That verification link is invalid or has already been used.
  </div>
  <?php if ($currentUser !== null): ?>
    <form method="post" action="/verify.php">
      <?= csrf_field() ?>
      <input type="hidden" name="action" value="resend">
      <button type="submit" class="btn btn-primary btn-block">Send a new link</button>
    </form>
  <?php else: ?>
    <p class="form-foot"><a href="/login.php">Log in</a> to request a new link.</p>
  <?php endif; ?>
<?php endif; ?>
</div>
<?php require __DIR__ . '/includes/footer.php'; ?>
