<?php
/**
 * Login — password_verify, session regeneration, rate limiting.
 * Spec sections 6 and 7.
 */
declare(strict_types=1);

require_once __DIR__ . '/includes/config.php';
require_once __DIR__ . '/includes/db.php';
require_once __DIR__ . '/includes/session.php';

if (is_logged_in()) {
    redirect('/dashboard.php');
}

/**
 * Only allow redirects to a local path, so ?next= cannot be used to
 * bounce a freshly-logged-in user off to an attacker's site.
 */
function safe_next(?string $raw): string
{
    $next = (string) ($raw ?? '');
    if ($next === '' || $next[0] !== '/' || str_starts_with($next, '//')) {
        return '/dashboard.php';
    }
    return $next;
}

$next   = safe_next($_GET['next'] ?? ($_POST['next'] ?? null));
$error  = null;
$email  = '';
$notice = null;

if (isset($_GET['registered'])) {
    $notice = 'Account confirmed. Log in to reach your dashboard.';
} elseif (isset($_GET['loggedout'])) {
    $notice = 'You have been logged out.';
}

if ($_SERVER['REQUEST_METHOD'] === 'POST') {
    if ($err = csrf_guard()) {
        $error = $err;
    } else {
        $email    = (string) ($_POST['email'] ?? '');
        $password = (string) ($_POST['password'] ?? '');
        $lookup   = clean_email($email) ?? mb_strtolower(trim($email));

        if ($lookup === '' || $password === '') {
            $error = 'Enter your email address and password.';
        } elseif (login_is_locked($lookup)) {
            $mins  = login_lock_remaining_mins($lookup);
            $error = 'Too many failed attempts. Try again in ' . $mins
                   . ' minute' . ($mins === 1 ? '' : 's') . '.';
        } else {
            $user = db_one(
                'SELECT id, password_hash, email_verified FROM users WHERE email = ?',
                [$lookup]
            );

            // Always run a hash comparison, even when the account does not
            // exist, so response timing does not reveal which emails are
            // registered.
            $storedHash = $user['password_hash']
                ?? '$2y$12$usesomesillystringfooobarbazquxquuxcorgegraultgarplyw';
            $ok = password_verify($password, $storedHash) && $user !== null;

            if (!$ok) {
                record_failed_login($lookup);
                $remaining = LOGIN_MAX_ATTEMPTS - failed_login_count($lookup);
                $error = 'Invalid email or password.';
                if ($remaining > 0 && $remaining <= 2) {
                    $error .= ' ' . $remaining . ' attempt' . ($remaining === 1 ? '' : 's')
                            . ' left before this account is locked for '
                            . LOGIN_LOCKOUT_MINS . ' minutes.';
                }
            } else {
                clear_failed_logins($lookup);

                // Re-hash if PHP's default cost has moved on since signup.
                if (password_needs_rehash($storedHash, PASSWORD_BCRYPT)) {
                    db_query(
                        'UPDATE users SET password_hash = ? WHERE id = ?',
                        [password_hash($password, PASSWORD_BCRYPT), $user['id']]
                    );
                }

                login_user((int) $user['id']);

                // Email verification gates the dashboard (spec section 7).
                if ((int) $user['email_verified'] !== 1) {
                    redirect('/verify.php?pending=1');
                }
                redirect($next);
            }
        }
    }
}

$pageTitle = 'Log in';
require __DIR__ . '/includes/header.php';
?>
<div class="card auth-card">
  <h1>Log in</h1>
  <p class="auth-sub">Back to your live alert feed.</p>

  <?php if ($notice !== null): ?>
    <div class="notice notice-success"><?= e($notice) ?></div>
  <?php endif; ?>
  <?php if ($error !== null): ?>
    <div class="notice notice-error"><?= e($error) ?></div>
  <?php endif; ?>

  <form method="post" action="/login.php" novalidate>
    <?= csrf_field() ?>
    <input type="hidden" name="next" value="<?= e($next) ?>">
    <div class="field">
      <label for="email">Email address</label>
      <input type="email" id="email" name="email" value="<?= e($email) ?>"
             required autocomplete="email" maxlength="255">
    </div>
    <div class="field">
      <label for="password">Password</label>
      <input type="password" id="password" name="password" required
             autocomplete="current-password">
    </div>
    <button type="submit" class="btn btn-primary btn-block">Log in</button>
  </form>
  <p class="form-foot">No account yet? <a href="/register.php">Create one</a></p>
</div>
<?php require __DIR__ . '/includes/footer.php'; ?>
