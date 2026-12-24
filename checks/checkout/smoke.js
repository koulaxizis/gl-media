// Weekly checkout smoke test for glarolykoi.net (public pages only).
// Port of the Γλαρόλυκοι routine's smoke.js v2 (2026-12-23) for GitHub Actions.
// SAFETY: it never places an order. Every request that would submit the
// checkout (wc-ajax=checkout, Store API checkout, any POST to the checkout
// page) is aborted before it leaves the browser, and the script never fills
// payment or address fields. It prints only step names, pass/fail and public
// page facts (prices, status codes); no cookies, no headers, no personal data.
// Usage: node smoke.js desktop|phone <outdir>
const fs = require('fs');
const path = require('path');
const { chromium } = require('playwright');

const cfg = JSON.parse(fs.readFileSync(path.join(__dirname, 'config.json'), 'utf8'));
const B = cfg.base;
const tag = process.argv[2] === 'phone' ? 'phone' : 'desktop';
const out = process.argv[3] || '.';
fs.mkdirSync(out, { recursive: true });
const vp = tag === 'phone' ? { width: 360, height: 800 } : { width: 1280, height: 900 };
const esc = s => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

function isOrderSubmit(req) {
  const u = req.url();
  if (/[?&]wc-ajax=checkout\b/.test(u)) return true;
  if (/\/wp-json\/wc\/store(\/v\d+)?\/checkout/.test(u) && req.method() !== 'GET') return true;
  if (req.method() === 'POST' && u.startsWith(B + cfg.urls.checkout)) return true;
  return false;
}

