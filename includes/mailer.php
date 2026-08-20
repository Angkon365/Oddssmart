<?php
/**
 * OddsHawk — outbound email.
 *
 * Uses PHP's mail(), which Hostinger shared hosting provides, so there is
 * no SMTP library to install (spec section 3: no build step).
 *
 * In development there is usually no MTA, so mail is written to
 * storage/mail.log instead and the verification link is surfaced in the
 * UI — that keeps the register/verify flow testable end to end.
 */
declare(strict_types=1);

if (!defined('ODDSHAWK')) {
    http_response_code(403);
    exit('Direct access denied.');
}

function mail_log_path(): string
{
    return APP_ROOT . '/storage/mail.log';
}

/**
 * Send an email. Returns true when handed off successfully.
 * Failures are logged rather than thrown: a bounced verification email
 * must not take the registration down with it.
 */
function send_mail(string $to, string $subject, string $body): bool
{
    $from     = env('MAIL_FROM', 'no-reply@localhost');
    $fromName = env('MAIL_FROM_NAME', APP_NAME);

    $headers = [
        'From'         => sprintf('%s <%s>', $fromName, $from),
        'Reply-To'     => $from,
        'Content-Type' => 'text/plain; charset=UTF-8',
        'MIME-Version' => '1.0',
    ];

    if (IS_DEV) {
        $dir = dirname(mail_log_path());
        if (!is_dir($dir)) {
            @mkdir($dir, 0770, true);
        }
        $entry = sprintf(
            "===== %s =====\nTo: %s\nSubject: %s\n\n%s\n\n",
            gmdate('c'), $to, $subject, $body
        );
        @file_put_contents(mail_log_path(), $entry, FILE_APPEND | LOCK_EX);
        return true;
    }

    $headerLines = '';
    foreach ($headers as $key => $value) {
        // Strip CR/LF so a crafted address cannot inject extra headers.
        $headerLines .= $key . ': ' . str_replace(["\r", "\n"], '', $value) . "\r\n";
    }

    $ok = @mail($to, $subject, $body, $headerLines);
    if (!$ok) {
        error_log('OddsHawk: failed to send mail to ' . $to . ' (' . $subject . ')');
    }
    return $ok;
}

/** Absolute URL for a verification token. */
function verify_link(string $token): string
{
    $base = APP_URL !== '' ? APP_URL : '';
    return $base . '/verify.php?token=' . urlencode($token);
}

/** Send the "confirm your email" message. */
function send_verification_email(string $to, string $displayName, string $token): bool
{
    $link = verify_link($token);
    $name = $displayName !== '' ? $displayName : 'there';

    $body = <<<TXT
    Hi {$name},

    Welcome to OddsHawk — red-card odds-drop alerts for football.

    Confirm your email address to unlock your dashboard:

    {$link}

    If you didn't create this account you can ignore this message and
    nothing further will happen.

    — The OddsHawk team
    TXT;

    return send_mail($to, 'Confirm your ' . APP_NAME . ' account', $body);
}

/**
 * Sent when someone tries to register an address that already has an
 * account. It goes to the real owner, never to whoever submitted the form,
 * so it warns the owner without telling the submitter anything.
 *
 * It also keeps the two registration paths symmetrical: both send exactly
 * one email, so response timing cannot be used to test whether an address
 * is registered.
 */
function send_account_exists_email(string $to): bool
{
    $loginUrl = (APP_URL !== '' ? APP_URL : '') . '/login.php';

    $body = <<<TXT
    Hi,

    Someone just tried to create an OddsHawk account using this email
    address. You already have one, so we did not create a second.

    If that was you, log in here instead:

    {$loginUrl}

    If it wasn't you, no action is needed — whoever submitted the form was
    not told whether this address is registered, and your account and
    password are untouched.

    — The OddsHawk team
    TXT;

    return send_mail($to, 'You already have an ' . APP_NAME . ' account', $body);
}
