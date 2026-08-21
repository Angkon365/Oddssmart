<?php
/**
 * OddsSmart — outbound email.
 *
 * Uses PHP's mail(), which Hostinger shared hosting provides, so there is
 * no SMTP library to install (spec section 3: no build step).
 *
 * In development there is usually no MTA, so mail is written to
 * storage/mail.log instead and the verification link is surfaced in the
 * UI — that keeps the register/verify flow testable end to end.
 */
declare(strict_types=1);

if (!defined('ODDSSMART')) {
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
        error_log('OddsSmart: failed to send mail to ' . $to . ' (' . $subject . ')');
    }
    return $ok;
}

/**
 * Send a message with both a plain-text and an HTML part.
 *
 * multipart/alternative rather than HTML alone: some clients refuse
 * HTML, and a text part measurably helps a message stay out of the spam
 * folder — which matters, because a verification email that does not
 * arrive is a customer who never reaches the dashboard.
 */
function send_html_mail(string $to, string $subject, string $text, string $html): bool
{
    $from     = env('MAIL_FROM', 'no-reply@localhost');
    $fromName = env('MAIL_FROM_NAME', APP_NAME);
    $boundary = 'oh_' . bin2hex(random_bytes(16));

    $body = implode("\r\n", [
        'This is a message in MIME format.',
        '',
        '--' . $boundary,
        'Content-Type: text/plain; charset=UTF-8',
        'Content-Transfer-Encoding: 8bit',
        '',
        $text,
        '',
        '--' . $boundary,
        'Content-Type: text/html; charset=UTF-8',
        'Content-Transfer-Encoding: 8bit',
        '',
        $html,
        '',
        '--' . $boundary . '--',
        '',
    ]);

    if (IS_DEV) {
        $dir = dirname(mail_log_path());
        if (!is_dir($dir)) {
            @mkdir($dir, 0770, true);
        }
        @file_put_contents(
            mail_log_path(),
            sprintf("===== %s =====\nTo: %s\nSubject: %s\n\n%s\n\n",
                    gmdate('c'), $to, $subject, $text),
            FILE_APPEND | LOCK_EX
        );
        return true;
    }

    $headers = [
        'From'         => sprintf('%s <%s>', $fromName, $from),
        'Reply-To'     => $from,
        'MIME-Version' => '1.0',
        'Content-Type' => 'multipart/alternative; boundary="' . $boundary . '"',
        // Tells well-behaved senders not to auto-reply to a robot.
        'Auto-Submitted' => 'auto-generated',
    ];

    $headerLines = '';
    foreach ($headers as $key => $value) {
        $headerLines .= $key . ': ' . str_replace(["\r", "\n"], '', $value) . "\r\n";
    }

    $ok = @mail($to, $subject, $body, $headerLines);
    if (!$ok) {
        error_log('OddsSmart: failed to send HTML mail to ' . $to . ' (' . $subject . ')');
    }
    return $ok;
}

/**
 * Wrap message content in the email shell.
 *
 * Tables and inline styles, because email clients are a decade behind
 * browsers and neither flexbox nor a <style> block can be relied on.
 */
function email_layout(string $heading, string $bodyHtml, ?string $buttonLabel = null,
                      ?string $buttonUrl = null): string
{
    $appName = htmlspecialchars(APP_NAME, ENT_QUOTES);
    $button = '';
    if ($buttonLabel !== null && $buttonUrl !== null) {
        $button = '
          <tr><td style="padding:8px 0 24px">
            <a href="' . htmlspecialchars($buttonUrl, ENT_QUOTES) . '"
               style="background:#f0a020;color:#1a1204;text-decoration:none;
                      font-weight:700;font-size:16px;padding:14px 28px;
                      border-radius:8px;display:inline-block">'
               . htmlspecialchars($buttonLabel, ENT_QUOTES) . '</a>
          </td></tr>';
    }

    return '<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>' . htmlspecialchars($heading, ENT_QUOTES) . '</title></head>
<body style="margin:0;padding:0;background:#0d1117;
             font-family:-apple-system,BlinkMacSystemFont,\'Segoe UI\',Roboto,Helvetica,Arial,sans-serif">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0"
       style="background:#0d1117;padding:32px 16px">
  <tr><td align="center">
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0"
           style="max-width:520px;background:#161b22;border:1px solid #262d3a;
                  border-radius:10px;padding:32px">
      <tr><td style="padding-bottom:22px;font-size:19px;font-weight:700;color:#e6edf3">
        <span style="color:#f0a020">&#9672;</span> ' . $appName . '
      </td></tr>
      <tr><td style="font-size:22px;font-weight:700;color:#e6edf3;padding-bottom:14px">'
        . htmlspecialchars($heading, ENT_QUOTES) . '</td></tr>
      <tr><td style="font-size:15px;line-height:1.6;color:#8b97a8;padding-bottom:22px">'
        . $bodyHtml . '</td></tr>'
      . $button . '
      <tr><td style="border-top:1px solid #262d3a;padding-top:18px;
                     font-size:12px;line-height:1.6;color:#8b97a8">
        18+. Betting involves risk &mdash; never stake more than you can afford to lose.
        ' . $appName . ' provides information only, not betting advice.
      </td></tr>
    </table>
  </td></tr>
</table>
</body></html>';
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

    Welcome to OddsSmart — red-card odds-drop alerts for football.

    Confirm your email address to unlock your dashboard:

    {$link}

    If you didn't create this account you can ignore this message and
    nothing further will happen.

    — The OddsSmart team
    TXT;

    $html = email_layout(
        'Confirm your email address',
        '<p style="margin:0 0 14px">Hi ' . e_mail($name) . ',</p>'
        . '<p style="margin:0 0 14px">Welcome to ' . htmlspecialchars(APP_NAME, ENT_QUOTES)
        . ' &mdash; red-card odds-drop alerts for football.</p>'
        . '<p style="margin:0">Confirm your email address to unlock your dashboard.</p>',
        'Confirm my email',
        $link
    );

    return send_html_mail($to, 'Confirm your ' . APP_NAME . ' account', $body, $html);
}

/** Escape a value for an email body. */
function e_mail(?string $value): string
{
    return htmlspecialchars((string) $value, ENT_QUOTES | ENT_SUBSTITUTE, 'UTF-8');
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

    Someone just tried to create an OddsSmart account using this email
    address. You already have one, so we did not create a second.

    If that was you, log in here instead:

    {$loginUrl}

    If it wasn't you, no action is needed — whoever submitted the form was
    not told whether this address is registered, and your account and
    password are untouched.

    — The OddsSmart team
    TXT;

    $html = email_layout(
        'You already have an account',
        '<p style="margin:0 0 14px">Someone just tried to create an '
        . htmlspecialchars(APP_NAME, ENT_QUOTES)
        . ' account using this email address. You already have one, so we did '
        . 'not create a second.</p>'
        . '<p style="margin:0">If that was you, log in instead. If it was not, '
        . 'no action is needed &mdash; whoever submitted the form was not told '
        . 'whether this address is registered, and your account is untouched.</p>',
        'Log in',
        $loginUrl
    );

    return send_html_mail($to, 'You already have an ' . APP_NAME . ' account', $body, $html);
}
