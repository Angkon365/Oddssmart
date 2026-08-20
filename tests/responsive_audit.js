/* Responsive and accessibility audit (build order step 8).
 *
 * Loads every page at phone, tablet and desktop widths and reports real
 * measurements: horizontal overflow, tap targets under 44px, text under
 * 12px, images without alt text, inputs without labels, and the page
 * title. Screenshots go alongside so anything it cannot measure is still
 * visible.
 *
 *   node tests/responsive_audit.js
 */
const { chromium } = require(process.env.PW_CORE || 'playwright-core');

const BASE = `http://127.0.0.1:${process.env.PORT || 8101}`;
const OUT = process.env.OUT || '/tmp';

const VIEWPORTS = [
  { name: 'phone',   width: 390,  height: 844 },
  { name: 'tablet',  width: 768,  height: 1024 },
  { name: 'desktop', width: 1280, height: 900 },
];

// [path, who to be logged in as (null = anonymous)]
const PAGES = [
  ['/index.php',     null],
  ['/register.php',  null],
  ['/login.php',     null],
  ['/verify.php?pending=1', 'unver@tier.test'],
  ['/dashboard.php', 'pro@tier.test'],
  ['/dashboard.php', 'free@tier.test'],
  ['/account.php',   'pro@tier.test'],
  ['/upgrade.php',   'free@tier.test'],
];

async function login(page, email) {
  await page.goto(`${BASE}/login.php`, { waitUntil: 'domcontentloaded' });
  await page.fill('#email', email);
  await page.fill('#password', 'TierPass123!');
  await Promise.all([
    page.waitForLoadState('domcontentloaded'),
    page.click('button[type=submit]'),
  ]);
}

async function audit(page) {
  return page.evaluate(() => {
    const doc = document.documentElement;
    const issues = [];

    // Horizontal overflow: the page body must never scroll sideways.
    const overflow = doc.scrollWidth - doc.clientWidth;
    if (overflow > 1) {
      const wide = [...document.querySelectorAll('*')]
        .filter(el => el.getBoundingClientRect().right > doc.clientWidth + 1)
        .slice(0, 4)
        .map(el => `${el.tagName.toLowerCase()}.${(el.className || '').toString().split(' ')[0]}`);
      issues.push({ kind: 'overflow', detail: `${overflow}px; widest: ${wide.join(', ')}` });
    }

    // Tap targets. 44px is the usual minimum for a finger.
    for (const el of document.querySelectorAll('a, button, input[type=submit]')) {
      const r = el.getBoundingClientRect();
      if (r.width === 0 || r.height === 0) continue;          // hidden
      // Inline links inside a sentence are exempt (WCAG 2.5.8): padding
      // them to 44px would break the line they sit in.
      const inline = el.tagName === 'A'
        && el.closest('p, li, .form-foot, .account-detail, .lapse-notice, .notice')
        && !el.classList.contains('btn');
      if (r.height < 44 && !inline && el.closest('nav, .site-nav, footer') === null) {
        issues.push({
          kind: 'tap-target',
          detail: `${el.tagName.toLowerCase()} "${(el.textContent || '').trim().slice(0, 28)}" ${Math.round(r.width)}x${Math.round(r.height)}`,
        });
      }
    }

    // Text too small to read on a phone.
    for (const el of document.querySelectorAll('p, li, span, label, a, td')) {
      if (!el.textContent.trim()) continue;
      const size = parseFloat(getComputedStyle(el).fontSize);
      if (size && size < 12) {
        issues.push({ kind: 'tiny-text', detail: `${size}px: "${el.textContent.trim().slice(0, 28)}"` });
      }
    }

    // Inputs need a label the screen reader can announce.
    for (const el of document.querySelectorAll('input:not([type=hidden]), select, textarea')) {
      const labelled = el.labels?.length || el.getAttribute('aria-label')
                    || el.getAttribute('aria-labelledby');
      if (!labelled) {
        issues.push({ kind: 'unlabelled-input', detail: el.name || el.id || el.type });
      }
    }

    for (const img of document.querySelectorAll('img')) {
      if (!img.hasAttribute('alt')) {
        issues.push({ kind: 'img-no-alt', detail: img.src.slice(-40) });
      }
    }

    return {
      title: document.title,
      lang: doc.getAttribute('lang'),
      hasViewportMeta: !!document.querySelector('meta[name=viewport]'),
      hasDescription: !!document.querySelector('meta[name=description]'),
      issues: issues.slice(0, 12),
    };
  });
}

(async () => {
  const browser = await chromium.launch({
    executablePath: '/opt/pw-browsers/chromium-1194/chrome-linux/chrome',
    args: ['--no-sandbox', '--disable-dev-shm-usage'],
  });

  let problems = 0;
  const seenMeta = new Set();

  for (const vp of VIEWPORTS) {
    console.log(`\n### ${vp.name} (${vp.width}px)`);
    for (const [path, who] of PAGES) {
      const ctx = await browser.newContext({ viewport: { width: vp.width, height: vp.height } });
      const page = await ctx.newPage();
      const consoleErrors = [];
      page.on('pageerror', e => consoleErrors.push(String(e).slice(0, 90)));

      try {
        if (who) await login(page, who);
        await page.goto(BASE + path, { waitUntil: 'networkidle' });

        const result = await audit(page);
        const label = `${path}${who ? ` [${who.split('@')[0]}]` : ''}`;

        if (vp.name === 'phone') {
          const shot = `${OUT}/${path.replace(/[^a-z]/gi, '_')}_${who ? who.split('@')[0] : 'anon'}.png`;
          await page.screenshot({ path: shot, fullPage: true });
        }

        // Page-level metadata only needs reporting once.
        const metaKey = path + (who || '');
        if (!seenMeta.has(metaKey)) {
          seenMeta.add(metaKey);
          if (!result.hasDescription) { console.log(`  META ${label}: no meta description`); problems++; }
          if (!result.lang) { console.log(`  META ${label}: no lang attribute`); problems++; }
        }

        if (result.issues.length === 0 && consoleErrors.length === 0) {
          console.log(`  ok   ${label}`);
        } else {
          for (const issue of result.issues) {
            console.log(`  ${issue.kind.toUpperCase().padEnd(16)} ${label}: ${issue.detail}`);
            problems++;
          }
          for (const err of consoleErrors) {
            console.log(`  JS-ERROR         ${label}: ${err}`);
            problems++;
          }
        }
      } catch (err) {
        console.log(`  FAILED ${path}: ${err.message.slice(0, 90)}`);
        problems++;
      } finally {
        await ctx.close();
      }
    }
  }

  await browser.close();
  console.log(`\n=== ${problems} issue(s) found ===`);
})();
