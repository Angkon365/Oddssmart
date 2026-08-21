/* =====================================================================
   OddsSmart dashboard — polls api/alerts.php and re-renders the feed.

   Vanilla JS, no build step and no framework (spec section 3). The first
   paint comes from the server, so this script only has to keep it fresh.
   ===================================================================== */
(function () {
  'use strict';

  var POLL_MS       = 30000;   // spec section 6: refresh every 30s
  var MAX_BACKOFF_MS = 300000; // back off to 5 minutes if the server is unwell

  var feed        = document.getElementById('alert-feed');
  var statusEl    = document.getElementById('feed-status');
  var dot         = document.getElementById('live-dot');
  var hiddenText  = document.getElementById('hidden-count-text');
  if (!feed) { return; }

  var failures = 0;
  var timer    = null;

  function setStatus(text, state) {
    if (statusEl) { statusEl.textContent = text; }
    if (dot) { dot.className = 'live-dot' + (state ? ' ' + state : ''); }
  }

  /* Escape before anything reaches innerHTML. The API returns values that
     originated with the poller, so they are not trusted here either. */
  function esc(value) {
    if (value === null || value === undefined) { return ''; }
    return String(value)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#039;');
  }

  function twoDp(n) {
    return (typeof n === 'number') ? n.toFixed(2) : '';
  }

  function cardHtml(a, isNew) {
    var parts = [];
    parts.push('<article class="alert-card' + (isNew ? ' is-new' : '') +
               '" data-alert-id="' + esc(a.id) + '">');
    parts.push('<div class="alert-top">');
    parts.push('<span class="alert-badge">RED CARD DROP</span>');
    parts.push('<span class="alert-age">' + esc(a.age_label) + '</span>');
    parts.push('</div>');
    /* The spaces matter: the server-rendered template has whitespace text
       nodes between these elements, so without them a refreshed card reads
       "Ajax1-0PSV" to a screen reader or a copy-paste, while the first
       paint reads "Ajax 1-0 PSV". Margins hide the difference visually. */
    parts.push('<p class="alert-match">' + esc(a.home_team) +
               ' <span class="alert-score">' + esc(a.score) + '</span> ' +
               esc(a.away_team) + '</p>');

    var meta = esc(a.league);
    if (a.minute !== null && a.minute !== undefined) { meta += " · " + esc(a.minute) + "'"; }
    parts.push('<p class="alert-meta">' + meta + '</p>');

    if (a.trigger_detail) {
      parts.push('<p class="alert-detail">' + esc(a.trigger_detail) + '</p>');
    }
    if (a.odds_before !== null && a.odds_after !== null) {
      parts.push('<p class="alert-odds">' +
        '<span class="odds-before">' + esc(twoDp(a.odds_before)) + '</span> ' +
        '<span class="odds-arrow">&rarr;</span> ' +
        '<span class="odds-after">' + esc(twoDp(a.odds_after)) + '</span>' +
        (a.odds_delta ? ' <span class="odds-delta">' + esc(a.odds_delta) + '</span>' : '') +
      '</p>');
    }
    parts.push('</article>');
    return parts.join('');
  }

  /* Which alert ids are already on screen — used to decide what is new
     without trusting the server's is_new, which flips to false as soon as
     the first poll records the alert as seen. */
  function renderedIds() {
    var ids = {};
    var nodes = feed.querySelectorAll('[data-alert-id]');
    for (var i = 0; i < nodes.length; i++) {
      ids[nodes[i].getAttribute('data-alert-id')] = true;
    }
    return ids;
  }

  function render(data) {
    var known = renderedIds();
    var firstLoad = Object.keys(known).length === 0;

    if (!data.alerts.length) {
      feed.innerHTML =
        '<div class="empty-state"><p class="empty-title">No alerts yet</p>' +
        '<p>Red cards are rare — a quiet feed is normal between fixtures. ' +
        'This page updates itself, so leave it open during matches.</p></div>';
      return 0;
    }

    var html = '', fresh = 0;
    for (var i = 0; i < data.alerts.length; i++) {
      var a = data.alerts[i];
      var isNew = !firstLoad && !known[String(a.id)];
      if (isNew) { fresh++; }
      html += cardHtml(a, isNew);
    }
    feed.innerHTML = html;

    if (hiddenText && typeof data.hidden_count === 'number') {
      if (data.hidden_count > 0) {
        hiddenText.textContent = data.hidden_count + ' alert' +
          (data.hidden_count === 1 ? '' : 's') + ' from the last 24 hours ' +
          (data.hidden_count === 1 ? 'is' : 'are') + ' hidden from this view.';
      } else {
        hiddenText.textContent = 'Starter and Pro see every alert the moment it fires.';
      }
    }
    return fresh;
  }

  function schedule(ms) {
    if (timer) { clearTimeout(timer); }
    timer = setTimeout(poll, ms);
  }

  function poll() {
    /* Nothing to refresh while the tab is hidden — resume on focus. */
    if (document.hidden) { schedule(POLL_MS); return; }

    fetch('/api/alerts.php', {
      credentials: 'same-origin',
      headers: { 'Accept': 'application/json' }
    })
      .then(function (res) {
        if (res.status === 401 || res.status === 403) {
          /* Session ended or the address was never verified — send the
             user somewhere that can actually fix it. */
          window.location.href = res.status === 401 ? '/login.php' : '/verify.php?pending=1';
          throw new Error('auth');
        }
        if (!res.ok) { throw new Error('http ' + res.status); }
        return res.json();
      })
      .then(function (data) {
        if (!data.ok) { throw new Error(data.error || 'bad response'); }
        failures = 0;
        var fresh = render(data);
        setStatus(fresh > 0
          ? fresh + ' new alert' + (fresh === 1 ? '' : 's')
          : 'Updated just now', fresh > 0 ? 'flash' : '');
        schedule(POLL_MS);
      })
      .catch(function (err) {
        if (err && err.message === 'auth') { return; }
        failures++;
        /* Exponential backoff so a struggling server is not hammered by
           every open dashboard at once. */
        var wait = Math.min(POLL_MS * Math.pow(2, failures - 1), MAX_BACKOFF_MS);
        setStatus('Reconnecting…', 'stale');
        schedule(wait);
      });
  }

  /* Refresh as soon as the tab comes back rather than waiting out the timer. */
  document.addEventListener('visibilitychange', function () {
    if (!document.hidden) { schedule(500); }
  });

  schedule(POLL_MS);
})();
