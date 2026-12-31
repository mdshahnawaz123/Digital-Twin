// Run inside a page by the walks in this folder: what a page does wrong for somebody without a mouse or without good sight.
// The same two functions as in tests/browser_keyboard_playwright.js of ArchiTwin Concept.
/** Runs in the page: what is wrong with this window for somebody without a mouse or without good sight. */
function look(sel) {
  const box = [...document.querySelectorAll(sel)].filter((e) => e.getClientRects().length).at(-1); if (!box) return { gone: true };
  const FIELD = 'button, a[href], input:not([type=hidden]), select, textarea, summary, [tabindex="0"]', shown = (e) => e.getClientRects().length && getComputedStyle(e).visibility !== 'hidden';
  const name = (e) => (e.getAttribute('aria-label') || (e.getAttribute('aria-labelledby') || '').split(' ').map((i) => document.getElementById(i)?.textContent || '').join(' ') || [...(e.labels || [])].map((l) => l.textContent).join(' ') || (e.matches('input,select,textarea') ? '' : e.textContent) || e.title || '').trim();
  const rgb = (s) => { const m = s.match(/[\d.]+/g)?.map(Number) || [0, 0, 0, 0]; return m.length > 3 ? m : [...m, 1]; }, lum = (c) => { const f = c.slice(0, 3).map((v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }); return 0.2126 * f[0] + 0.7152 * f[1] + 0.0722 * f[2]; };
  const under = (e) => { let c = [255, 255, 255, 0]; for (let n = e; n && c[3] < 1; n = n.parentElement) { const b = rgb(getComputedStyle(n).backgroundColor), a = c[3] + b[3] * (1 - c[3]); if (a) c = [0, 1, 2].map((i) => (c[i] * c[3] + b[i] * b[3] * (1 - c[3])) / a).concat(a); } return c; };
  const weak = []; const walk = document.createTreeWalker(box, NodeFilter.SHOW_TEXT); while (walk.nextNode()) { const n = walk.currentNode, e = n.parentElement; if (!n.textContent.trim() || !shown(e) || e.closest('svg, option, .sr-only, :disabled')) continue; const st = getComputedStyle(e), fg = rgb(st.color), bg = under(e), a = lum(fg), b = lum(bg), k = (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05), big = parseFloat(st.fontSize) >= 24 || parseFloat(st.fontSize) >= 18.66 && +st.fontWeight >= 700; if (k < (big ? 3 : 4.5)) weak.push([n.textContent.trim().slice(0, 30), +k.toFixed(2)]); }
  const r = box.getBoundingClientRect(), f = [...box.querySelectorAll(FIELD)].filter(shown).filter((e) => !e.disabled);
  return { role: box.getAttribute('role'), modal: box.getAttribute('aria-modal'), name: name(box) && (box.getAttribute('aria-label') || box.getAttribute('aria-labelledby')) ? 1 : 0, inside: box.contains(document.activeElement), n: f.length, unnamed: f.filter((e) => !name(e)).map((e) => e.outerHTML.slice(0, 90)), weak, fits: r.left >= -1 && r.right <= innerWidth + 1 && r.top >= -1 && r.bottom <= innerHeight + 1, dir: getComputedStyle(box).direction };
}
/** Is the element with the keyboard marked? Compared with how it looks without the keyboard. */
function marked() {
  const e = document.activeElement; if (!e || e === document.body) return 'nothing has the keyboard'; const box = e.matches('input[type=radio],input[type=checkbox]') ? e.closest('label') || e : e;
  const face = (x) => { const s = getComputedStyle(x); return [s.outlineStyle === 'none' || parseFloat(s.outlineWidth) === 0 ? '' : s.outline, s.boxShadow, s.borderColor, s.backgroundColor].join('|'); };
  const on = [face(e), face(box)]; e.blur(); const off = [face(e), face(box)]; e.focus({ preventScroll: true }); return on.join() !== off.join() ? '' : (e.id || e.textContent.trim().slice(0, 30) || e.outerHTML.slice(0, 60));
}
module.exports = { look, marked };
