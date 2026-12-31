// The way to a paid plan, walked in a real browser with both services running on this computer:
// front page, sign-up, sample project, Money screen, report, client link, credits used up, plans, test checkout, sign out, delete.
//   PLAYWRIGHT_PATH=<folder with @playwright/test> SPACIO_DIR=<rea_spacio> node tests/browser/funnel_playwright.js
// KEEP=1 starts the services and leaves them running (for capture_pictures.js). Paddle is a stand-in; nothing is paid.
const { spawn } = require('child_process');
const fs = require('fs'), os = require('os'), path = require('path');
const { open, ACCOUNT, SPACIO } = require('./session.js');
const here = path.resolve(__dirname, '../..'), spacioDir = process.env.SPACIO_DIR || path.resolve(here, '../../../rea_spacio');
const data = fs.mkdtempSync(path.join(os.tmpdir(), 'rea_funnel_')), shots = process.env.SHOTS || data, key = 'k'.repeat(40), py = process.env.PYTHON || 'python3';
const check = (ok, msg) => { if (!ok) throw new Error(msg); };
const log = (step, info = '') => console.log(`ok  ${step}${info ? `: ${info}` : ''}`);

(async () => {
  const kids = [
    spawn(py, ['tests/browser/local_platform.py'], { cwd: here, stdio: ['ignore', 'ignore', 'inherit'], env: { ...process.env, PORT: '8080', BASE_URL: ACCOUNT, APP_ORIGINS: `${SPACIO},http://twin.rea.test:8811`,
      COOKIE_DOMAIN: '.rea.test', DATABASE_URL: `sqlite:///${data}/account.db`, SERVICE_KEY: key, ACCOUNT_TEST_FAKE_OAUTH: '1', FREE_CREDITS: process.env.KEEP ? '500' : '3', PADDLE_ENV: 'sandbox', PADDLE_API_KEY: 'stand-in',
      PADDLE_PRICE_ID: 'pri_month', PADDLE_PRICE_ID_YEARLY: 'pri_year', PLAN_PRICE: '39', PLAN_PRICE_YEARLY: '390', PLAN_PRICE_FIRM: '99', PLAN_CURRENCY: 'USD', CONTACT_EMAIL: 'hello@sample-firm.example', APP_INTERNAL_URLS: 'http://spacio:8081' } }),
    spawn(py, ['server.py'], { cwd: spacioDir, stdio: 'ignore', env: { ...process.env, PORT: '8081', PYTHONDONTWRITEBYTECODE: '1', SPACIO_HOSTED: '1', SPACIO_PUBLIC_ORIGIN: SPACIO, ACCOUNT_URL: ACCOUNT, ACCOUNT_INTERNAL_URL: 'http://127.0.0.1:8080',
      ACCOUNT_SERVICE_KEY: key, SPACIO_DATA_DIR: path.join(data, 'spacio') } }),
  ];
  const stop = () => kids.forEach((k) => k.kill());
  process.on('SIGINT', () => { stop(); process.exit(); });
  if (process.env.KEEP) { console.log('running; Ctrl+C to stop'); return; }
  const b = await open(), { page, context, browser } = b, errors = [];
  const shot = (n, opts = {}) => page.screenshot({ path: path.join(shots, `funnel_${n}.png`), ...opts });
  const credits = async () => JSON.parse((await b.read(`${ACCOUNT}/api/me`)).text).credits;
  context.on('page', (p) => p.on('pageerror', (e) => errors.push(e.message)));
  page.on('pageerror', (e) => errors.push(e.message));
  try {
    for (let i = 0; i < 60; i++) { if ((await b.read(`${ACCOUNT}/healthz`).catch(() => 0)).status === 200 && (await b.read(`${SPACIO}/api/health`).catch(() => 0)).status === 200) break; await page.waitForTimeout(500); }
    await page.goto(`${ACCOUNT}/`); await shot('01_front'); log('front page');
    await page.click('main >> text=/Start free/ >> nth=0'); await shot('02_sign_in');
    await page.click('text=Continue with Test Account');
    await page.waitForURL(`${SPACIO}/`); await page.waitForSelector('#projectGrid >> text=Sample project'); await shot('03_projects');
    check(await credits() === 3, 'new account has its free credits'); log('sign up', 'lands on the project list, sample project ready, 3 credits');
    await b.openSample(); check(await credits() === 3, 'opening is free'); log('sample project opens', 'free');
    await page.click('#btn-all-tools'); await page.click('#dock-btn-money'); await page.waitForSelector('#apAnswer'); await shot('04_money');
    log('Money screen', (await page.textContent('#apAnswer')).trim());
    const report = async () => { const [d] = await Promise.all([page.waitForEvent('download', { timeout: 120000 }), page.click('#apReport')]); return fs.readFileSync(await d.path()); };
    const pdf = await report(); check(pdf.subarray(0, 5).toString() === '%PDF-', 'a PDF'); check(await credits() === 2, 'report uses 1 credit');
    log('report PDF', `${(pdf.toString('latin1').match(/\/Type\s*\/Page\b/g) || []).length} pages, 2 credits left`);
    await page.click('#apShare button'); const [made] = await Promise.all([page.waitForResponse((x) => x.request().method() === 'POST' && /share/.test(x.url()) && x.status() < 300, { timeout: 90000 }), page.click('.modal .btn.primary')]);
    const j = await made.json(), link = j.url.startsWith('http') ? j.url : SPACIO + j.url; await page.waitForSelector('[data-share="copy"]', { timeout: 60000 }); await page.keyboard.press('Escape');
    check(await credits() === 1, 'link uses 1 credit');
    const client = await browser.newContext({ viewport: { width: 390, height: 780 } }), view = await client.newPage(), r = await view.goto(link);
    await view.evaluate(() => Promise.all([...document.images].map((i) => i.decode()))); await view.screenshot({ path: path.join(shots, 'funnel_05_client.png') });
    const svg = await b.read(`${link}/1.svg`);
    check(r.status() === 200 && /noindex/.test(r.headers()['x-robots-tag']) && /noindex/.test(svg.headers['x-robots-tag']) && await view.locator('meta[name=robots][content*=noindex]').count() === 1, 'client link stays out of search engines');
    check((await b.read(`${SPACIO}/robots.txt`)).status !== 200, 'the app has no robots.txt that would hide the noindex'); await client.close(); log('client link', 'opens on a phone without an account, not indexed, 1 credit left');
    await report(); check(await credits() === 0, 'credits run out');
    await page.waitForTimeout(500); await page.click('#apReport'); await page.waitForSelector('.modal >> text=used up'); await shot('06_used_up'); check(await credits() === 0, 'nothing below zero'); log('credits used up', 'the app says so and offers the subscription');
    const [plans] = await Promise.all([context.waitForEvent('page'), page.click('.modal .btn.primary')]);
    await plans.waitForLoadState(); check(plans.url() === `${ACCOUNT}/pricing`, `plans page: ${plans.url()}`);
    check(/Your free credits are used up/.test(await plans.textContent('main')), 'plans page knows why the person came'); await plans.screenshot({ path: path.join(shots, 'funnel_07_plans.png'), fullPage: true }); log('plans', 'prices shown before checkout');
    for (const [label, plan] of [['yearly', 'yearly'], ['monthly', 'monthly']]) {
      await plans.goto(`${ACCOUNT}/pricing`); await plans.click(`text=Subscribe ${label}`); const said = await plans.textContent("body"); check(new RegExp(`Test checkout \\(${plan}\\)`).test(said), `${label} checkout: ${plans.url()} ${said.slice(0, 200)}`);
    }
    log('checkout', 'monthly and yearly reach the test checkout; stopped there');
    await plans.goto(`${ACCOUNT}/`); await plans.screenshot({ path: path.join(shots, 'funnel_08_home.png'), fullPage: true });
    await plans.click('text=Sign out of both apps'); check(/Signed out/.test(await plans.textContent('body')), 'signed out');
    check((await b.read(`${ACCOUNT}/api/me`)).status === 401, 'session closed'); log('sign out');
    await b.signIn('/'); await page.click('text=Delete my account'); await page.waitForSelector('.erase-box'); check(/1 cloud project/.test(await page.textContent('main')), 'the list says what goes'); await shot('09_delete', { fullPage: true });
    await page.fill('#confirm', 'delete'); await page.click('text=Delete account and projects');
    check(/Account deleted/.test(await page.textContent('body')), 'deleted');
    const left = fs.readdirSync(path.join(data, 'spacio', 'users')); check(!left.length, `projects left: ${left}`); check((await b.read(link)).status === 404, 'client link closed'); log('delete account', 'cloud projects and client link gone');
    check(!errors.length, errors.join('; '));
    console.log('funnel: ALL PASSED');
  } catch (e) { console.error(e); await shot('failed').catch(() => {}); process.exitCode = 1; } finally { await browser.close(); stop(); }
})();
