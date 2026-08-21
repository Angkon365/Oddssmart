<?php
/**
 * Registration — email + password, bcrypt hashed, verification email sent.
 * Spec sections 6 and 7.
 */
declare(strict_types=1);

require_once __DIR__ . '/includes/config.php';
require_once __DIR__ . '/includes/db.php';
require_once __DIR__ . '/includes/session.php';
require_once __DIR__ . '/includes/mailer.php';

if (is_logged_in()) {
    redirect('/dashboard.php');
}

$errors   = [];
$done     = false;
$devLink  = null;                       // shown in development only
$email    = '';
$name     = '';
$telegram = '';

if ($_SERVER['REQUEST_METHOD'] === 'POST') {
    if ($err = csrf_guard()) {
        $errors[] = $err;
    } else {
        $email     = (string) ($_POST['email'] ?? '');
        $name      = trim((string) ($_POST['display_name'] ?? ''));
        $telegram  = (string) ($_POST['telegram_handle'] ?? '');
        $password  = (string) ($_POST['password'] ?? '');
        $confirm   = (string) ($_POST['password_confirm'] ?? '');

        $cleanEmail = clean_email($email);
        if ($cleanEmail === null) {
            $errors[] = 'Enter a valid email address.';
        }
        if ($pwErr = password_problem($password)) {
            $errors[] = $pwErr;
        }
        if ($password !== $confirm) {
            $errors[] = 'The two passwords do not match.';
        }
        if (mb_strlen($name) > 100) {
            $errors[] = 'Display name must be 100 characters or fewer.';
        }
        $cleanTelegram = clean_telegram($telegram);
        if ($cleanTelegram === false) {
            $errors[] = 'Telegram handle must be 5-32 letters, numbers or underscores.';
        }

        if (!$errors) {
            // Hash BEFORE the existence check so both branches below pay
            // the same ~200ms bcrypt cost. Hashing only on the new-account
            // path would make an already-registered address answer
            // measurably faster, which is user enumeration by stopwatch.
            $token = bin2hex(random_bytes(32));   // 64 chars, fits verify_token
            $hash  = password_hash($password, PASSWORD_BCRYPT);

            $exists = db_value('SELECT id FROM users WHERE email = ?', [$cleanEmail]);

            if ($exists === null) {
                $pdo = db();
                $pdo->beginTransaction();
                try {
                    db_query(
                        'INSERT INTO users
                            (email, password_hash, display_name, telegram_handle,
                             email_verified, verify_token, verify_sent_at, verify_send_count)
                         VALUES (?, ?, ?, ?, 0, ?, UTC_TIMESTAMP(), 1)',
                        [$cleanEmail, $hash, ($name !== '' ? $name : null), $cleanTelegram, $token]
                    );
                    $userId = (int) $pdo->lastInsertId();

                    // Everyone starts on the free tier so tier gating always
                    // has a row to read (spec section 8).
                    db_query(
                        "INSERT INTO subscriptions (user_id, tier, status)
                         VALUES (?, 'free', 'active')",
                        [$userId]
                    );
                    $pdo->commit();
                } catch (PDOException $e) {
                    $pdo->rollBack();
                    // Unique-key clash: someone registered this address
                    // between the check above and the insert. Fall through
                    // to the same neutral confirmation.
                    if ($e->getCode() !== '23000') {
                        error_log('OddsSmart register failed: ' . $e->getMessage());
                        $errors[] = 'Something went wrong creating your account. Please try again.';
                    }
                }

                if (!$errors) {
                    send_verification_email($cleanEmail, $name, $token);
                    if (IS_DEV) {
                        $devLink = verify_link($token);
                    }
                }
            } else {
                // Address already taken. Warn the real owner, and keep the
                // work symmetrical with the branch above — one bcrypt, one
                // email — so the two paths take the same time.
                send_account_exists_email($cleanEmail);
            }

            if (!$errors) {
                $done = true;
            }
        }
    }
}

$pageTitle = 'Create your account';
$pageDescription = 'Create a free OddsSmart account and start receiving red-card '
                 . 'odds-drop alerts for live football.';
require __DIR__ . '/includes/header.php';
?>
<div class="card auth-card">
<?php if ($done): ?>
  <h1>Check your email</h1>
  <div class="notice notice-success">
    If that address isn't already registered, a verification link is on its way.
    Click it to activate your dashboard.
  </div>
  <?php if ($devLink !== null): ?>
    <div class="notice notice-info">
      <strong>Development mode</strong> — email is written to
      <code>storage/mail.log</code> rather than sent. Verification link:
      <a class="dev-link" href="<?= e($devLink) ?>"><?= e($devLink) ?></a>
    </div>
  <?php endif; ?>
  <p class="form-foot">Already confirmed? <a href="/login.php">Log in</a></p>
<?php else: ?>
  <h1>Create your account</h1>
  <p class="auth-sub">Get red-card odds-drop alerts the moment they fire.</p>

  <?php if ($errors): ?>
    <div class="notice notice-error">
      <strong>Please fix the following:</strong>
      <ul><?php foreach ($errors as $err): ?><li><?= e($err) ?></li><?php endforeach; ?></ul>
    </div>
  <?php endif; ?>

  <form method="post" action="/register.php" novalidate>
    <?= csrf_field() ?>
    <div class="field">
      <label for="email">Email address</label>
      <input type="email" id="email" name="email" value="<?= e($email) ?>"
             required autocomplete="email" maxlength="255">
    </div>
    <div class="field">
      <label for="display_name">Display name <span class="hint">(optional)</span></label>
      <input type="text" id="display_name" name="display_name" value="<?= e($name) ?>"
             autocomplete="name" maxlength="100">
    </div>
    <div class="field">
      <label for="telegram_handle">Telegram handle <span class="hint">(optional)</span></label>
      <input type="text" id="telegram_handle" name="telegram_handle"
             value="<?= e($telegram) ?>" placeholder="@yourhandle" maxlength="33">
      <p class="hint">So we can match you to the alerts group.</p>
    </div>
    <div class="field">
      <label for="password">Password</label>
      <input type="password" id="password" name="password" required
             autocomplete="new-password" minlength="<?= PASSWORD_MIN_LENGTH ?>">
      <p class="hint">At least <?= PASSWORD_MIN_LENGTH ?> characters.</p>
    </div>
    <div class="field">
      <label for="password_confirm">Confirm password</label>
      <input type="password" id="password_confirm" name="password_confirm" required
             autocomplete="new-password">
    </div>
    <button type="submit" class="btn btn-primary btn-block">Create account</button>
  </form>
  <p class="form-foot">Already have an account? <a href="/login.php">Log in</a></p>
<?php endif; ?>
</div>
<?php require __DIR__ . '/includes/footer.php'; ?>
