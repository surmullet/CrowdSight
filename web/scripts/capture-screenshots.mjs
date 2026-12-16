/**
 * Capture README screenshots from a running local dev stack.
 *
 * Prereqs (synthetic data only - no real DB, no model weights):
 *   make dev            # API on :8001
 *   cd web && pnpm dev  # UI  on :3000
 *
 * Usage:
 *   node web/scripts/capture-screenshots.mjs [--chrome "C:\\path\\to\\chrome.exe"]
 *
 * Writes PNGs to docs/images/. Logs in through the real /api/v1/auth/login
 * endpoint so the authenticated UI is what gets captured.
 */
import puppeteer from 'puppeteer-core';
import path from 'node:path';
import fs from 'node:fs';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const OUT_DIR = path.resolve(here, '..', '..', 'docs', 'images');
const BASE_URL = process.env.CROWDSIGHT_UI_URL ?? 'http://localhost:3000';
const API_URL = process.env.CROWDSIGHT_API_URL ?? 'http://127.0.0.1:8001';

const DEFAULT_CHROME = [
  'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',
  'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',
  '/usr/bin/google-chrome',
  '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
];

function chromePath() {
  const flag = process.argv.indexOf('--chrome');
  if (flag !== -1 && process.argv[flag + 1]) return process.argv[flag + 1];
  const found = DEFAULT_CHROME.find((p) => fs.existsSync(p));
  if (!found) throw new Error('No Chrome/Edge found; pass --chrome <path>.');
  return found;
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function login() {
  const res = await fetch(`${API_URL}/api/v1/auth/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username: 'admin', password: 'admin123' }),
  });
  if (!res.ok) throw new Error(`login failed: ${res.status} ${await res.text()}`);
  const body = await res.json();
  return {
    token: body.access_token,
    user: {
      id: body.user.id,
      username: body.user.username,
      email: body.user.email,
      role: body.user.role,
      fullName: body.user.full_name ?? body.user.username,
    },
  };
}

async function main() {
  fs.mkdirSync(OUT_DIR, { recursive: true });
  const { token, user } = await login();

  const browser = await puppeteer.launch({
    executablePath: chromePath(),
    headless: true,
    args: ['--no-sandbox', '--window-size=1440,900'],
    defaultViewport: { width: 1440, height: 900, deviceScaleFactor: 1 },
  });
  const page = await browser.newPage();

  // Seed the auth store's persisted keys before the app boots. The README is
  // in English, so capture the English locale (the UI defaults to Vietnamese).
  const locale = process.env.CROWDSIGHT_LOCALE ?? 'en';
  await page.goto(BASE_URL, { waitUntil: 'domcontentloaded' });
  await page.evaluate(
    (t, u, l) => {
      localStorage.setItem('crowdsight_jwt_token', t);
      localStorage.setItem('crowdsight_auth_user', JSON.stringify(u));
      localStorage.setItem('crowdsight_locale', l);
    },
    token,
    user,
    locale
  );

  const shots = [];
  async function shot(name, { url, clip, settle = 1500 } = {}) {
    if (url) await page.goto(url, { waitUntil: 'networkidle2' });
    await sleep(settle);
    const file = path.join(OUT_DIR, name);
    await page.screenshot({ path: file, ...(clip ? { clip } : { fullPage: false }) });
    shots.push(file);
    console.log('captured', path.relative(process.cwd(), file));
  }

  /**
   * Screenshot the scenario card whose heading starts with `headingText`.
   *
   * Uses an element-handle screenshot, which scrolls the element into view and
   * clips in document coordinates. Manual `clip` boxes from
   * getBoundingClientRect are viewport-relative and land in the wrong place
   * once the page has scrolled.
   */
  async function shotCard(name, headingText) {
    const handle = await page.evaluateHandle((text) => {
      const heading = [...document.querySelectorAll('h1,h2,h3,h4')].find((h) =>
        (h.textContent ?? '').trim().startsWith(text)
      );
      if (!heading) return null;
      // Climb to the nearest bordered scenario card.
      let node = heading;
      while (node && !(node.className ?? '').toString().includes('rounded-lg')) {
        node = node.parentElement;
      }
      return node ?? heading;
    }, headingText);
    const element = handle.asElement();
    if (!element) {
      console.warn(`skipped ${name}: heading not found: ${headingText}`);
      return;
    }
    await sleep(300);
    const file = path.join(OUT_DIR, name);
    await element.screenshot({ path: file });
    shots.push(file);
    console.log('captured', path.relative(process.cwd(), file));
  }

  await shot('sessions.png', { url: BASE_URL });

  // Review workspace: open the first session from the library so the app's own
  // routing builds the URL, rather than guessing a session id.
  await page.goto(BASE_URL, { waitUntil: 'networkidle2' });
  await sleep(1200);
  const opened = await page.evaluate(() => {
    const btn = [...document.querySelectorAll('button')].find((b) =>
      /view results|xem kết quả/i.test(b.textContent ?? '')
    );
    if (!btn) return false;
    btn.click();
    return true;
  });
  if (opened) {
    await sleep(4000); // fixture dataset load + video element
    await shot('review-workspace.png', { settle: 500 });
  } else {
    console.warn('skipped review-workspace.png: no session to open');
  }

  await shot('model-status.png', { url: `${BASE_URL}/?view=model`, settle: 2000 });

  await page.goto(`${BASE_URL}/?view=dev-states`, { waitUntil: 'networkidle2' });
  await sleep(1500);
  // Element crops of the quality-state cards. Headings are matched by their
  // stable leading text (the contract fixture names), in the English locale.
  await shotCard('state-valid-zero.png', '2. VALID');
  await shotCard('state-partial.png', '3. PARTIAL');
  await shotCard('state-unknown.png', '4. UNKNOWN');
  await shotCard('state-stale.png', '5. STALE');

  await browser.close();
  console.log(`\n${shots.length} screenshot(s) written to ${OUT_DIR}`);
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
