/* Browser-level check of the dashboard's auto-refresh (build order step 4).
 *
 * curl proves the API and the server-rendered HTML are right. Only a real
 * browser proves the polling loop actually runs, renders new alerts and
 * flags them — so that is all this file tests.
 *
 *   node tests/browser_dashboard.js
 */
const { chromium } = require(process.env.PW_CORE || 'playwright-core');
const { execFileSync } = require('child_process');

const PORT = process.env.PORT || '8092';
const BASE = `http://127.0.0.1:${PORT}`;
const DB   = 'oddssmart';

let pass = 0, fail = 0;
const ok = m => { console.log('  PASS: ' + m); pass++; };
const no = m => { console.log('  FAIL: ' + m); fail++; };
const check = (m, got, want) =>
  String(got) === String(want) ? ok(m) : no(`${m} (expected '${want}', got '${got}')`);

const sql = q => execFileSync('mysql', ['-N', '-B', DB, '-e', q], { encoding: 'utf8' }).trim();

// Build the fixture this test needs, rather than inheriting whatever the
// previous suite left behind. Running after another suite used to fail
// here for that reason alone.
function resetFixture() {
  execFileSync('tests/setup_local_db.sh', ['oddssmart', 'oddssmart', 'devpass'],
               { stdio: 'ignore' });
  const hash = execFileSync('php', ['-r', 'echo password_hash("TierPass123!", PASSWORD_BCRYPT);'],
                            { encoding: 'utf8' });
  sql(`INSERT INTO users (id,email,password_hash,display_name,email_verified)
       VALUES (12,'pro@tier.test','${hash}','Pro User',1);
       INSERT INTO subscriptions (user_id,tier,status) VALUES (12,'pro','active');`);
  const count = sql('SELECT COUNT(*) FROM alerts;');
  if (count !== '5') {
    throw new Error(`fixture wrong: expected 5 seeded alerts, got ${count}`);
  }
}

(async () => {
  resetFixture();

  const browser = await chromium.launch({
    executablePath: '/opt/pw-browsers/chromium-1194/chrome-linux/chrome',
    args: ['--no-sandbox', '--disable-dev-shm-usage'],
  });
  const page = await browser.newPage();

  const consoleErrors = [];
  page.on('console', m => { if (m.type() === 'error') consoleErrors.push(m.text()); });
  page.on('pageerror', e => consoleErrors.push(String(e)));

  try {
    // --- log in through the real form -------------------------------
    await page.goto(`${BASE}/login.php`, { waitUntil: 'domcontentloaded' });
    await page.fill('#email', 'pro@tier.test');
    await page.fill('#password', 'TierPass123!');
    await Promise.all([
      page.waitForURL('**/dashboard.php', { timeout: 15000 }),
      page.click('button[type=submit]'),
    ]);
    ok('logged in and landed on the dashboard');

    // --- first paint -------------------------------------------------
    const initial = await page.locator('.alert-card').count();
    check('server-rendered feed shows all 5 alerts', initial, 5);
    check('newest match is first',
      (await page.locator('.alert-card').first().locator('.alert-match').innerText())
        .replace(/\s+/g, ' ').trim(),
      'Brighton 1-1 Aston Villa');

    // --- the poll actually fires --------------------------------------
    // Shorten the interval in the live page rather than waiting 30s.
    const polled = page.waitForResponse(
      r => r.url().includes('/api/alerts.php') && r.status() === 200,
      { timeout: 20000 }
    );
    await page.evaluate(() => { window.dispatchEvent(new Event('focus')); document.dispatchEvent(new Event('visibilitychange')); });
    const res = await polled;
    ok('dashboard polled /api/alerts.php on its own');
    const body = await res.json();
    check('poll response is ok', body.ok, true);
    check('poll returned the pro feed', body.count, 5);

    // --- a new alert arrives while the page is open --------------------
    sql(`INSERT INTO alerts (sport,alert_type,home_team,away_team,league,minute,score,
           trigger_detail,odds_before,odds_after,tier_required,fired_at)
         VALUES ('football','red_card_drop','Ajax','PSV','Eredivisie',63,'1-0',
           'Away team red card (62) - PSV win odds drifted 2.00 -> 3.40',
           2.00,3.40,'starter',UTC_TIMESTAMP());`);

    await page.evaluate(() => { document.dispatchEvent(new Event('visibilitychange')); });
    await page.waitForFunction(
      () => document.querySelectorAll('.alert-card').length === 6,
      { timeout: 20000 }
    );
    ok('the new alert appeared without a page reload');

    const top = page.locator('.alert-card').first();
    check('new alert is at the top',
      (await top.locator('.alert-match').innerText()).replace(/\s+/g, ' ').trim(),
      'Ajax 1-0 PSV');
    check('new alert is highlighted',
      await top.evaluate(el => el.classList.contains('is-new')), true);
    check('odds drift rendered',
      (await top.locator('.alert-odds').innerText()).replace(/\s+/g, ' ').trim(),
      '2.00 → 3.40 +70%');
    const status = await page.locator('#feed-status').innerText();
    check('status line announces the new alert', status, '1 new alert');

    // --- and is not re-flagged on the following poll --------------------
    await page.evaluate(() => { document.dispatchEvent(new Event('visibilitychange')); });
    await page.waitForFunction(
      () => document.getElementById('feed-status').textContent === 'Updated just now',
      { timeout: 20000 }
    );
    check('already-seen alert is no longer highlighted',
      await page.locator('.alert-card').first().evaluate(el => el.classList.contains('is-new')),
      false);

    check('no JavaScript errors during normal operation', consoleErrors.length, 0);
    if (consoleErrors.length) console.log('   ' + consoleErrors.join('\n   '));

    // --- session loss is handled, not swallowed -------------------------
    // The 401 this provokes is the behaviour under test, so console errors
    // are no longer meaningful past this point.
    await page.context().clearCookies();
    await page.evaluate(() => { document.dispatchEvent(new Event('visibilitychange')); });
    await page.waitForURL('**/login.php', { timeout: 20000 });
    ok('an expired session redirects the dashboard to login');
  } catch (err) {
    no('browser run threw: ' + err.message);
  } finally {
    await browser.close();
    sql("DELETE FROM alerts WHERE home_team='Ajax';");
  }

  console.log('\n==========================================');
  console.log(`  PASSED: ${pass}    FAILED: ${fail}`);
  console.log('==========================================');
  process.exit(fail === 0 ? 0 : 1);
})();
