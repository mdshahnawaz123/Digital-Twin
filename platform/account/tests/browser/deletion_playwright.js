// Subscription states and deleting an account, walked in a real browser with all three services running on this computer: the account
// service, ArchiTwin Concept and ArchiTwin Hub. Paddle and the sign-in provider are stand-ins; nothing is paid. At the end every file of
// the three services is searched for the person who left.
//   PLAYWRIGHT_PATH=<folder with @playwright/test> SPACIO_DIR=<rea_spacio> HUB_PYTHON=<python of the Hub> node tests/browser/deletion_playwright.js
const { spawn } = require('child_process');
const fs = require('fs'), os = require('os'), path = require('path');
const { open, ACCOUNT, SPACIO, TWIN } = require('./session.js');
const { look, marked } = require('./a11y.js');
const here = path.resolve(__dirname, '../..'), hubDir = path.resolve(here, '../../backend'), spacioDir = process.env.SPACIO_DIR || path.resolve(here, '../../../rea_spacio');
const data = fs.mkdtempSync(path.join(os.tmpdir(), 'rea_leave_')), shots = process.env.SHOTS || data, key = 'k'.repeat(40), py = process.env.PYTHON || 'python3';
let bad = 0; const R = {}, t = (n, v, x) => { R[n] = { pass: !!v, ...(x === undefined ? {} : { seen: x }) }; if (!v) bad++; console.log(v ? 'ok  ' : 'FAIL', n, x === undefined || v ? '' : JSON.stringify(x).slice(0, 700)); };
const ANA = { sub: 'g-ana-4711', name: 'Ana Quillfeather', email: 'ana.quillfeather@example.com' }, BEN = { sub: 'g-ben-0815', name: 'Ben Oak', email: 'ben.oak@example.com' };
const files = (d) => fs.readdirSync(d, { withFileTypes: true }).flatMap((e) => (e.isDirectory() ? files(path.join(d, e.name)) : [path.join(d, e.name)]));

