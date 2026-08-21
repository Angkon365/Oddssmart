/* Account page — the cancel-subscription confirmation. */
(function () {
  'use strict';

  var btn    = document.getElementById('cancel-sub');
  var status = document.getElementById('cancel-status');
  var cfg    = window.ODDSSMART_ACCOUNT || {};
  if (!btn) { return; }

  function say(message, kind) {
    if (!status) { return; }
    status.textContent = message;
    status.className = 'notice notice-' + kind;
    status.hidden = false;
  }

  btn.addEventListener('click', function () {
    if (!window.confirm(
      'Cancel your subscription?\n\n' +
      'It will not renew, but your access continues until the end of the period you have already paid for.'
    )) { return; }

    btn.disabled = true;
    btn.textContent = 'Cancelling…';

    fetch('/api/paypal_cancel.php', {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ csrf_token: cfg.csrf })
    })
      .then(function (res) { return res.json(); })
      .then(function (body) {
        if (!body.ok) {
          say(body.message || 'We could not cancel that. Please try again.', 'error');
          btn.disabled = false;
          btn.textContent = 'Cancel subscription';
          return;
        }
        say(body.message, 'success');
        btn.remove();
        setTimeout(function () { window.location.reload(); }, 2000);
      })
      .catch(function () {
        say('We could not reach the server. Please try again.', 'error');
        btn.disabled = false;
        btn.textContent = 'Cancel subscription';
      });
  });
})();