(async () => {
  const steps = [];
  let blocked = 0;
  let challenged = false;
  const S = (n, ok, d) => { steps.push({ n, ok, d }); console.log((ok ? 'OK   ' : 'FAIL ') + n + ' ' + JSON.stringify(d).slice(0, 400)); };
  const br = await chromium.launch();
  const ctx = await br.newContext({ viewport: vp, isMobile: tag === 'phone', hasTouch: tag === 'phone', locale: 'el-GR' });
  await ctx.route('**/*', route => {
    if (isOrderSubmit(route.request())) { blocked++; return route.abort(); }
    return route.continue();
  });
  const p = await ctx.newPage();
  const errs = [];
  p.on('pageerror', e => errs.push(e.message.slice(0, 150)));
  const shot = async n => { await p.screenshot({ path: `${out}/${tag}-${n}.png` }).catch(() => {}); };
  const tap = async loc => { if (tag === 'phone') await loc.tap(); else await loc.click(); };
  const goto = async (url, opts = {}) => {
    const r = await p.goto(url, { waitUntil: 'domcontentloaded', timeout: 60000, ...opts });
    const title = await p.title().catch(() => '');
    if (/just a moment|attention required|ένα λεπτό/i.test(title)) challenged = true;
    return r;
  };
  try {
    const r = await goto(B + '/'); await p.waitForTimeout(3000);
    let cookie = 'none';
    const rej = p.locator('button.cky-btn-reject, #cookie-law-info-bar a:has-text("Απόρριψη όλων")').first();
    if (await rej.isVisible().catch(() => false)) {
      try { await tap(rej); cookie = 'rejected'; await p.waitForTimeout(1500);
        cookie += (await p.locator('#cookie-law-info-bar').isVisible().catch(() => false)) ? ' BUT banner still visible' : ' banner gone';
      } catch (e) { cookie = 'reject click failed: ' + e.message.slice(0, 120); }
    }
    await shot('home');
    S('0 not blocked by Cloudflare', !challenged && r && r.status() === 200, { status: r && r.status(), challenged });
    if (challenged) throw new Error('Cloudflare challenge page: the runner cannot see the shop');
    S('1 home', r.status() === 200 && !cookie.includes('failed'), { status: r.status(), cookie });

    // FiboSearch through the UI
    let hits = [];
    try {
      if (tag === 'phone') {
        const n = p.locator('a:has-text("Απόρριψη")').filter({ visible: true }).first();
        if (await n.isVisible().catch(() => false)) { await tap(n); await p.waitForTimeout(800); }
        await tap(p.locator('.menu-toggle, button.main-header-menu-toggle').filter({ visible: true }).first()); await p.waitForTimeout(1200);
        await tap(p.locator('a.js-dgwt-wcas-enable-mobile-form').filter({ visible: true }).first()); await p.waitForTimeout(1500);
        const vi = p.locator('input.dgwt-wcas-search-input').filter({ visible: true }).first();
        await tap(vi); await vi.fill(cfg.search_term); await p.waitForTimeout(4000);
        hits = (await p.locator('.dgwt-wcas-suggestion').filter({ visible: true }).allInnerTexts()).map(x => x.replace(/\s+/g, ' ')).slice(0, 8);
      } else {
        const si = p.locator('input.dgwt-wcas-search-input').first();
        await si.click({ force: true }); await si.fill(cfg.search_term); await p.waitForTimeout(4000);
        hits = (await p.locator('.dgwt-wcas-suggestion').allInnerTexts()).map(x => x.replace(/\s+/g, ' ')).slice(0, 8);
      }
    } catch (e) { hits = ['ERR ' + e.message.slice(0, 100)]; }
    S('1 search', hits.some(h => new RegExp(esc(cfg.search_term), 'i').test(h)), { hits });

    const addVia = async id => {
      await goto(B + '/?p=' + id); await p.waitForTimeout(2000);
      const btn = p.locator('form.cart button[name="add-to-cart"], form.cart button.single_add_to_cart_button').first();
      const vis = await btn.isVisible().catch(() => false); let err = null;
      if (vis) { try { await tap(btn); } catch (e) { err = e.message.slice(0, 150); } await p.waitForTimeout(3000); }
      return { id, vis, err, stock: await p.locator('.stock').first().textContent().catch(() => null) };
    };
    const cart = async () => {
      await goto(B + cfg.urls.cart); await p.waitForTimeout(2500);
      const t = (await p.locator('.cart_totals, .wc-block-components-sidebar').first().innerText().catch(() => '')).replace(/\s+/g, ' ');
      const items = await p.locator('tr.cart_item, .wc-block-cart-items__row').count();
      return { t, items };
    };
    const E = cfg.expect, P = cfg.products;
    const a = await addVia(P.book_under_35); await shot('product');
    let c = await cart(); await shot('cart-under35');
    S('2 add ' + P.book_under_35, a.vis && !a.err && c.items === 1, a);
    S('3 cart <35', c.t.includes(E.under_35_subtotal) && new RegExp('Box Now:? ?' + esc(E.box_now_fee), 'i').test(c.t)
      && new RegExp('Courier:? ?' + esc(E.courier_fee)).test(c.t) && c.t.includes(E.under_35_total), { t: c.t.slice(0, 500) });
    const more = [];
    for (const id of P.books_to_cross_35) more.push(await addVia(id));
    c = await cart(); await shot('cart-over35');
    S('3 cart ≥35 free', more.every(x => x.vis) && c.items === 1 + more.length && /δωρεάν αποστολή/i.test(c.t)
      && !new RegExp('Box Now:? ?' + esc(E.box_now_fee), 'i').test(c.t), { more, items: c.items, t: c.t.slice(0, 500) });

    await goto(B + '/?p=' + P.three_for_two); await p.waitForTimeout(1500);
    const q = p.locator('form.cart input.qty').first(); if (await q.isVisible().catch(() => false)) await q.fill('3');
    let e3 = null; try { await tap(p.locator('form.cart button.single_add_to_cart_button').first()); } catch (e) { e3 = e.message.slice(0, 150); }
    await p.waitForTimeout(3000);
    c = await cart(); await shot('cart-3for2');
    S('3 «3 για 2»', !e3 && c.t.includes(E.three_for_two_total), { e3, items: c.items, t: c.t.slice(0, 300) });

    // Checkout page: look only. Nothing is typed, nothing is submitted.
    const r2 = await goto(B + cfg.urls.checkout); await p.waitForTimeout(4000); await shot('checkout');
    const html = await p.content();
    const viva = /vivacom|viva/i.test(html); const afm = /ΑΦΜ|timologio|τιμολόγιο/i.test(html);
    const links = await p.locator('a[href*="oroi"], a[href*="terms"], a[href*="ypanachorisi"], a[href*="withdraw"], a[href*="aporrito"], a[href*="privacy"]')
      .evaluateAll(as => [...new Set(as.map(x => x.href))]);
    const ls = {}; const lp = await ctx.newPage();
    for (const l of links.slice(0, 8)) { const rr = await lp.goto(l, { waitUntil: 'domcontentloaded', timeout: 60000 }).catch(() => null); ls[l.replace(B, '')] = rr ? rr.status() : 0; }
    await lp.close();
    S('4 checkout', r2.status() === 200 && viva && afm && Object.values(ls).length > 0 && Object.values(ls).every(s => s === 200), { status: r2.status(), viva, afm, links: ls });

    await goto(B + cfg.urls.cart); await p.waitForTimeout(2000);
    for (let i = 0; i < 6; i++) { const rm = p.locator('a.remove').first(); if (!(await rm.isVisible().catch(() => false))) break; await tap(rm); await p.waitForTimeout(2500); }
    await goto(B + cfg.urls.cart); await p.waitForTimeout(1500);
    const left = await p.locator('tr.cart_item').count(); S('5 empty cart', left === 0, { left });
    S('console page errors', errs.length === 0, { errs });
  } catch (e) { S('exception', false, { e: e.message.slice(0, 300) }); await shot('exception'); }
  S('no order request left the browser', true, { blocked_submits: blocked });
  const ok = steps.every(s => s.ok);
  fs.writeFileSync(`${out}/${tag}.json`, JSON.stringify({ tag, ok, challenged, at: new Date().toISOString(), steps }, null, 1));
  await br.close();
  process.exitCode = ok ? 0 : 1;
})();
