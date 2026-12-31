// Shared by the browser walks and the picture capture: one Chromium with the three local test addresses mapped to this computer.
const http = require('http');
const { chromium } = require(require.resolve('@playwright/test', { paths: [process.env.PLAYWRIGHT_PATH || __dirname] }));
const ACCOUNT = 'http://account.rea.test:8080', SPACIO = 'http://spacio.rea.test:8081', TWIN = 'http://twin.rea.test:8811';

exports.ACCOUNT = ACCOUNT; exports.SPACIO = SPACIO; exports.TWIN = TWIN;
exports.open = async (options = {}) => {
  const browser = await chromium.launch({ args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--host-resolver-rules=MAP *.rea.test 127.0.0.1', '--no-proxy-server'] });
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, acceptDownloads: true, ...options });
  // browsers give this only to https pages, as on the real server
  await context.addInitScript(() => { if (!crypto.randomUUID) crypto.randomUUID = () => '10000000-1000-4000-8000-100000000000'.replace(/[018]/g, (c) => (+c ^ (crypto.getRandomValues(new Uint8Array(1))[0] & (15 >> (+c / 4)))).toString(16)); });
  const page = await context.newPage();
  page.setDefaultTimeout(30000);
  /** GET with this browser's cookies (Playwright's own requests cannot resolve the .test names). */
  const read = async (url) => {
    const u = new URL(url), cookies = await context.cookies(url);
    return new Promise((ok, bad) => http.get({ host: '127.0.0.1', port: u.port, path: u.pathname + u.search, headers: { Host: u.host, Cookie: cookies.map((c) => `${c.name}=${c.value}`).join('; ') } },
      (r) => { let d = ''; r.on('data', (x) => (d += x)); r.on('end', () => ok({ status: r.statusCode, headers: r.headers, text: d })); }).on('error', bad));
  };
  const signIn = async (next) => {
    await page.goto(`${ACCOUNT}/login?next=${encodeURIComponent(next)}`);
    await page.click('text=Continue with Test Account');
  };
  /** From the project list: open the sample the way a new person does, and close the welcome tour. */
  const openSample = async () => {
    await page.locator('#projectGrid >> text=Sample project').first().click();
    await page.waitForURL(/app\.html/);
    await page.waitForFunction(() => window.S?.project?.alternatives?.length && window.S?.D && window.S?.scene, null, { timeout: 90000 });
    const tour = page.locator('#spacio-first-run-guide');
    await tour.waitFor({ timeout: 15000 }).then(() => tour.locator('button').first().click(), () => {});
  };
  return { browser, context, page, read, signIn, openSample };
};