(async () => {
  const kids = [
    spawn(py, ['tests/browser/local_platform.py'], { cwd: here, stdio: ['ignore', 'ignore', fs.openSync(path.join(shots, 'account.log'), 'w')], env: { ...process.env, PORT: '8080', BASE_URL: ACCOUNT, APP_ORIGINS: `${SPACIO},${TWIN}`,
      COOKIE_DOMAIN: '.rea.test', DATABASE_URL: `sqlite:///${data}/account.db`, SERVICE_KEY: key, ACCOUNT_TEST_FAKE_OAUTH: '1', FREE_CREDITS: '500', PADDLE_ENV: 'sandbox', PADDLE_API_KEY: 'stand-in', PADDLE_WEBHOOK_SECRET: 'stand-in-secret', MAX_FREE_PER_DEVICE: '5',
      PADDLE_PRICE_ID: 'pri_month', PADDLE_PRICE_ID_YEARLY: 'pri_year', PLAN_PRICE: '39', PLAN_PRICE_YEARLY: '390', PLAN_CURRENCY: 'USD', CONTACT_EMAIL: 'hello@sample-firm.example', APP_INTERNAL_URLS: 'http://spacio:8081,http://twin:8811' } }),
    spawn(py, ['server.py'], { cwd: spacioDir, stdio: 'ignore', env: { ...process.env, PORT: '8081', PYTHONDONTWRITEBYTECODE: '1', SPACIO_HOSTED: '1', SPACIO_PUBLIC_ORIGIN: SPACIO, ACCOUNT_URL: ACCOUNT, ACCOUNT_INTERNAL_URL: 'http://127.0.0.1:8080',
      ACCOUNT_SERVICE_KEY: key, SPACIO_DATA_DIR: path.join(data, 'spacio') } }),
    spawn(process.env.HUB_PYTHON || py, ['-m', 'uvicorn', 'app.main:app', '--port', '8811', '--log-level', 'warning'], { cwd: hubDir, stdio: ['ignore', 'ignore', fs.openSync(path.join(shots, 'hub.log'), 'w')], env: { ...process.env, PYTHONDONTWRITEBYTECODE: '1', MT_HOSTED: '1', MT_AUTH_ENABLED: 'true',
      MT_PUBLIC_ORIGIN: TWIN, ACCOUNT_URL: ACCOUNT, ACCOUNT_INTERNAL_URL: 'http://127.0.0.1:8080', ACCOUNT_SERVICE_KEY: key, MT_DATA_DIR: path.join(data, 'hub') } }),
  ];
  const a = await open(), b = await open(), errors = [], { page } = a;
  for (const s of [a, b]) s.page.on('pageerror', (e) => errors.push(e.message));
  const phone = { width: 390, height: 844 }, desk = { width: 1440, height: 900 };
  const views = async (n) => { for (const [k, v] of [['1440x900', desk], ['390x844', phone]]) { await page.setViewportSize(v); await page.waitForTimeout(300); await page.screenshot({ path: path.join(shots, `${n}-${k}.png`), fullPage: true }); const wide = await page.evaluate(() => document.documentElement.scrollWidth > innerWidth); if (wide) t(`${n}: fits on ${k}`, false); const s = await page.evaluate(look, 'body'); if (s.weak.length || s.unnamed.length) t(`${n}: contrast and names on ${k}`, false, { weak: s.weak, unnamed: s.unnamed }); } await page.setViewportSize(desk); };
  /** Both languages in both sizes; ar = false for a page that is the answer to a form and cannot be opened again. */
  const both = async (n, ar = true) => { await views(n); if (!ar) return; const u = page.url(); await page.goto(u + (u.includes('?') ? '&' : '?') + 'lang=ar'); const left = await page.evaluate(() => { const c = document.body.cloneNode(true); c.querySelectorAll('svg, bdi, style').forEach((x) => x.remove()); return (c.textContent.replace(/ArchiTwin( Concept| Hub)?|Paddle|DELETE|English|IFC|DXF|Excel|PDF|XLSX|COBie|REA for Revit|Revit|BIM|ArcGIS|GIS|CAD|DBC|IBC|NRM1|ACC|BOQ|USD|ZIP|Autodesk Construction Cloud/g, '').match(/[A-Za-z]{3,}/g) || []); }), dir = await page.evaluate(() => document.documentElement.dir); t(`${n}: the Arabic page is complete and right to left`, !left.length && dir === 'rtl', left); await views(`${n}-ar`); await page.goto(u); };
  const paddle = async (what) => { const r = await a.read(`${ACCOUNT}/test-paddle?do=${what}`); if (r.status !== 200) throw new Error(`${what}: ${r.text}`); return r.text; };
  const words = async () => (await page.innerText('main, .solo')).replace(/\s+/g, ' ');
  const enter = async (s, who) => { await s.read(`${ACCOUNT}/test-person?${new URLSearchParams(who)}`); await s.signIn(`${SPACIO}/`); await s.page.waitForURL(`${SPACIO}/`); };
  /** JSON to an app from inside its own page, as its screen does it. */
  const call = (s, method, url, body, headers = {}) => s.page.evaluate(async ([m, u, x, h]) => { const r = await fetch(u, { method: m, headers: { 'Content-Type': 'application/json', ...h }, body: x === undefined ? undefined : JSON.stringify(x) }); const j = await r.json().catch(() => ({})); return { status: r.status, ...(Array.isArray(j) ? { list: j } : j) }; }, [method, url, body, headers]);
  const hub = async (s) => { await s.page.goto(`${TWIN}/api/auth/rea?next=/`); await s.page.waitForFunction(() => document.getElementById('user-role-badge')?.textContent.length > 0, null, { timeout: 60000 }); return { 'X-CSRF-Token': (await call(s, 'GET', '/api/auth/status')).csrf_token }; };
  try {
    for (let i = 0; i < 120; i++) { const up = await Promise.all([`${ACCOUNT}/healthz`, `${SPACIO}/api/health`, `${TWIN}/api/health`].map((u) => a.read(u).then((r) => r.status === 200, () => false))); if (up.every(Boolean)) break; await page.waitForTimeout(500); }

    // ------------------------------------------------ Ana's and Ben's work
    await enter(a, ANA); await enter(b, BEN);
    const me = JSON.parse((await a.read(`${ACCOUNT}/api/me`)).text).user.id;
    const plan = (name, comments = []) => ({ project: { name, comments, alternatives: [] } });
    const own = await call(a, 'POST', '/api/projects', plan('Ana Marina')), gone = await call(a, 'POST', '/api/projects', plan('Ana Old Idea')); await call(a, 'DELETE', `/api/projects/${gone.id}`);
    const bens = await call(b, 'POST', '/api/projects', plan('Ben Tower'));
    t('projects are made', own.id && gone.id && bens.id, { own, gone, bens });
    for (const [host, guest, id] of [[a, b, own.id], [b, a, bens.id]]) { const inv = await call(host, 'POST', `/api/projects/${id}/team/invite`, { role: 'editor' }), token = String(inv.url || '').split('join=').pop(); const j = await call(guest, 'POST', '/api/join', { token }); if (j.status !== 200) t('a colleague joins', false, { inv, j }); }
    const doc = await call(a, 'GET', `/api/projects/${bens.id}`), said = { ...doc.project, comments: [{ id: 'c-ana-1', alt: 'a1', mass: null, at: [0, 0, 0], text: 'Check the stair width', by: ANA.name, when: '2026-12-31T10:00:00Z', done: false, replies: [] }] };
    const put = await call(a, 'PUT', `/api/projects/${bens.id}`, { project: said, base: doc.version, base_version: doc.version, by: ANA.name }); t("Ana comments in Ben's project", put.status === 200, put);
    const ha = await hub(a), hb = await hub(b), pa = await call(a, 'POST', '/api/projects', { name: 'Ana Hub Site' }, ha), pb = await call(b, 'POST', '/api/projects', { name: 'Ben Hub Site' }, hb); t('Hub projects are made', pa.id && pb.id, { pa, pb });
    const hl = await call(a, 'POST', `/api/projects/${pa.id}/share-links`, { label: 'client', days: 30 }, ha); t('and a link to one', hl.status < 300, hl);

    // ------------------------------------------------ the states of a subscription
    await page.goto(`${ACCOUNT}/`); await both('1-no-subscription');
    await page.goto(`${ACCOUNT}/billing/subscribe`); await page.click('text=Pay (test)'); await page.click('text=Back to ArchiTwin'); await page.waitForURL((u) => u.pathname === '/billing/done' || u.pathname === '/'); await both('2-paid'); await page.goto(`${ACCOUNT}/`); t('paid: the account says so', /Pro|subscription/i.test(await words()) && !/did not go through/.test(await words()), await words());
    await page.goto(`${ACCOUNT}/billing/subscribe`); t('subscribing again opens no second checkout', !/test-checkout/.test(page.url()), page.url());
    await page.goto(`${ACCOUNT}/account/delete`); t('running: the account cannot be deleted', /Cancel the subscription first/.test(await words()) && !await page.locator('#confirm').count(), await words()); await both('3-delete-refused');
    await paddle('fail'); await page.goto(`${ACCOUNT}/`); t('failed payment: said, with the way to the card', /payment|card/i.test(await words()) && await page.locator('a[href*="to=card"]').count() > 0, await words()); await both('4-failed-payment');
    await page.goto(`${ACCOUNT}/account/delete`); t('failed payment: the account cannot be deleted', !await page.locator('#confirm').count(), await words());
    await page.waitForTimeout(31000);                                                                    // the apps remember an answer for half a minute
    await page.goto(`${SPACIO}/`); await page.waitForSelector('#acct-btn.needs-look'); t('failed payment: Concept marks the account button', true);
    await page.goto(`${TWIN}/`); await page.waitForSelector('#menu-user-btn.needs-look', { timeout: 60000 }); const told = await page.textContent('#app-toast').catch(() => ''); await page.click('#menu-user-btn'); const note = await page.evaluate(() => { const n = document.getElementById('billing-note'); return { text: n.innerText, href: n.querySelector('a')?.href, seen: !!n.getClientRects().length }; }); t('failed payment: the Hub says it in the menu and once on the screen', /did not go through/.test(note.text) && /did not go through/.test(told) && note.seen && note.href === `${ACCOUNT}/billing/portal?to=card`, { note, told }); { const ai = await page.evaluate(() => ({ shown: ['toggle-ask-btn', 'ai-status-badge', 'ai-connect-btn', 'mt-local-ai-btn'].filter((i) => document.getElementById(i)?.getClientRects().length), said: document.querySelector('.menu-ai-note').getClientRects().length > 0 && document.querySelector('.menu-ai-note').innerText })); t('the web Hub shows no AI button and says that AI is in the desktop version', !ai.shown.length && /desktop version/.test(ai.said), ai); } await page.screenshot({ path: path.join(shots, '5-hub-failed-payment-1440x900.png') });
    await paddle('renew'); await page.goto(`${ACCOUNT}/`); t('paid after all: all is well again', !/did not go through|Payment failed/i.test(await words()), await words());
    await paddle('cancel'); await page.goto(`${ACCOUNT}/`); t('cancelled: the last day is said', /ends on|until/i.test(await words()), await words()); await both('6-cancelled');
    await page.goto(`${ACCOUNT}/account/delete`); t('cancelled but still running: the account cannot be deleted, and the day is said', /still runs/.test(await words()) && /ends on \d+/.test(await words()) && !await page.locator('#confirm').count(), await words()); await both('7-delete-refused-until-the-end');
    await paddle('down'); await page.goto(`${ACCOUNT}/account/delete`); t('Paddle cannot be asked: nothing is deleted', /could not be checked/.test(await words()), await words()); await paddle('up');
    await paddle('end&tell=0'); await page.goto(`${ACCOUNT}/account/delete`); t('ended, and the message was lost: found out by asking Paddle', await page.locator('#confirm').count() === 1, await words()); await page.goto(`${ACCOUNT}/`); t('ended: the account says so', /ended/i.test(await words()), await words()); await both('8-ended');

    // ------------------------------------------------ deleting
    await page.goto(`${ACCOUNT}/account/delete`); await page.waitForSelector('.erase-box'); const list = await words();
    t('the page lists what goes in both apps and who loses something', list.includes('Ana Marina') && /1 other person/.test(list) && /1 project in the trash/.test(list) && /1 link/.test(list), list); await both('9-delete');
    const zips = []; for (const h of await page.locator('a:has-text("Download a copy")').evaluateAll((x) => x.map((y) => y.href))) { const [d] = await Promise.all([page.waitForEvent('download'), page.evaluate((u) => { location.href = u; }, h)]); zips.push([d.suggestedFilename(), fs.statSync(await d.path()).size]); } t('a copy of the projects from both apps', zips.length === 2 && zips.every(([n, s]) => /\.zip$/.test(n) && s > 300), zips);
    // with the keyboard only, in Arabic: from the top of the page to the box, a wrong word, then the right one
    await page.goto(`${ACCOUNT}/account/delete?lang=ar`); await page.waitForSelector('#confirm'); const stops = [], plain = []; for (let i = 0; i < 40; i++) { await page.keyboard.press('Tab'); const [m, id] = [await page.evaluate(marked), await page.evaluate(() => document.activeElement.id)]; stops.push(id); if (m) plain.push(m); if (id === 'confirm') break; }
    t('keys only: Tab reaches the box, and every stop on the way is marked', stops.at(-1) === 'confirm' && !plain.length, { stops, plain }); await page.keyboard.type('yes'); await page.keyboard.press('Enter'); await page.waitForSelector('#confirm-no');
    const no = await page.evaluate(() => { const e = document.activeElement; return { at: e.id, invalid: e.getAttribute('aria-invalid'), why: document.getElementById(e.getAttribute('aria-describedby'))?.textContent, alert: document.getElementById('confirm-no').getAttribute('role') }; }); await views('9b-wrong-word-ar');
    t('another word deletes nothing: said on the page as an alert, the keyboard is in the box', no.at === 'confirm' && no.invalid === 'true' && /لم يُحذف شيء/.test(no.why) && no.alert === 'alert' && JSON.parse((await a.read(`${ACCOUNT}/api/me`)).text).user.id === me, no);
    await page.focus('#confirm'); await page.keyboard.type('حذف'); await page.keyboard.press('Enter'); await page.waitForSelector('text=حُذف الحساب'); await views('10-deleted-ar'); t('deleted with the keyboard and the Arabic word', true);

    // ------------------------------------------------ what is left
    const all = files(data), seen = (w) => all.filter((f) => fs.readFileSync(f).includes(w)).map((f) => path.relative(data, f));
    for (const w of [ANA.name, ANA.email, ANA.sub, 'Ana Marina', 'Ana Old Idea', 'Ana Hub Site', 'Quillfeather']) t(`no file of the three services holds "${w}"`, !seen(w).length, seen(w));
    const num = seen(me); t('the account number stands only in the account service, beside the Paddle numbers', num.every((f) => /^account\.db/.test(f)), num);
    t('a signed-in browser is out of both apps', (await a.read(`${SPACIO}/api/projects`)).status === 401 && (await a.read(`${TWIN}/api/projects`)).status === 401);
    await b.page.goto(`${SPACIO}/`); const after = await call(b, 'GET', `/api/projects/${bens.id}`), lost = await call(b, 'GET', `/api/projects/${own.id}`); t("Ben's project is whole: the comment stays without her name", after.status === 200 && after.project.comments?.[0]?.text === 'Check the stair width' && after.project.comments[0].by === 'Former member', after.project?.comments); t("Ana's project is gone for Ben too", [403, 404].includes(lost.status), lost.status);
    await b.page.goto(`${TWIN}/`); const bh = await call(b, 'GET', '/api/projects'); t("Ben's Hub project is still there", (bh.list || []).some((x) => x.name === 'Ben Hub Site') && !(bh.list || []).some((x) => /Ana/.test(x.name)), bh);
    const cl = String(hl.url || hl.path || ''); if (cl) t('the link to her Hub project is closed', (await b.read(cl.startsWith('http') ? cl : TWIN + cl)).status !== 200 || !/Ana Hub Site/.test((await b.read(cl.startsWith('http') ? cl : TWIN + cl)).text));

    await enter(a, ANA); const back = JSON.parse((await a.read(`${ACCOUNT}/api/me`)).text); t('coming back: a new, empty account without a second gift', back.user.id !== me && back.credits === 0, back); await page.goto(`${ACCOUNT}/`); t('and the page says why', /given once/.test(await words()), await words()); await both('11-back-again');
    t('no script error', !errors.length, errors);
  } catch (e) { t('finished', false, e.stack.slice(0, 1200)); await page.screenshot({ path: path.join(shots, 'stopped.png') }).catch(() => {}); } finally {
    fs.writeFileSync(path.join(shots, 'deletion-walk.json'), JSON.stringify(R, null, 1)); await a.browser.close(); await b.browser.close(); kids.forEach((k) => k.kill()); console.log(bad ? `deletion walk: ${bad} FAILED` : 'deletion walk: ALL PASSED'); process.exit(bad ? 1 : 0);
  }
})();
