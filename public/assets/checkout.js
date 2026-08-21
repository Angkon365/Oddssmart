/* =====================================================================
   OddsSmart checkout — renders PayPal's subscribe buttons and confirms
   the result with our own server.

   PayPal's SDK creates the subscription; our server decides what it
   means. onApprove hands the id to api/paypal_subscribe.php, which reads
   the subscription back from PayPal before granting anything.
   ===================================================================== */
(function () {
  'use strict';

  var cfg    = window.ODDSSMART_CHECKOUT || {};
  var statusEl = document.getElementById('checkout-status');

  function say(message, kind) {
    if (!statusEl) { return; }
    statusEl.textContent = message;
    statusEl.className = 'notice notice-' + (kind || 'info');
    statusEl.hidden = false;
    statusEl.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }

  if (typeof paypal === 'undefined' || !paypal.Buttons) {
    /* The SDK is on a third-party host; if it is blocked, say so rather
       than leaving three empty boxes on the page. */
    var slots = document.querySelectorAll('.paypal-button');
    for (var i = 0; i < slots.length; i++) {
      slots[i].innerHTML = '<span class="btn btn-ghost btn-block plan-btn-disabled">' +
                           'PayPal could not load</span>';
    }
    if (slots.length) {
      say('PayPal’s checkout script could not load. Disable any ad blocker for this page and reload.', 'error');
    }
    return;
  }

  Array.prototype.forEach.call(document.querySelectorAll('.paypal-button'), function (slot) {
    var planId = slot.getAttribute('data-plan-id');
    var tier   = slot.getAttribute('data-tier');
    if (!planId) { return; }

    paypal.Buttons({
      style: { shape: 'rect', color: 'gold', layout: 'vertical', label: 'subscribe' },

      createSubscription: function (data, actions) {
        return actions.subscription.create({
          plan_id: planId,
          /* Ties the subscription to this account, so the webhook can
             find the user even if the browser never comes back. */
          custom_id: String(cfg.userId || '')
        });
      },

      onApprove: function (data) {
        say('Confirming your subscription…', 'info');

        return fetch('/api/paypal_subscribe.php', {
          method: 'POST',
          credentials: 'same-origin',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            csrf_token: cfg.csrf,
            subscription_id: data.subscriptionID
          })
        })
          .then(function (res) { return res.json().then(function (b) { return { s: res.status, b: b }; }); })
          .then(function (r) {
            if (!r.b.ok) {
              say(r.b.message || 'We could not confirm the subscription. ' +
                  'If you were charged, it will activate shortly — contact us if it does not.', 'error');
              return;
            }
            say(r.b.message, 'success');
            if (r.b.settled) {
              /* Reload so the header chip, banner and feed all reflect
                 the new tier rather than showing a stale page. */
              setTimeout(function () { window.location.href = '/dashboard.php'; }, 1400);
            }
          })
          .catch(function () {
            say('Your payment went through, but we could not reach our server to confirm it. ' +
                'Your plan will activate shortly.', 'info');
          });
      },

      onCancel: function () {
        say('Checkout cancelled — you have not been charged.', 'info');
      },

      onError: function (err) {
        /* Never surface PayPal's raw error object to the user. */
        if (window.console && console.error) { console.error('PayPal error', err); }
        say('Something went wrong starting checkout. Please try again.', 'error');
      }
    }).render('#paypal-' + tier);
  });
})();
