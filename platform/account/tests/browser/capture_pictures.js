// Takes the front page's pictures from the real app (sample project) and the sample report made by the app.
//   PLAYWRIGHT_PATH=... node tests/browser/capture_pictures.js   (needs both services running, see README) then
//   python3 tests/browser/make_media.py <out folder>             (small WebP/JPEG files into app/static/site)
const fs = require('fs'), path = require('path');
const { open, SPACIO } = require('./session.js');
const out = process.env.OUT || '/tmp/rea-pictures';
fs.mkdirSync(out, { recursive: true });
(async () => {
  const { browser, context, page, signIn, openSample } = await open({ deviceScaleFactor: 2, viewport: { width: 1280, height: 900 } });
  const file = (n) => path.join(out, n);
  try {
    await signIn(SPACIO + '/');
    await openSample();
    await page.click('#dock-btn-money');
    await page.waitForSelector('#apAnswer');
    await page.waitForTimeout(800);
    await page.addStyleTag({ content: '.toast{display:none!important}' });
    /** The part of the Money screen from the answer down to the bottom of one of its tables. */
    const part = (last, side) => page.evaluate(([last, side]) => {
      const r = document.querySelector('#apAnswer').getBoundingClientRect(), t = document.querySelector('#apOptions').parentElement.getBoundingClientRect();
      const end = last ? document.querySelector(last).getBoundingClientRect().bottom + side : innerHeight;
      return { x: r.left - side, y: r.top - 8, width: t.width + 2 * side, height: end - r.top + 8 };
    }, [last, side]);
    await page.setViewportSize({ width: 1280, height: 1100 });
    await page.screenshot({ path: file('money.png'), clip: await part('#apSens', 20) });
    const [pdf] = await Promise.all([page.waitForEvent('download', { timeout: 120000 }), page.click('#apReport')]);
    await pdf.saveAs(file('sample-report.pdf'));
    await page.waitForTimeout(500);
    await page.click('#apShare button');
    await page.click('.modal .btn.primary');
    const field = await page.waitForSelector('.modal input[readonly]', { timeout: 60000 });
    const link = await field.inputValue();
    await page.click('.modal .btn');

    const phone = await browser.newContext({ viewport: { width: 390, height: 780 }, deviceScaleFactor: 2 });
    const view = await phone.newPage();
    await view.goto(link);
    await view.evaluate(() => Promise.all([...document.images].map((i) => i.decode())));
    await view.screenshot({ path: file('client-phone.png') });
    const pages = await view.locator('main img').count();
    await view.setViewportSize({ width: 800, height: 566 });
    for (let i = 1; i <= pages; i++) {
      await view.setContent(`<style>body{margin:0}img{width:800px;display:block}</style><img src="${link}/${i}.svg">`);
      await view.evaluate(() => document.images[0].decode());
      await view.screenshot({ path: file(`report-${i}.png`) });
    }
    await page.setViewportSize({ width: 390, height: 900 });
    await page.waitForTimeout(600);
    await page.evaluate(() => document.querySelector('#apAnswer').scrollIntoView());
    await page.waitForTimeout(300);
    await page.evaluate(() => { let e = document.querySelector('#apAnswer'); while ((e = e.parentElement)) if (e.scrollTop > 0) { e.scrollTop -= 30; break; } });
    await page.screenshot({ path: file('money-phone.png'), clip: { ...(await part(null, 14)), height: 560 } });
    // the picture shown when the address is posted in a chat or on LinkedIn
    const pic = (n) => `data:image/png;base64,${fs.readFileSync(file(n)).toString('base64')}`;
    await view.setViewportSize({ width: 1200, height: 630 });
    await view.setContent(`<style>body{margin:0;background:#15232c;color:#f2f4f3;font-family:"Segoe UI",Inter,sans-serif;height:630px;overflow:hidden;position:relative}
      h1{position:absolute;left:56px;top:64px;width:440px;margin:0;font:600 56px/1.05 Inter,"Segoe UI",sans-serif;letter-spacing:-.03em}
      p{position:absolute;left:56px;bottom:48px;width:400px;margin:0;font-size:22px;line-height:1.4;color:#b8c4c9}
      img{position:absolute;left:540px;top:64px;width:900px;border:3px solid #e3a21a;border-radius:4px}</style>
      <h1>Know what a Dubai plot is worth and what fits on it</h1><p>REA Spacio, concept feasibility for plots. Sample figures shown.</p><img src="${pic('money.png')}">`);
    await view.evaluate(() => document.images[0].decode());
    await view.screenshot({ path: file('og.png') });
    console.log(`pictures of ${pages} report pages in ${out}`);
  } finally { await browser.close(); }
})().catch((e) => { console.error(e); process.exit(1); });
