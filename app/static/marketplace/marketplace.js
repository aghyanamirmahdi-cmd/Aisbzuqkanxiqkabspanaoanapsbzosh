import { h, api, toast, guard, field, empty, badge, fa, fmt, openModal, confirmBox } from '/static/common.js?v=20261206-4';

const API = '/api/m/marketplace';
const money = (n, c = 'IRR') => {
  if (c === 'IRR') return fa(Number(n) || 0) + ' ریال';
  try { const d = new Intl.NumberFormat('en', { style: 'currency', currency: c }).resolvedOptions().maximumFractionDigits; return new Intl.NumberFormat('fa-IR', { style: 'currency', currency: c, maximumFractionDigits: d }).format((Number(n) || 0) / (10 ** d)); }
  catch (_) { return fa(Number(n) || 0) + ' ' + c; }
};
const ST = { pending_payment: 'در انتظار پرداخت', paid: 'پرداخت‌شده', processing: 'در حال آماده‌سازی', shipped: 'ارسال‌شده', delivered: 'تحویل‌شده', completed: 'تکمیل‌شده', cancelled: 'لغوشده', refunded: 'بازپرداخت‌شده', partially_refunded: 'بازپرداخت جزئی', refund_required: 'نیازمند بازپرداخت',
  draft: 'پیش‌نویس', pending_review: 'در انتظار بررسی', published: 'منتشرشده', rejected: 'ردشده', archived: 'بایگانی', approved: 'تأییدشده', suspended: 'تعلیق', closed: 'بسته', active: 'فعال', applied: 'درخواست‌شده', revoked: 'لغوشده',
  requested: 'درخواست‌شده', manual_refunded: 'بازپرداخت شد', failed: 'ناموفق', processing_: 'در حال پردازش' };
const TONE = { paid: 'ok', completed: 'ok', delivered: 'ok', published: 'ok', approved: 'ok', active: 'ok', manual_refunded: 'ok', cancelled: 'err', rejected: 'err', refunded: 'err', suspended: 'err', refund_required: 'err', closed: 'err', failed: 'err' };
const st = s => badge(ST[s] || s, TONE[s] || 'warn');
const card = (title, ...kids) => h('article', { class: 'card mp-card' }, title ? h('h3', {}, title) : null, ...kids);
const row = (...k) => h('div', { class: 'row mp-row' }, ...k);
const img = (key, alt, cls = '') => key ? h('img', { src: API + '/media/' + key.split('/').pop(), alt: alt || '', loading: 'lazy', class: cls }) : null;
const toEn = s => String(s ?? '').replace(/[۰-۹]/g, d => '۰۱۲۳۴۵۶۷۸۹'.indexOf(d)).replace(/[٠-٩]/g, d => '٠١٢٣٤٥٦٧٨٩'.indexOf(d));
const num = el => Number(toEn(el.value).replace(/[^\d]/g, '') || 0);
const sel = (opts, val) => { const s = h('select', {}, opts.map(([v, l]) => h('option', { value: String(v) }, l))); if (val != null) s.value = String(val); return s; };
const check = (on = false) => { const c = h('input', { type: 'checkbox' }); c.checked = !!on; return c; };
const stat = (label, value) => h('div', { class: 'mp-stat' }, h('span', { class: 'mut' }, label), h('b', {}, value));
const wide = m => { m.el.classList.add('wide'); return m; };
const fmtZ = s => fmt(String(s || '').replace(/Z$/, '')); // تاریخ‌های ISO-با-Z را برای fmt (که خودش Z می‌افزاید) آماده می‌کند
const toLocalInput = iso => { if (!iso) return ''; const d = new Date(iso); if (isNaN(d)) return ''; const p = n => String(n).padStart(2, '0'); return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`; };
const fromLocalInput = v => (v ? new Date(v).toISOString() : null);
function countdown(iso) {
  const end = new Date(iso).getTime(), el = h('span', { class: 'mp-countdown' }); let seen = 0;
  const tick = () => { const s = Math.floor((end - Date.now()) / 1000); if (s <= 0) { el.textContent = 'تخفیف به پایان رسید؛ صفحه را تازه کنید'; return true; }
    const d = Math.floor(s / 86400), p = n => fa(String(n).padStart(2, '0')); el.textContent = '⏱ ' + (d ? fa(d) + ' روز و ' : '') + [Math.floor(s % 86400 / 3600), Math.floor(s % 3600 / 60), s % 60].map(p).join(':'); return false; };
  tick(); const t = setInterval(() => { if (el.isConnected) seen = 1; else if (seen || ++seen > 20) return clearInterval(t); if (tick()) clearInterval(t); }, 1000); return el;
}
const stars = (avg, count) => (count ? h('span', { class: 'mp-stars', title: fa(avg) + ' از ۵' }, '★ ', fa(avg), h('span', { class: 'mut' }, ` (${fa(count)} نظر)`)) : null);
const starsText = n => '★'.repeat(n) + '☆'.repeat(5 - n);
function starPick(val = 0) {
  let v = val; const wrap = h('div', { class: 'mp-starpick', role: 'radiogroup', 'aria-label': 'امتیاز' });
  const draw = () => wrap.replaceChildren(...[1, 2, 3, 4, 5].map(i => h('button', { type: 'button', class: 'mp-star' + (i <= v ? ' on' : ''), role: 'radio', 'aria-checked': String(i === v), 'aria-label': fa(i) + ' ستاره', onclick: () => { v = i; draw(); } }, '★')));
  draw(); return { el: wrap, get: () => v };
}
function reviewCard(r, actions) {
  return h('div', { class: 'card mp-review' }, row(h('b', {}, r.author), h('span', { class: 'mp-stars', 'aria-label': fa(r.rating) + ' از ۵' }, starsText(r.rating)), r.product_name ? h('span', { class: 'mut' }, r.product_name) : null,
    h('span', { class: 'mut' }, fmtZ(r.created_at) + (r.edited ? ' (ویرایش‌شده)' : '')), r.mine ? badge('نظر شما', 'ok') : null),
    r.body ? h('p', { class: 'mp-reviewtext' }, r.body) : null,
    r.vendor_reply ? h('div', { class: 'mp-reply' }, h('b', {}, 'پاسخ فروشنده: '), h('span', {}, r.vendor_reply)) : null, actions || null);
}

function bars(series, key = 'gross_minor') {
  const max = Math.max(1, ...series.map(s => s[key]));
  return h('div', { class: 'mp-chart', role: 'img', 'aria-label': 'نمودار روزانه' }, series.map(s => h('div', { class: 'mp-bar', title: `${s.date} · ${fa(s[key])}` }, h('i', { style: `height:${Math.max(2, Math.round(s[key] / max * 100))}%` }))));
}
function statCards(x, c = 'IRR') {
  const cards = [stat('تعداد فروش', fa(x.units)), stat('تعداد سفارش', fa(x.orders)), stat('تعداد خریدار', fa(x.customers)), stat('فروش ناخالص', money(x.gross_minor, c)), stat('تخفیف داده‌شده', money(x.discount_minor, c))];
  if (x.commission_minor != null) cards.push(stat('کمیسیون پلتفرم', money(x.commission_minor, c)), stat('سهم خالص فروشنده', money(x.net_minor, c)));
  if (x.refunds_minor != null) cards.push(stat('بازپرداخت‌ها', money(x.refunds_minor, c)));
  return h('div', { class: 'mp-stats' }, cards);
}
const daysSelect = onchange => { const s = sel([[7, '۷ روز اخیر'], [30, '۳۰ روز اخیر'], [90, '۹۰ روز اخیر'], [365, 'یک سال اخیر']], 30); s.addEventListener('change', () => onchange(Number(s.value))); return s; };
function productStatsTable(rows, c = 'IRR', showVendor = false) {
  if (!rows.length) return empty('box', 'محصولی برای نمایش نیست');
  const fin = rows.some(r => r.net_minor != null);
  const head = ['محصول', showVendor ? 'فروشگاه / فروشنده' : 'فروشگاه', 'موجودی', 'تعداد فروش', 'سفارش', 'خریدار', 'فروش ناخالص', 'تخفیف', fin ? 'سهم خالص' : null, 'آخرین فروش'].filter(Boolean);
  return h('div', { class: 'scroll' }, h('table', { class: 'mp-table' }, h('thead', {}, h('tr', {}, head.map(t => h('th', { scope: 'col' }, t)))),
    h('tbody', {}, rows.map(r => h('tr', {}, h('td', {}, img(r.image, r.name, 'mp-thumb'), ' ', r.name, ' ', st(r.status)), h('td', {}, showVendor ? `${r.store_name} (#${r.vendor_id})` : r.store_name),
      h('td', {}, r.product_type === 'physical' ? fa(r.stock_qty) : '—'), h('td', {}, fa(r.units)), h('td', {}, fa(r.orders)), h('td', {}, fa(r.customers)), h('td', {}, money(r.gross_minor, c)), h('td', {}, money(r.discount_minor, c)),
      fin ? h('td', {}, money(r.net_minor, c)) : null, h('td', {}, r.last_sale_at ? fmt(r.last_sale_at) : '—'))))));
}

export function mount(root, { user } = {}) {
  let tab = 'products', q = '', status = null, psort = 'new', onlySale = false;
  const isOwner = user?.role === 'owner';
  const content = h('div', { class: 'mp-stack' }), nav = h('div', { class: 'mp-tabs', role: 'tablist' });
  const search = h('input', { type: 'search', placeholder: 'جست‌وجوی فروشگاه یا محصول…', class: 'mp-search' });
  const tabs = [['products', 'محصولات'], ['stores', 'فروشگاه‌ها'], ['cart', 'سبد خرید'], ['orders', 'سفارش‌های من'], ['wallet', 'کیف پول'], ['vendor', 'پنل فروشنده']];
  if (isOwner) tabs.push(['admin', 'مدیریت بازار']);
  const go = t => { tab = t; search.hidden = !['products', 'stores'].includes(t); draw(); };
  const reload = () => draw();

  // ───────────── خریدار ─────────────
  const priceBlock = p => h('div', { class: 'mp-price' }, p.discount_minor > 0 ? h('s', { class: 'mut' }, money(p.price_minor, p.currency)) : null, h('strong', {}, money(p.final_price_minor, p.currency)),
    p.discount_minor > 0 ? badge('٪' + fa(Math.round(p.discount_minor * 100 / Math.max(1, p.price_minor))) + ' تخفیف', p.on_sale ? 'warn' : 'ok') : null,
    p.on_sale && p.sale_ends_at ? h('span', { class: 'mp-sale' }, '🔥 ', countdown(p.sale_ends_at)) : null,
    p.upcoming_sale ? h('span', { class: 'mut mp-sale-soon' }, 'تخفیف ویژه از ' + fmtZ(p.upcoming_sale.starts_at)) : null);
  const addCart = async (pid, qty = 1) => { await api('POST', API + '/cart/items', { product_id: pid, quantity: qty }); toast('به سبد خرید اضافه شد'); };
  async function productModal(id) {
    const p = await api('GET', API + '/products/' + id);
    const keys = [p.image, ...(p.images || [])].filter(Boolean); const big = h('div', { class: 'mp-product-image big' }, keys[0] ? img(keys[0], p.name) : '🛍️');
    const thumbs = keys.length > 1 ? h('div', { class: 'row' }, keys.map(k => h('button', { type: 'button', class: 'mp-thumbbtn', onclick: () => big.replaceChildren(img(k, p.name)) }, img(k, p.name, 'mp-thumb')))) : null;
    const qty = h('input', { type: 'number', min: '1', max: p.product_type === 'physical' ? '1000' : '1', value: '1', class: 'mp-qty' });
    const rev = await reviewsBox(p).catch(() => null);
    openModal(p.name, big, thumbs, h('p', { class: 'mut' }, p.store_name), stars(p.rating_avg, p.rating_count), priceBlock(p), p.short_description ? h('p', {}, p.short_description) : null, h('div', { class: 'mp-desc' }, p.description),
      p.available ? row(h('label', {}, 'تعداد: ', qty), h('button', { class: 'btn', type: 'button', onclick: guard(() => addCart(p.id, Math.max(1, Number(qty.value) || 1))) }, 'افزودن به سبد')) : badge('ناموجود', 'err'), rev);
  }
  async function reviewsBox(p) {
    const box = h('div', { class: 'stack mp-reviews' }); let sort = 'new';
    const load = async () => {
      const d = await api('GET', `${API}/products/${p.id}/reviews?sort=${sort}&page_size=30`), s = d.summary;
      const head = h('div', { class: 'mp-revhead' }, h('div', { class: 'mp-avg' }, h('b', {}, s.count ? fa(s.avg) : '—'), h('span', { class: 'mut' }, ' از ۵'), h('div', { class: 'mut' }, s.count ? fa(s.count) + ' نظر' : 'هنوز نظری ثبت نشده')),
        h('div', { class: 'mp-dist' }, [5, 4, 3, 2, 1].map(i => h('div', { class: 'mp-distrow' }, h('span', {}, fa(i) + ' ★'), h('div', { class: 'mp-distbar' }, h('i', { style: `width:${s.count ? Math.round(s.distribution[i] * 100 / s.count) : 0}%` })), h('span', { class: 'mut' }, fa(s.distribution[i]))))));
      let form = null; const my = d.my_review;
      if (d.can_review) {
        const pick = starPick(my ? my.rating : 0), txt = h('textarea', { rows: 3, maxlength: 2000, placeholder: 'تجربهٔ خود را بنویسید (اختیاری)' }); txt.value = my ? my.body : '';
        form = h('div', { class: 'card stack' }, h('b', {}, my ? 'ویرایش نظر شما' : 'نظر شما'), my && my.status === 'hidden' ? h('p', { class: 'mut' }, 'نظر شما توسط مدیر مخفی شده است.') : null, pick.el, txt,
          row(h('button', { class: 'btn sm', type: 'button', onclick: guard(async () => { if (!pick.get()) throw new Error('امتیاز را انتخاب کنید'); await api('PUT', `${API}/products/${p.id}/reviews/mine`, { rating: pick.get(), body: txt.value }); toast('نظر شما ثبت شد'); await load(); }) }, 'ثبت نظر'),
            my ? h('button', { class: 'btn ghost sm', type: 'button', onclick: guard(async () => { if (await confirmBox('حذف نظر', 'نظر شما حذف شود؟', 'حذف')) { await api('DELETE', `${API}/products/${p.id}/reviews/mine`); await load(); } }) }, 'حذف نظر') : null));
      } else if (d.cannot_review_reason) form = h('p', { class: 'mut' }, d.cannot_review_reason);
      const sortSel = sel([['new', 'جدیدترین'], ['high', 'بیشترین امتیاز'], ['low', 'کمترین امتیاز']], sort); sortSel.addEventListener('change', () => { sort = sortSel.value; load().catch(e => toast(e.message, true)); });
      box.replaceChildren(h('h3', {}, 'نظرات و امتیاز'), head, form, d.items.length ? row(sortSel) : null, ...d.items.map(r => reviewCard(r)));
    };
    await load(); return box;
  }
  function productGrid(list) {
    if (!list.length) return empty('box', 'محصولی پیدا نشد', 'بعداً دوباره جست‌وجو کنید.');
    return h('div', { class: 'mp-grid' }, list.map(p => card('', h('button', { class: 'mp-imgbtn', type: 'button', onclick: guard(() => productModal(p.id)) }, h('div', { class: 'mp-product-image' }, p.image ? img(p.image, p.name) : '🛍️')),
      h('h3', {}, p.name), h('p', { class: 'mut' }, p.store_name + (p.short_description ? ' · ' + p.short_description : '')), stars(p.rating_avg, p.rating_count), priceBlock(p),
      p.available ? h('button', { class: 'btn sm', type: 'button', onclick: guard(() => addCart(p.id, 1)) }, 'افزودن به سبد') : badge('ناموجود', 'err'))));
  }
  async function viewProducts() {
    const sortSel = sel([['new', 'جدیدترین'], ['discount', 'بیشترین تخفیف'], ['rating', 'بیشترین امتیاز'], ['price_asc', 'ارزان‌ترین'], ['price_desc', 'گران‌ترین']], psort), saleChk = check(onlySale);
    sortSel.addEventListener('change', () => { psort = sortSel.value; reload(); }); saleChk.addEventListener('change', () => { onlySale = saleChk.checked; reload(); });
    const qs = `q=${encodeURIComponent(q)}&sort=${psort}` + (onlySale ? '&on_sale=true' : '');
    return h('div', { class: 'stack' }, row(h('label', {}, 'مرتب‌سازی: ', sortSel), h('label', {}, saleChk, ' فقط تخفیف‌دار')), productGrid(await api('GET', API + '/products?' + qs)));
  }
  async function viewStores() {
    const list = await api('GET', API + '/stores?q=' + encodeURIComponent(q));
    if (!list.length) return empty('box', 'فروشگاهی پیدا نشد');
    return h('div', { class: 'mp-grid' }, list.map(s => card(s.name, s.logo ? h('div', { class: 'mp-product-image' }, img(s.logo, s.name)) : null, h('p', { class: 'mut' }, s.short_description), h('p', {}, [s.city, s.country].filter(Boolean).join('، ')),
      s.verification_status === 'verified' ? badge('تأییدشده', 'ok') : null,
      h('button', { class: 'btn sec sm', type: 'button', onclick: guard(async () => { const d = await api('GET', API + '/stores/' + encodeURIComponent(s.slug)); content.replaceChildren(h('button', { class: 'btn ghost sm', type: 'button', onclick: () => go('stores') }, '← بازگشت'), h('h3', {}, d.name), d.description ? h('p', {}, d.description) : null, productGrid(d.products)); }) }, 'مشاهده فروشگاه'))));
  }
  async function viewCart() {
    const cart = await api('GET', API + '/cart');
    if (!cart.items.length) return empty('box', 'سبد خرید خالی است', 'محصولی از بازار انتخاب کنید.');
    const needShip = cart.items.some(i => i.product.product_type === 'physical');
    const ship = [['full_name', 'نام و نام خانوادگی گیرنده'], ['phone', 'شماره تماس'], ['province', 'استان'], ['city', 'شهر'], ['postal_code', 'کد پستی'], ['address', 'نشانی کامل']], f = {};
    const note = h('textarea', { rows: 2, placeholder: 'توضیح برای فروشنده (اختیاری)', maxlength: 500 });
    const shipBox = needShip ? h('div', { class: 'card stack' }, h('h3', {}, 'نشانی ارسال'), ...ship.map(([k, l]) => { f[k] = k === 'address' ? h('textarea', { rows: 2 }) : h('input', { dir: ['phone', 'postal_code'].includes(k) ? 'ltr' : null }); return field(l, f[k]); })) : null;
    const pay = status?.checkout_enabled, wb = status?.wallet_balance_minor || 0;
    const method = sel([['gateway', 'پرداخت آنلاین' + (pay ? '' : ' (غیرفعال)')], ['wallet', 'کیف پول (موجودی: ' + money(wb) + ')']], pay ? 'gateway' : 'wallet');
    return h('div', { class: 'stack' }, ...cart.items.map(i => { const qn = h('input', { type: 'number', min: '1', max: '1000', value: String(i.quantity), class: 'mp-qty', 'aria-label': 'تعداد' });
      return h('div', { class: 'card mp-cart-row' }, img(i.product.image, i.product.name, 'mp-thumb'), h('div', { class: 'grow' }, h('b', {}, i.product.name), h('p', { class: 'mut' }, i.product.store_name + ' · ' + money(i.product.final_price_minor, i.product.currency)), i.product.on_sale && i.product.sale_ends_at ? h('p', { class: 'mp-sale' }, '🔥 تخفیف ویژه · ', countdown(i.product.sale_ends_at)) : null),
        qn, h('b', {}, money(i.line_total_minor, i.product.currency)), h('button', { class: 'btn sec sm', type: 'button', onclick: guard(async () => { await api('PATCH', API + '/cart/items/' + i.id, { quantity: Math.max(1, Number(qn.value) || 1) }); reload(); }) }, 'به‌روزرسانی'),
        h('button', { class: 'btn ghost sm', type: 'button', onclick: guard(async () => { await api('DELETE', API + '/cart/items/' + i.id); reload(); }) }, 'حذف')); }),
      shipBox, h('div', { class: 'card stack' }, field('توضیحات سفارش', note), h('div', { class: 'row' }, h('b', {}, 'جمع قابل پرداخت'), h('span', { class: 'grow' }), h('strong', {}, money(cart.subtotal_minor, cart.currency))),
        field('روش پرداخت', method), pay ? null : h('p', { class: 'mut' }, 'پرداخت آنلاین فعلاً فعال نیست: ' + (status?.checkout_reason || '')),
        h('button', { class: 'btn', type: 'button', onclick: guard(async () => {
          const shipping = {}; for (const [k] of ship) shipping[k] = f[k] ? f[k].value : '';
          if (method.value === 'gateway' && !pay) throw new Error('پرداخت آنلاین فعال نیست؛ از کیف پول استفاده کنید');
          const r = await api('POST', API + '/checkout', { shipping: needShip ? shipping : null, note: note.value, method: method.value });
          if (r.paid) { toast('پرداخت از کیف پول انجام شد'); go('orders'); } else location.href = r.redirect_url; }) }, 'پرداخت و ثبت سفارش')));
  }
  const addrText = a => [a.full_name, a.phone, [a.province, a.city].filter(Boolean).join('، '), a.address, a.postal_code ? 'کدپستی ' + a.postal_code : ''].filter(Boolean).join(' — ');
  const itemsList = (d, withDelivery, reviewable) => h('div', { class: 'stack' }, d.items.map(i => h('div', { class: 'mp-line' }, h('b', {}, i.name), h('span', { class: 'mut' }, ` × ${fa(i.quantity)} · ${money(i.final_unit_price_minor, d.currency)}` + (i.discount_minor ? ` (تخفیف ${money(i.discount_minor, d.currency)} برای هر عدد)` : '')), h('b', {}, money(i.line_total_minor, d.currency)),
    withDelivery && i.delivery_info ? h('div', { class: 'mp-delivery' }, h('b', {}, 'اطلاعات تحویل: '), h('span', { dir: 'auto' }, i.delivery_info)) : null,
    reviewable ? h('button', { class: 'btn ghost sm', type: 'button', onclick: guard(() => productModal(i.product_id)) }, 'نظر و امتیاز') : null)));
  async function orderModal(id) {
    const d = await api('GET', API + '/orders/' + id); const reason = h('textarea', { rows: 2, placeholder: 'دلیل درخواست بازپرداخت' });
    const mine = d.status !== 'pending_payment' && ['paid', 'processing', 'shipped', 'delivered', 'completed', 'partially_refunded'].includes(d.status);
    openModal('سفارش ' + d.order_number, row(st(d.status), h('span', { class: 'mut' }, fmt(d.created_at))), itemsList(d, true, mine), h('p', {}, h('b', {}, 'جمع: '), money(d.total_minor, d.currency)),
      d.shipping_address && d.shipping_address.address ? h('p', {}, h('b', {}, 'نشانی: '), addrText(d.shipping_address)) : null,
      d.shipping ? h('p', {}, h('b', {}, 'ارسال: '), [d.shipping.carrier, d.shipping.tracking_code && 'کد رهگیری ' + d.shipping.tracking_code].filter(Boolean).join(' · ')) : null,
      mine ? h('div', { class: 'stack' }, field('درخواست بازپرداخت', reason), h('button', { class: 'btn sec sm', type: 'button', onclick: guard(async () => { await api('POST', API + '/orders/' + id + '/refunds', { reason: reason.value }); toast('درخواست بازپرداخت ثبت شد'); }) }, 'ثبت درخواست بازپرداخت')) : null);
  }
  async function viewOrders() {
    const list = await api('GET', API + '/orders/mine');
    if (!list.length) return empty('box', 'هنوز سفارشی ندارید');
    return h('div', { class: 'mp-grid' }, list.map(o => card(o.order_number, row(st(o.status), h('span', { class: 'mut' }, fmt(o.created_at))), h('p', { class: 'mut' }, o.items_preview.join('، ')), h('strong', {}, money(o.total_minor, o.currency)),
      row(h('button', { class: 'btn sec sm', type: 'button', onclick: guard(() => orderModal(o.id)) }, 'جزئیات'),
        o.status === 'pending_payment' && o.checkout_id ? h('button', { class: 'btn sm', type: 'button', onclick: guard(async () => { await api('POST', API + '/checkout/' + o.checkout_id + '/verify'); toast('پرداخت تأیید شد'); reload(); }) }, 'بررسی پرداخت') : null,
        o.status === 'pending_payment' && o.checkout_id ? h('button', { class: 'btn ghost sm', type: 'button', onclick: guard(async () => { await api('POST', API + '/checkout/' + o.checkout_id + '/cancel'); reload(); }) }, 'لغو') : null))));
  }

  async function viewWallet() {
    const w = await api('GET', API + '/wallet'); const out = h('div', { class: 'stack' });
    out.append(card('موجودی کیف پول', h('div', { class: 'mp-stats' }, stat('موجودی', money(w.balance_minor)))));
    if (w.card) {
      const amount = h('input', { inputmode: 'numeric', placeholder: 'مبلغ واریزی (ریال)' }), ref = h('input', { dir: 'ltr', placeholder: 'شماره پیگیری / مرجع تراکنش' }), last4 = h('input', { dir: 'ltr', maxlength: 4, inputmode: 'numeric' }), when = h('input', { placeholder: 'مثلاً ۱۴۰۵/۰۹/۱۶ ساعت ۱۴:۳۰' }), note = h('textarea', { rows: 2 });
      out.append(card('شارژ کیف پول (کارت‌به‌کارت)', h('p', {}, 'مبلغ را به کارت زیر واریز کنید، سپس اطلاعات واریز را ثبت کنید. بعد از تأیید مدیر، همان مبلغ به کیف پول شما اضافه می‌شود.'),
        h('div', { class: 'mp-cardbox' }, h('b', { dir: 'ltr' }, w.card.card_number_formatted), h('span', {}, [w.card.holder, w.card.bank].filter(Boolean).join(' · ')),
          h('button', { class: 'btn sec sm', type: 'button', onclick: guard(async () => { await navigator.clipboard.writeText(w.card.card_number); toast('شماره کارت کپی شد'); }) }, 'کپی شماره کارت')),
        w.card.note ? h('p', { class: 'mut' }, w.card.note) : null, h('p', { class: 'mut' }, `حداقل ${money(w.card.min_minor)} · حداکثر ${money(w.card.max_minor)}`),
        h('form', { class: 'stack', onsubmit: guard(async e => { e.preventDefault(); await api('POST', API + '/wallet/topups', { amount_minor: num(amount), tracking_ref: ref.value, payer_last4: toEn(last4.value), paid_at_text: when.value, note: note.value }); toast('درخواست ثبت شد؛ پس از تأیید مدیر شارژ می‌شود'); reload(); }) },
          field('مبلغ (ریال)', amount), field('شماره پیگیری', ref), field('۴ رقم آخر کارت پرداخت‌کننده (اختیاری)', last4), field('زمان واریز (اختیاری)', when), field('توضیح (اختیاری)', note),
          h('p', { class: 'mut' }, 'هرگز شماره کامل کارت، رمز یا CVV2 وارد نکنید.'), h('button', { class: 'btn', type: 'submit' }, 'ثبت واریز'))));
    } else out.append(card('شارژ کیف پول', h('p', { class: 'mut' }, 'شارژ کیف پول فعلاً فعال نیست.')));
    out.append(card('درخواست‌های شارژ', w.topups.length ? w.topups.map(t => h('div', { class: 'mp-line' }, h('b', {}, money(t.amount_minor)), st(t.status), h('span', { class: 'mut' }, 'پیگیری ' + t.tracking_ref + ' · ' + fmt(t.created_at)), t.reason ? h('small', { class: 'mut' }, t.reason) : null,
      t.status === 'requested' ? h('button', { class: 'btn ghost sm', type: 'button', onclick: guard(async () => { await api('POST', API + '/wallet/topups/' + t.id + '/cancel'); reload(); }) }, 'لغو') : null)) : h('p', { class: 'mut' }, 'درخواستی ندارید')));
    out.append(card('تراکنش‌های کیف پول', w.entries.length ? w.entries.map(e => h('div', { class: 'mp-line' }, h('b', {}, (e.amount_minor > 0 ? '+' : '') + money(e.amount_minor)), h('span', { class: 'mut' }, e.description + ' · ' + fmt(e.created_at)))) : h('p', { class: 'mut' }, 'تراکنشی نیست')));
    return out;
  }

  // ───────────── فروشنده ─────────────
  async function viewVendor() {
    const v = await api('GET', API + '/vendor/me'); const box = h('div', { class: 'stack' });
    if (v.status !== 'active') {
      box.append(card('وضعیت فروشندگی', h('p', {}, v.status === 'applied' ? 'درخواست شما در انتظار بررسی مدیر است.' : v.status === 'suspended' ? 'دسترسی فروشندگی شما موقتاً تعلیق شده است.' : 'برای فروش محصول باید مدیر به شما مجوز فروشگاه بدهد.')));
      if (['not_applied', 'revoked'].includes(v.status)) { const n = h('textarea', { rows: 3, placeholder: 'چه محصولاتی می‌خواهید بفروشید؟' }); box.append(h('div', { class: 'card stack' }, field('توضیح درخواست', n), h('button', { class: 'btn', type: 'button', onclick: guard(async () => { await api('POST', API + '/vendor/apply', { note: n.value }); toast('درخواست ثبت شد'); reload(); }) }, 'درخواست مجوز فروشندگی'))); }
      return box;
    }
    const perms = v.permissions; let sub = window.__mpVSub || 'overview';
    const subs = [['overview', 'آمار فروش']]; if (perms.can_publish_products) { subs.push(['products', 'محصولات']); subs.push(['reviews', 'نظرات']); } if (perms.can_manage_orders) subs.push(['orders', 'سفارش‌ها']); subs.push(['stores', 'فروشگاه‌ها']); if (perms.can_view_finances || perms.can_request_payout) subs.push(['finance', 'مالی و تسویه']);
    if (!subs.some(x => x[0] === sub)) sub = 'overview';
    const body = h('div', { class: 'stack' }), snav = h('div', { class: 'mp-tabs sub' });
    const stores = await api('GET', API + '/stores/mine'); const live = stores.filter(s => s.status === 'approved');
    const cats = await api('GET', API + '/categories').catch(() => []), scats = await api('GET', API + '/store-categories').catch(() => []);
    const rerender = () => show(sub);
    const views = {
      overview: async () => { let days = 30, storeId = ''; const out = h('div', { class: 'stack' }); const sSel = sel([['', 'همهٔ فروشگاه‌ها'], ...stores.map(s => [s.id, s.name])]);
        const d2 = async () => { const qs = `days=${days}${storeId ? '&store_id=' + storeId : ''}`; const [x, pr] = await Promise.all([api('GET', API + '/vendor/stats?' + qs), api('GET', API + '/vendor/stats/products?' + qs)]);
          out.replaceChildren(statCards(x, x.currency), card('فروش روزانه (ریال)', bars(x.series)), card('آمار هر محصول', h('a', { class: 'btn sec sm', href: API + '/vendor/stats/products.csv?' + qs, download: '' }, 'دریافت CSV'), productStatsTable(pr, x.currency))); };
        const fire = () => d2().catch(e => toast(e.message, true)); sSel.addEventListener('change', () => { storeId = sSel.value; fire(); }); await d2();
        return [row(daysSelect(d => { days = d; fire(); }), sSel), out]; },
      products: async () => {
        if (!live.length) return empty('box', 'فروشگاه تأییدشده‌ای ندارید', 'ابتدا فروشگاه بسازید و منتظر تأیید مدیر بمانید.');
        const out = [];
        for (const s of live) {
          const [list, pst] = await Promise.all([api('GET', API + '/stores/' + s.id + '/products/mine'), api('GET', API + `/vendor/stats/products?days=365&store_id=${s.id}`)]); const by = Object.fromEntries(pst.map(x => [x.product_id, x]));
          out.push(card(s.name, h('div', {}, h('button', { class: 'btn sm', type: 'button', onclick: () => productForm(s, null, cats, rerender) }, '+ محصول جدید')),
            list.length ? h('div', { class: 'scroll' }, h('table', { class: 'mp-table' }, h('thead', {}, h('tr', {}, ['محصول', 'وضعیت', 'قیمت', 'موجودی', 'فروش (۱ سال)', 'درآمد', ''].map(t => h('th', {}, t)))),
              h('tbody', {}, list.map(p => { const a = by[p.id] || { units: 0, gross_minor: 0 };
                return h('tr', {}, h('td', {}, img(p.main_image_key, p.name, 'mp-thumb'), ' ', p.name), h('td', {}, st(p.status)),
                  h('td', {}, p.discount_minor > 0 ? h('span', {}, h('s', { class: 'mut' }, money(p.price_minor)), ' ', money(p.final_price_minor)) : money(p.price_minor), p.on_sale ? [' ', badge('فروش ویژه', 'warn')] : p.sale_state === 'scheduled' ? [' ', badge('تخفیف زمان‌بندی‌شده', '')] : null, p.rating_count ? [' ', stars(p.rating_avg, p.rating_count)] : null), h('td', {}, p.product_type === 'physical' ? fa(p.stock_qty) : '—'), h('td', {}, fa(a.units)), h('td', {}, money(a.gross_minor)),
                  h('td', {}, row(h('button', { class: 'btn sec sm', type: 'button', onclick: guard(async () => productForm(s, await api('GET', API + '/products/' + p.id + '/mine'), cats, rerender)) }, 'ویرایش'),
                    h('button', { class: 'btn ghost sm', type: 'button', onclick: guard(async () => { const d = await api('GET', API + '/vendor/stats/products/' + p.id + '?days=30'); openModal('آمار ۳۰ روز اخیر: ' + p.name, statCards(d), bars(d.series)); }) }, 'آمار'),
                    p.status === 'archived' ? h('button', { class: 'btn ghost sm', type: 'button', onclick: guard(async () => { await api('POST', API + '/products/' + p.id + '/unarchive'); rerender(); }) }, 'بازگردانی')
                      : h('button', { class: 'btn ghost sm', type: 'button', onclick: guard(async () => { if (await confirmBox('بایگانی محصول', 'محصول از فروشگاه پنهان می‌شود.', 'بایگانی')) { await api('POST', API + '/products/' + p.id + '/archive'); rerender(); } }) }, 'بایگانی')))); })))) : empty('box', 'هنوز محصولی ثبت نکرده‌اید')));
        }
        return out; },
      orders: async () => {
        const list = await api('GET', API + '/vendor/orders'); if (!list.length) return empty('box', 'سفارشی وجود ندارد');
        const setSt = (o, s) => guard(async () => { await api('PATCH', API + '/vendor/orders/' + o.id + '/status?status=' + s); rerender(); });
        return list.map(o => { const phys = o.items.some(i => i.product_type === 'physical');
          return card(o.order_number, row(st(o.status), h('span', { class: 'mut' }, fmt(o.created_at)), h('b', {}, money(o.total_minor, o.currency))), h('p', {}, (o.customer_name ? o.customer_name + ' — ' : '') + o.items.map(i => `${i.name}×${fa(i.quantity)}`).join('، ')),
            row(h('button', { class: 'btn ghost sm', type: 'button', onclick: guard(async () => { const d = await api('GET', API + '/vendor/orders/' + o.id); openModal('سفارش ' + d.order_number, itemsList(d, false), d.shipping_address && d.shipping_address.address ? h('p', {}, h('b', {}, 'نشانی: '), addrText(d.shipping_address)) : h('p', { class: 'mut' }, 'سفارش بدون نیاز به ارسال فیزیکی'), d.note ? h('p', {}, h('b', {}, 'توضیح خریدار: '), d.note) : null); }) }, 'جزئیات'),
              o.status === 'paid' && phys ? h('button', { class: 'btn sec sm', type: 'button', onclick: setSt(o, 'processing') }, 'شروع آماده‌سازی') : null,
              ['paid', 'processing'].includes(o.status) && phys ? h('button', { class: 'btn sm', type: 'button', onclick: () => { const c = h('input', { placeholder: 'شرکت حمل (پست، تیپاکس…)' }), t = h('input', { placeholder: 'کد رهگیری', dir: 'ltr' }); const m = openModal('ثبت ارسال', field('حمل‌کننده', c), field('کد رهگیری', t), h('button', { class: 'btn', type: 'button', onclick: guard(async () => { await api('PATCH', API + '/vendor/orders/' + o.id + '/shipping', { carrier: c.value, tracking_code: t.value, status: 'shipped' }); m.close(); rerender(); }) }, 'ثبت ارسال')); } }, 'ثبت ارسال') : null,
              o.status === 'paid' && !phys ? h('button', { class: 'btn sm', type: 'button', onclick: setSt(o, 'delivered') }, 'تحویل شد') : null,
              o.status === 'shipped' ? h('button', { class: 'btn sm', type: 'button', onclick: setSt(o, 'delivered') }, 'تحویل شد') : null,
              o.status === 'delivered' ? h('button', { class: 'btn sec sm', type: 'button', onclick: setSt(o, 'completed') }, 'تکمیل سفارش') : null)); }); },
      stores: async () => { const out = [];
        const n = h('input', { placeholder: 'نام فروشگاه' }), d = h('textarea', { rows: 3, placeholder: 'توضیحات' }), phone = h('input', { dir: 'ltr', placeholder: 'تلفن' }), city = h('input', { placeholder: 'شهر' }), cat = sel([['', 'بدون دسته'], ...scats.map(c => [c.id, c.name])]);
        if (perms.can_create_store) out.push(h('form', { class: 'card stack', onsubmit: guard(async e => { e.preventDefault(); await api('POST', API + '/stores', { name: n.value, short_description: d.value.slice(0, 200), description: d.value, contact_phone: phone.value, city: city.value, category_id: cat.value ? Number(cat.value) : null }); toast('فروشگاه برای بررسی مدیر ارسال شد'); rerender(); }) }, h('h3', {}, 'ایجاد فروشگاه'), field('نام فروشگاه', n), field('توضیحات', d), field('تلفن', phone), field('شهر', city), field('دسته', cat), h('button', { class: 'btn', type: 'submit' }, 'ثبت فروشگاه')));
        for (const s of stores) out.push(card(s.name, row(st(s.status), h('span', { class: 'mut' }, s.slug)), s.rejection_reason ? h('p', { class: 'mut' }, 'دلیل رد: ' + s.rejection_reason) : null, img(s.logo, s.name, 'mp-thumb'),
          s.status === 'approved' && perms.can_create_store ? h('button', { class: 'btn sec sm', type: 'button', onclick: () => storeForm(s, scats, rerender) }, 'ویرایش و لوگو') : null,
          ['rejected', 'draft'].includes(s.status) && perms.can_create_store ? h('button', { class: 'btn sm', type: 'button', onclick: guard(async () => { await api('POST', API + '/stores/' + s.id + '/submit'); rerender(); }) }, 'ارسال برای بررسی') : null));
        return out; },
      reviews: async () => {
        let only = false; const out = h('div', { class: 'stack' }), chk = check(false);
        const redraw = async () => { const list = await api('GET', API + '/vendor/reviews' + (only ? '?unanswered=true' : ''));
          out.replaceChildren(list.length ? h('div', { class: 'stack' }, list.map(r => { const t = h('textarea', { rows: 2, maxlength: 1000, placeholder: 'پاسخ شما (برای همه نمایش داده می‌شود)' }); t.value = r.vendor_reply || '';
            return reviewCard(r, h('div', { class: 'stack' }, t, row(h('button', { class: 'btn sm', type: 'button', onclick: guard(async () => { await api('POST', API + '/reviews/' + r.id + '/reply', { text: t.value }); toast('پاسخ ثبت شد'); redraw(); }) }, r.vendor_reply ? 'ویرایش پاسخ' : 'ثبت پاسخ'),
              r.vendor_reply ? h('button', { class: 'btn ghost sm', type: 'button', onclick: guard(async () => { await api('DELETE', API + '/reviews/' + r.id + '/reply'); redraw(); }) }, 'حذف پاسخ') : null))); })) : empty('box', 'نظری برای محصولات شما ثبت نشده است')); };
        chk.addEventListener('change', () => { only = chk.checked; redraw().catch(e => toast(e.message, true)); }); await redraw();
        return [row(h('label', {}, chk, ' فقط بدون پاسخ')), out]; },
      finance: async () => { const out = [];
        if (perms.can_view_finances) { const fin = await api('GET', API + '/vendor/finance'); for (const [c, x] of Object.entries(fin.summary)) out.push(card('خلاصه مالی ' + c, h('div', { class: 'mp-stats' }, stat('فروش', money(x.sales_minor, c)), stat('درآمد فروشنده', money(x.vendor_earnings_minor, c)), stat('بازپرداخت‌ها', money(x.refund_adjustments_minor, c)), stat('رزرو تسویه', money(x.reserved_minor, c)), stat('تسویه‌شده', money(x.paid_minor, c)), stat('قابل برداشت', money(x.available_minor, c)))));
          out.push(card('آخرین تراکنش‌های دفترکل', fin.entries.length ? h('div', { class: 'scroll' }, h('table', { class: 'mp-table' }, h('tbody', {}, fin.entries.slice(0, 30).map(e => h('tr', {}, h('td', {}, fmt(e.created_at)), h('td', {}, e.type), h('td', {}, money(e.amount_minor, e.currency))))))) : h('p', { class: 'mut' }, 'تراکنشی نیست'))); }
        if (perms.can_request_payout) { const pp = await api('GET', API + '/vendor/payout-profile'), holder = h('input'), bank = h('input'), acc = h('input', { dir: 'ltr' }), amount = h('input', { inputmode: 'numeric' });
          out.push(h('form', { class: 'card stack', onsubmit: guard(async e => { e.preventDefault(); await api('PUT', API + '/vendor/payout-profile', { holder_name: holder.value, bank_name: bank.value, account_details: acc.value, payout_method: 'bank_transfer' }); toast('اطلاعات رمزنگاری و برای تأیید مدیر ارسال شد'); rerender(); }) }, h('h3', {}, 'حساب تسویه'), pp.exists ? h('p', { class: 'mut' }, `ثبت‌شده: ${pp.bank_name} · ${pp.masked_details} · ${pp.verification_status === 'verified' ? 'تأییدشده' : 'در انتظار تأیید'}`) : null, field('صاحب حساب', holder), field('بانک', bank), field('شماره حساب/شبا', acc), h('button', { class: 'btn sec', type: 'submit' }, 'ذخیرهٔ امن')));
          out.push(h('form', { class: 'card stack', onsubmit: guard(async e => { e.preventDefault(); await api('POST', API + '/vendor/payouts', { amount_minor: num(amount), currency: 'IRR' }); toast('درخواست تسویه ثبت شد'); rerender(); }) }, h('h3', {}, 'درخواست تسویه'), field('مبلغ (ریال)', amount), h('button', { class: 'btn', type: 'submit' }, 'ثبت درخواست')));
          const pays = await api('GET', API + '/vendor/payouts'); if (pays.length) out.push(card('درخواست‌های تسویه', pays.map(p => h('p', {}, `#${fa(p.id)} · ${money(p.amount_minor, p.currency)} · `, st(p.status))))); }
        return out; },
    };
    async function show(s) { sub = s; window.__mpVSub = s; snav.replaceChildren(...subs.map(([k, l]) => h('button', { class: 'mp-tab' + (sub === k ? ' active' : ''), type: 'button', onclick: () => show(k) }, l))); body.replaceChildren(h('div', { class: 'sk line' })); try { body.replaceChildren(...[].concat(await views[s]())); } catch (e) { body.replaceChildren(h('div', { class: 'card' }, e.message)); } }
    box.append(snav, body); await show(sub); return box;
  }

  function productForm(store, p, cats, done) {
    const f = { name: h('input', { value: p?.name || '' }), sd: h('input', { value: p?.short_description || '', maxlength: 500 }), desc: h('textarea', { rows: 4 }), price: h('input', { inputmode: 'numeric', value: p ? String(p.price_minor) : '' }),
      dtype: sel([['none', 'بدون تخفیف'], ['amount', 'تخفیف مبلغی (ریال)'], ['percent', 'تخفیف درصدی']], p && p.discount_minor > 0 ? 'amount' : 'none'), dval: h('input', { inputmode: 'numeric', value: p && p.discount_minor > 0 ? String(p.discount_minor) : '' }),
      stock: h('input', { inputmode: 'numeric', value: p ? String(p.stock_qty) : '0' }), sku: h('input', { value: p?.sku || '', dir: 'ltr' }), type: sel([['physical', 'کالای فیزیکی'], ['digital', 'کالای دیجیتال'], ['service', 'خدمت']], p?.product_type || 'physical'),
      cat: sel([['', 'بدون دسته'], ...cats.map(c => [c.id, c.name])], p?.category_id ?? ''), delivery: h('textarea', { rows: 3, placeholder: 'لینک دانلود، کد لایسنس یا توضیح تحویل (فقط بعد از پرداخت به خریدار نشان داده می‌شود)' }) };
    f.desc.value = p?.description || ''; f.delivery.value = p?.delivery_info || '';
    const keepSale = p && ['active', 'scheduled'].includes(p.sale_state); // فروش ویژهٔ منقضی‌شده خالی نمایش داده می‌شود و با ذخیره پاک می‌شود
    Object.assign(f, { stype: sel([['none', 'بدون تخفیف زمان‌دار'], ['amount', 'مبلغی (ریال)'], ['percent', 'درصدی']], keepSale ? 'amount' : 'none'), sval: h('input', { inputmode: 'numeric', value: keepSale ? String(p.sale_discount_minor) : '' }),
      sstart: h('input', { type: 'datetime-local', value: keepSale ? toLocalInput(p.sale_starts_at) : '' }), send: h('input', { type: 'datetime-local', value: keepSale ? toLocalInput(p.sale_ends_at) : '' }) });
    const images = p ? [p.main_image_key, ...(p.image_keys || [])].filter(Boolean) : []; const imgBox = h('div', { class: 'row mp-imgs' }), file = h('input', { type: 'file', accept: 'image/jpeg,image/png,image/webp', multiple: true });
    const drawImgs = () => imgBox.replaceChildren(...images.map((k, i) => h('div', { class: 'mp-imgitem' }, img(k, '', 'mp-thumb big'), i === 0 ? badge('تصویر اصلی', 'ok') : null, h('button', { class: 'btn ghost sm', type: 'button', onclick: () => { images.splice(i, 1); drawImgs(); } }, 'حذف')))); drawImgs();
    const calc = price => f.dtype.value === 'amount' ? num(f.dval) : f.dtype.value === 'percent' ? Math.round(price * Math.min(100, num(f.dval)) / 100) : 0;
    const scalc = price => f.stype.value === 'amount' ? num(f.sval) : f.stype.value === 'percent' ? Math.round(price * Math.min(100, num(f.sval)) / 100) : 0;
    const preview = h('p', { class: 'mut' }); const upd = () => { const pr = num(f.price), d = calc(pr), sd = scalc(pr); preview.textContent = pr ? `قیمت نهایی: ${money(Math.max(0, pr - d))}${d ? ' (تخفیف ' + money(d) + ')' : ''}` + (sd > 0 ? ` — در بازهٔ فروش ویژه: ${money(Math.max(0, pr - Math.max(d, sd)))}` : '') : ''; };
    [f.price, f.dtype, f.dval, f.stype, f.sval].forEach(e => e.addEventListener('input', upd)); upd();
    const dwrap = field('اطلاعات تحویل (خصوصی)', f.delivery), toggle = () => { dwrap.hidden = f.type.value === 'physical'; }; f.type.addEventListener('change', toggle); toggle();
    const m = wide(openModal(p ? 'ویرایش محصول' : 'محصول جدید', h('form', { class: 'stack', onsubmit: guard(async e => { e.preventDefault();
      for (const fl of Array.from(file.files)) { if (images.length >= 7) break; const fd = new FormData(); fd.append('file', fl); const up = await api('POST', API + '/stores/' + store.id + '/images', fd, true); images.push(up.file_key); }
      const price = num(f.price), discount = calc(price); if (discount > price) throw new Error('تخفیف نمی‌تواند از قیمت بیشتر باشد');
      const sale = scalc(price); if (sale > price) throw new Error('تخفیف زمان‌دار نمی‌تواند از قیمت بیشتر باشد');
      if (sale > 0 && !f.send.value) throw new Error('برای تخفیف زمان‌دار، زمان پایان را مشخص کنید');
      if (sale > 0 && f.sstart.value && f.send.value <= f.sstart.value) throw new Error('زمان پایان باید بعد از زمان شروع باشد');
      const phys = f.type.value === 'physical';
      const body = { name: f.name.value, short_description: f.sd.value, description: f.desc.value, category_id: f.cat.value ? Number(f.cat.value) : null, price_minor: price, discount_minor: discount, sale_discount_minor: sale, sale_starts_at: sale > 0 ? fromLocalInput(f.sstart.value) : null, sale_ends_at: sale > 0 ? fromLocalInput(f.send.value) : null, currency: 'IRR', stock_qty: phys ? num(f.stock) : 0, sku: f.sku.value, product_type: f.type.value, main_image_key: images[0] || '', image_keys: images.slice(1), delivery_info: phys ? '' : f.delivery.value };
      const r = p ? await api('PATCH', API + '/products/' + p.id, body) : await api('POST', API + '/stores/' + store.id + '/products', body);
      toast(r.status === 'published' ? 'محصول ذخیره و منتشر شد' : 'محصول برای بررسی مدیر ارسال شد'); m.close(); done(); }) },
      field('نام محصول', f.name), field('توضیح کوتاه', f.sd), field('توضیحات کامل', f.desc), row(field('قیمت (ریال)', f.price), field('نوع تخفیف', f.dtype), field('مقدار تخفیف', f.dval)), preview,
      h('fieldset', { class: 'mp-salebox' }, h('legend', {}, '🔥 تخفیف زمان‌دار (فروش ویژه)'), row(field('نوع', f.stype), field('مقدار', f.sval)), row(field('شروع (اختیاری)', f.sstart), field('پایان', f.send)),
        h('p', { class: 'mut' }, 'در بازهٔ انتخابی، بزرگ‌ترین تخفیف بین تخفیف عادی و زمان‌دار اعمال می‌شود (جمع نمی‌شوند). پس از پایان، قیمت خودکار به حالت عادی برمی‌گردد.')),
      row(field('نوع محصول', f.type), field('موجودی', f.stock), field('کد کالا (SKU)', f.sku)), field('دسته‌بندی', f.cat), dwrap,
      h('div', { class: 'field' }, h('label', {}, 'تصاویر (حداکثر ۷؛ اولی تصویر اصلی)'), imgBox, file), h('button', { class: 'btn', type: 'submit' }, p ? 'ذخیره تغییرات' : 'ثبت محصول'))));
  }
  function storeForm(s, scats, done) {
    const f = { name: h('input', { value: s.name }), sd: h('input', { value: s.short_description || '' }), desc: h('textarea', { rows: 4 }), phone: h('input', { value: s.contact_phone || '', dir: 'ltr' }), city: h('input', { value: s.city || '' }), addr: h('input', { value: s.address || '' }), cat: sel([['', 'بدون دسته'], ...scats.map(c => [c.id, c.name])], s.category_id ?? '') };
    f.desc.value = s.description || ''; let logo = s.logo || '', cover = s.cover || ''; const lf = h('input', { type: 'file', accept: 'image/jpeg,image/png,image/webp' }), cf = h('input', { type: 'file', accept: 'image/jpeg,image/png,image/webp' });
    const up = async fl => { const fd = new FormData(); fd.append('file', fl); return (await api('POST', API + '/stores/' + s.id + '/images', fd, true)).file_key; };
    const m = openModal('ویرایش فروشگاه', h('form', { class: 'stack', onsubmit: guard(async e => { e.preventDefault(); if (lf.files[0]) logo = await up(lf.files[0]); if (cf.files[0]) cover = await up(cf.files[0]);
      await api('PATCH', API + '/stores/' + s.id, { name: f.name.value, short_description: f.sd.value, description: f.desc.value, category_id: f.cat.value ? Number(f.cat.value) : null, contact_phone: f.phone.value, city: f.city.value, address: f.addr.value, logo_key: logo, cover_key: cover });
      toast('ذخیره شد؛ ممکن است دوباره نیاز به تأیید مدیر داشته باشد'); m.close(); done(); }) },
      field('نام', f.name), field('توضیح کوتاه', f.sd), field('توضیحات', f.desc), field('تلفن', f.phone), field('شهر', f.city), field('نشانی', f.addr), field('دسته', f.cat), field('لوگو', lf), field('کاور', cf), h('button', { class: 'btn', type: 'submit' }, 'ذخیره')));
  }

  // ───────────── مدیر ─────────────
  function grantForm(u, cur, done) {
    const c = cur?.permissions || {}, keys = ['can_create_store', 'can_publish_products', 'can_manage_orders', 'can_view_finances', 'can_request_payout'];
    const lab = { can_create_store: 'ساخت و ویرایش فروشگاه', can_publish_products: 'ثبت و مدیریت محصول', can_manage_orders: 'مدیریت سفارش‌ها و ارسال', can_view_finances: 'دیدن آمار مالی (کمیسیون و سهم خالص)', can_request_payout: 'ثبت حساب و درخواست تسویه' };
    const cb = Object.fromEntries(keys.map(k => [k, check(cur ? c[k] : k !== 'can_request_payout')])), auto = check(cur?.auto_publish);
    const ms = h('input', { type: 'number', min: '1', max: '100', value: String(cur?.max_stores || 1) }), lim = h('input', { type: 'number', min: '0', value: String(cur?.product_publish_limit ?? 0) });
    const uid = u.user_id ?? u.id;
    const m = openModal('مجوز فروشندگی: ' + (u.name || u.email || '#' + uid), h('form', { class: 'stack', onsubmit: guard(async e => { e.preventDefault();
      await api('PUT', API + '/admin/vendors/' + uid, { ...Object.fromEntries(keys.map(k => [k, cb[k].checked])), auto_publish: auto.checked, max_stores: Number(ms.value) || 1, product_publish_limit: Number(lim.value) || 0 }); toast('مجوز ذخیره شد'); m.close(); done(); }) },
      ...keys.map(k => h('label', { class: 'row' }, cb[k], lab[k])), h('label', { class: 'row' }, auto, 'انتشار خودکار محصولات (فروشندهٔ مورد اعتماد، بدون بررسی دستی)'),
      field('حداکثر تعداد فروشگاه', ms), field('سقف تعداد محصول (۰ = نامحدود)', lim), h('button', { class: 'btn', type: 'submit' }, 'ذخیره مجوز')));
  }
  const reasonModal = (title, go) => { const r = h('textarea', { rows: 2, placeholder: 'دلیل (برای فروشنده نمایش داده می‌شود)' }); const m = openModal(title, field('دلیل', r), h('button', { class: 'btn', type: 'button', onclick: guard(async () => { await go(r.value); m.close(); }) }, 'ثبت')); };
  const refModal = (title, label, go) => { const r = h('input', { dir: 'ltr' }); const m = openModal(title, field(label, r), h('button', { class: 'btn', type: 'button', onclick: guard(async () => { if (!r.value.trim()) throw new Error(label + ' الزامی است'); await go(r.value.trim()); m.close(); }) }, 'ثبت')); };

  async function viewAdmin() {
    let sub = window.__mpASub || 'stats'; const asubs = [['stats', 'آمار فروش'], ['vendors', 'فروشندگان'], ['review', 'بررسی'], ['reviews', 'نظرات'], ['orders', 'سفارش‌ها'], ['finance', 'مالی'], ['wallet', 'شارژ کیف پول'], ['setup', 'تنظیمات']];
    const body = h('div', { class: 'stack' }), snav = h('div', { class: 'mp-tabs sub' }); const rerender = () => show(sub);
    const av = {
      stats: async () => { let days = 30, vid = '', sort = 'units'; const vendors = await api('GET', API + '/admin/vendors'); const out = h('div', { class: 'stack' });
        const vSel = sel([['', 'همهٔ فروشندگان'], ...vendors.map(v => [v.user_id, `${v.name} (#${v.user_id})`])]), sSel = sel([['units', 'بیشترین تعداد فروش'], ['revenue', 'بیشترین درآمد'], ['orders', 'بیشترین سفارش'], ['customers', 'بیشترین خریدار']]);
        const d2 = async () => { const [x, pr] = await Promise.all([api('GET', API + '/admin/stats?days=' + days), api('GET', API + `/admin/stats/products?days=${days}&sort=${sort}${vid ? '&vendor_id=' + vid : ''}`)]);
          out.replaceChildren(statCards(x, x.currency), card('فروش روزانه کل بازار (ریال)', bars(x.series)),
            card('برترین فروشندگان', x.vendors.length ? h('div', { class: 'scroll' }, h('table', { class: 'mp-table' }, h('thead', {}, h('tr', {}, ['فروشنده', 'فروشگاه', 'تعداد فروش', 'سفارش', 'فروش ناخالص', 'کمیسیون', 'سهم فروشنده'].map(t => h('th', {}, t)))), h('tbody', {}, x.vendors.map(v => h('tr', {}, h('td', {}, `${v.name} (#${v.vendor_id})`), h('td', {}, fa(v.stores)), h('td', {}, fa(v.units)), h('td', {}, fa(v.orders)), h('td', {}, money(v.gross_minor)), h('td', {}, money(v.commission_minor)), h('td', {}, money(v.net_minor))))))) : h('p', { class: 'mut' }, 'هنوز فروشی ثبت نشده است')),
            card('آمار خرید هر محصول', h('a', { class: 'btn sec sm', href: API + `/admin/stats/products.csv?days=${days}${vid ? '&vendor_id=' + vid : ''}`, download: '' }, 'دریافت CSV'), productStatsTable(pr, x.currency, true))); };
        const fire = () => d2().catch(e => toast(e.message, true)); vSel.addEventListener('change', () => { vid = vSel.value; fire(); }); sSel.addEventListener('change', () => { sort = sSel.value; fire(); }); await d2();
        return [row(daysSelect(d => { days = d; fire(); }), vSel, sSel), out]; },
      vendors: async () => { const vs = await api('GET', API + '/admin/vendors'); const out = [];
        const pend = vs.filter(v => v.status === 'applied'); if (pend.length) out.push(card('درخواست‌های فروشندگی', pend.map(v => h('div', { class: 'mp-line' }, h('b', {}, `${v.name} · ${v.email}`), h('span', { class: 'mut' }, v.application_note || ''), h('button', { class: 'btn sm', type: 'button', onclick: () => grantForm(v, null, rerender) }, 'بررسی و اعطای مجوز')))));
        const qi = h('input', { type: 'search', placeholder: 'جست‌وجوی کاربر با نام، ایمیل یا شناسه…' }), res = h('div', { class: 'stack' });
        qi.addEventListener('input', () => { clearTimeout(window.__mpUT); window.__mpUT = setTimeout(async () => { if (qi.value.trim().length < 2) { res.replaceChildren(); return; } try { const r = await api('GET', '/api/admin/users?page_size=8&q=' + encodeURIComponent(qi.value.trim())); res.replaceChildren(...r.items.map(u => h('div', { class: 'mp-line' }, h('span', {}, `${u.name} · ${u.email} (#${u.id})`), h('button', { class: 'btn sm', type: 'button', onclick: () => grantForm({ user_id: u.id, name: u.name, email: u.email }, vs.find(v => v.user_id === u.id) || null, rerender) }, 'اعطای مجوز فروشگاه')))); } catch (e) { toast(e.message, true); } }, 300); });
        out.push(card('اعطای مجوز فروشگاه به کاربر', qi, res));
        out.push(card('فروشندگان', vs.length ? vs.map(v => h('div', { class: 'mp-line' }, h('b', {}, `${v.name} · ${v.email}`), st(v.status), h('small', { class: 'mut' }, Object.entries(v.permissions).filter(([, x]) => x).map(([k]) => k.replace('can_', '')).join('، ') + (v.auto_publish ? ' · انتشار خودکار' : '')),
          row(h('button', { class: 'btn sec sm', type: 'button', onclick: () => grantForm(v, v, rerender) }, 'ویرایش مجوزها'),
            v.status === 'active' ? h('button', { class: 'btn ghost sm', type: 'button', onclick: guard(async () => { if (await confirmBox('تعلیق فروشنده', 'فروشگاه‌های او از دید عموم پنهان می‌شود.', 'تعلیق')) { await api('POST', API + '/admin/vendors/' + v.user_id + '/suspend'); rerender(); } }) }, 'تعلیق') : null,
            v.status === 'suspended' ? h('button', { class: 'btn sm', type: 'button', onclick: guard(async () => { await api('POST', API + '/admin/vendors/' + v.user_id + '/restore'); rerender(); }) }, 'بازگردانی') : null,
            v.status !== 'revoked' ? h('button', { class: 'btn ghost sm', type: 'button', onclick: guard(async () => { if (await confirmBox('لغو مجوز', 'مجوزها لغو و فروشگاه‌ها تعلیق می‌شوند.', 'لغو مجوز')) { await api('DELETE', API + '/admin/vendors/' + v.user_id); rerender(); } }) }, 'لغو مجوز') : null,
            h('button', { class: 'btn ghost sm', type: 'button', onclick: () => refModal('تأیید حساب تسویه', 'مرجع بررسی مدارک', ref => api('POST', API + '/admin/vendors/' + v.user_id + '/payout-profile/verify', { verification_reference: ref, verification_method: 'manual-review' }).then(() => toast('حساب تسویه تأیید شد'))) }, 'تأیید حساب تسویه')))) : h('p', { class: 'mut' }, 'فروشنده‌ای ثبت نشده')));
        return out; },
      review: async () => { const [stores, products] = await Promise.all([api('GET', API + '/admin/stores'), api('GET', API + '/admin/products')]); const ps = stores.filter(s => s.status === 'pending_review'), pp = products.filter(p => p.status === 'pending_review'); const out = [];
        out.push(h('h3', {}, 'فروشگاه‌های در انتظار بررسی'), ps.length ? h('div', { class: 'mp-grid' }, ps.map(s => card(s.name, h('p', { class: 'mut' }, 'فروشنده #' + s.vendor_id + ' · ' + (s.short_description || '')), row(h('button', { class: 'btn sm', type: 'button', onclick: guard(async () => { await api('POST', API + '/admin/stores/' + s.id + '/review', { approve: true, reason: '' }); rerender(); }) }, 'تأیید'), h('button', { class: 'btn sec sm', type: 'button', onclick: () => reasonModal('رد فروشگاه', async r => { await api('POST', API + '/admin/stores/' + s.id + '/review', { approve: false, reason: r }); rerender(); }) }, 'رد'))))) : empty('box', 'فروشگاه معوقی نیست'));
        out.push(h('h3', {}, 'محصولات در انتظار بررسی'), pp.length ? h('div', { class: 'mp-grid' }, pp.map(p => card(p.name, h('div', { class: 'mp-product-image' }, p.image ? img(p.image, p.name) : '🛍️'), h('p', { class: 'mut' }, p.store_name), priceBlock(p), row(h('button', { class: 'btn sm', type: 'button', onclick: guard(async () => { await api('POST', API + '/admin/products/' + p.id + '/review', { approve: true, reason: '' }); rerender(); }) }, 'انتشار'), h('button', { class: 'btn sec sm', type: 'button', onclick: () => reasonModal('رد محصول', async r => { await api('POST', API + '/admin/products/' + p.id + '/review', { approve: false, reason: r }); rerender(); }) }, 'رد'))))) : empty('box', 'محصول معوقی نیست'));
        out.push(card('همهٔ فروشگاه‌ها', stores.map(s => h('div', { class: 'mp-line' }, h('b', {}, s.name), st(s.status), s.status === 'approved' ? h('button', { class: 'btn ghost sm', type: 'button', onclick: guard(async () => { await api('POST', API + '/admin/stores/' + s.id + '/suspend'); rerender(); }) }, 'تعلیق') : null))));
        out.push(card('محصولات', products.slice(0, 100).map(p => h('div', { class: 'mp-line' }, h('b', {}, p.name), h('span', { class: 'mut' }, p.store_name), st(p.status), p.status === 'published' ? h('button', { class: 'btn ghost sm', type: 'button', onclick: guard(async () => { await api('POST', API + `/admin/products/${p.id}/feature?featured=${!p.is_featured}`); rerender(); }) }, p.is_featured ? 'حذف از ویژه' : 'ویژه‌کردن') : null))));
        return out; },
      orders: async () => { const r = await api('GET', API + '/admin/orders'); if (!r.items.length) return empty('box', 'سفارشی ثبت نشده است'); return [h('p', { class: 'mut' }, fa(r.total) + ' سفارش'), ...r.items.map(o => card(o.order_number, row(st(o.status), h('span', { class: 'mut' }, fmt(o.created_at)), h('b', {}, money(o.total_minor, o.currency))), h('p', { class: 'mut' }, `فروشنده #${o.vendor_id} · خریدار #${o.customer_id} · ` + o.items_preview.join('، '))))]; },
      finance: async () => { const [sum, payouts, refunds] = await Promise.all([api('GET', API + '/admin/reports/summary'), api('GET', API + '/admin/payouts'), api('GET', API + '/admin/refunds')]); const out = [];
        for (const [c, x] of Object.entries(sum)) out.push(card('خلاصه مالی ' + c, h('div', { class: 'mp-stats' }, stat('فروش ناخالص', money(x.gross_sales_minor, c)), stat('کمیسیون پلتفرم', money(x.platform_commission_minor, c)), stat('بازپرداخت‌ها', money(x.refunds_minor, c)), stat('رزرو تسویه', money(x.reserved_payouts_minor, c)), stat('تسویه‌شده', money(x.completed_payouts_minor, c)))));
        const labels = { approve: 'تأیید', processing: 'در حال پردازش', paid: 'پرداخت شد', failed: 'ناموفق', reject: 'رد' }; const decide = (p, a) => guard(async () => { await api('POST', API + '/admin/payouts/' + p.id + '/decision', { action: a }); rerender(); });
        out.push(card('درخواست‌های تسویه', payouts.length ? payouts.map(p => h('div', { class: 'mp-line' }, h('span', {}, `#${fa(p.id)} · فروشنده #${p.vendor_id} · ${money(p.amount_minor, p.currency)}`), st(p.status),
          ['paid', 'rejected', 'failed', 'cancelled'].includes(p.status) ? h('small', { class: 'mut' }, p.transfer_reference) : row(...Object.entries(labels).map(([a, l]) => h('button', { class: 'btn sec sm', type: 'button', onclick: a === 'paid' ? () => refModal('ثبت پرداخت دستی', 'شناسه انتقال بانکی', ref => api('POST', API + '/admin/payouts/' + p.id + '/decision', { action: 'paid', transfer_reference: ref }).then(rerender)) : decide(p, a) }, l))))) : h('p', { class: 'mut' }, 'درخواستی نیست')));
        out.push(card('درخواست‌های بازپرداخت', refunds.length ? refunds.map(r => h('div', { class: 'mp-line' }, h('span', {}, `#${fa(r.id)} · سفارش ${fa(r.order_id)} · ${money(r.amount_minor)} · ${r.reason}`), st(r.status),
          r.status === 'requested' ? row(h('button', { class: 'btn sec sm', type: 'button', onclick: guard(async () => { await api('POST', API + '/admin/refunds/' + r.id + '/decision', { action: 'reject' }); rerender(); }) }, 'رد'), h('button', { class: 'btn sm', type: 'button', onclick: () => refModal('بازپرداخت دستی', 'مرجع بازپرداخت', ref => api('POST', API + '/admin/refunds/' + r.id + '/decision', { action: 'manual_refunded', transfer_reference: ref }).then(rerender)) }, 'بازپرداخت انجام شد')) : null)) : h('p', { class: 'mut' }, 'درخواستی نیست')));
        return out; },
      wallet: async () => {
        const [cfg, list] = await Promise.all([api('GET', API + '/admin/wallet/settings'), api('GET', API + '/admin/wallet/topups')]);
        const en = check(cfg.enabled), cn = h('input', { dir: 'ltr', value: cfg.card_number, inputmode: 'numeric', maxlength: 32 }), ho = h('input', { value: cfg.holder }), bk = h('input', { value: cfg.bank }), nt = h('textarea', { rows: 2 }), mn = h('input', { inputmode: 'numeric', value: String(cfg.min_minor) }), mx = h('input', { inputmode: 'numeric', value: String(cfg.max_minor) });
        nt.value = cfg.note || '';
        const uid = h('input', { inputmode: 'numeric' }), amt = h('input', { inputmode: 'numeric', placeholder: 'مثبت = شارژ، منفی = کسر' }), why = h('input');
        const pend = list.filter(t => t.status === 'requested'), done = list.filter(t => t.status !== 'requested');
        const line = t => h('div', { class: 'mp-line' }, h('b', {}, money(t.amount_minor)), st(t.status), h('span', {}, `${t.user_name} (#${t.user_id}) · ${t.user_email}`), h('small', { class: 'mut' }, `پیگیری ${t.tracking_ref}${t.payer_last4 ? ' · کارت …' + t.payer_last4 : ''}${t.paid_at_text ? ' · ' + t.paid_at_text : ''} · ${fmt(t.created_at)}${t.note ? ' · ' + t.note : ''}`),
          t.status === 'requested' ? row(h('button', { class: 'btn sm', type: 'button', onclick: () => { const a = h('input', { inputmode: 'numeric', value: String(t.amount_minor) }); const m = openModal('تأیید و شارژ کیف پول', h('p', {}, 'پس از بررسی واریز در حساب بانکی، مبلغ تأییدشده را وارد کنید.'), field('مبلغ نهایی (ریال)', a), h('button', { class: 'btn', type: 'button', onclick: guard(async () => { await api('POST', API + '/admin/wallet/topups/' + t.id + '/decision', { action: 'approve', amount_minor: num(a) }); m.close(); toast('کیف پول شارژ شد'); rerender(); }) }, 'تأیید و شارژ')); } }, 'تأیید'),
            h('button', { class: 'btn sec sm', type: 'button', onclick: () => reasonModal('رد درخواست شارژ', async r => { await api('POST', API + '/admin/wallet/topups/' + t.id + '/decision', { action: 'reject', reason: r }); rerender(); }) }, 'رد')) : null);
        return [h('form', { class: 'card stack', onsubmit: guard(async e => { e.preventDefault(); await api('PUT', API + '/admin/wallet/settings', { enabled: en.checked, card_number: cn.value, holder: ho.value, bank: bk.value, note: nt.value, min_minor: num(mn), max_minor: num(mx) }); toast('تنظیمات کارت ذخیره شد'); rerender(); }) },
          h('h3', {}, 'کارت دریافت شارژ'), h('label', { class: 'row' }, en, 'فعال بودن شارژ کیف پول'), field('شماره کارت (۱۶ رقم)', cn), field('نام صاحب کارت', ho), field('بانک', bk), field('توضیح برای کاربران', nt), row(field('حداقل مبلغ (ریال)', mn), field('حداکثر مبلغ (ریال)', mx)), h('button', { class: 'btn', type: 'submit' }, 'ذخیره')),
          card('درخواست‌های شارژ در انتظار', pend.length ? pend.map(line) : h('p', { class: 'mut' }, 'درخواستی در انتظار نیست')),
          h('form', { class: 'card stack', onsubmit: guard(async e => { e.preventDefault(); const r = await api('POST', API + '/admin/wallet/adjust', { user_id: num(uid), amount_minor: (toEn(amt.value).trim().startsWith('-') ? -1 : 1) * num(amt), reason: why.value }); toast('موجودی جدید: ' + money(r.balance_minor)); }) }, h('h3', {}, 'تغییر دستی موجودی کاربر'), field('شناسه کاربر', uid), field('مبلغ (ریال)', amt), field('دلیل', why), h('button', { class: 'btn sec', type: 'submit' }, 'ثبت تغییر')),
          card('سابقهٔ بررسی‌شده', done.length ? done.slice(0, 40).map(line) : h('p', { class: 'mut' }, 'موردی نیست'))]; },
      reviews: async () => {
        let stt = 'published'; const out = h('div', { class: 'stack' }), sSel = sel([['published', 'منتشرشده'], ['hidden', 'مخفی‌شده']], stt);
        const redraw = async () => { const list = await api('GET', API + '/admin/reviews?status=' + stt);
          out.replaceChildren(list.length ? h('div', { class: 'stack' }, list.map(r => reviewCard(r, row(stt === 'published'
            ? h('button', { class: 'btn sec sm', type: 'button', onclick: () => reasonModal('مخفی‌کردن نظر', async why => { await api('POST', API + '/admin/reviews/' + r.id + '/moderate', { action: 'hide', reason: why }); redraw(); }) }, 'مخفی‌کردن')
            : h('button', { class: 'btn sm', type: 'button', onclick: guard(async () => { await api('POST', API + '/admin/reviews/' + r.id + '/moderate', { action: 'publish', reason: '' }); redraw(); }) }, 'انتشار دوباره'),
            r.moderation_reason ? h('span', { class: 'mut' }, 'دلیل: ' + r.moderation_reason) : null)))) : empty('box', 'نظری وجود ندارد')); };
        sSel.addEventListener('change', () => { stt = sSel.value; redraw().catch(e => toast(e.message, true)); }); await redraw();
        return [row(sSel), out]; },
      setup: async () => { const s = await api('GET', API + '/status'); const rate = h('input', { type: 'number', min: '0', max: '100', step: '0.1', value: '0' }), fixed = h('input', { type: 'number', min: '0', value: '0' }), sc = h('input', { placeholder: 'نام دسته فروشگاه' }), pc = h('input', { placeholder: 'نام دسته محصول' });
        return [card('درگاه پرداخت', h('p', {}, s.checkout_enabled ? 'فعال: ' + s.payment_label : 'غیرفعال — ' + s.checkout_reason), h('p', { class: 'mut' }, 'تنظیم از Environment: MARKETPLACE_PAYMENT_PROVIDER و ZARINPAL_MERCHANT_ID')),
          h('form', { class: 'card stack', onsubmit: guard(async e => { e.preventDefault(); await api('POST', API + '/admin/commission-rules', { scope: 'global', rate_bps: Math.round(Number(rate.value) * 100), fixed_fee_minor: Number(fixed.value) || 0, currency: 'IRR' }); toast('قانون کمیسیون سراسری ثبت شد (فقط برای سفارش‌های جدید)'); }) }, h('h3', {}, 'کمیسیون سراسری'), field('درصد کمیسیون', rate), field('کارمزد ثابت برای هر ردیف (ریال)', fixed), h('button', { class: 'btn', type: 'submit' }, 'ثبت قانون جدید')),
          h('form', { class: 'card stack', onsubmit: guard(async e => { e.preventDefault(); if (sc.value) await api('POST', API + '/admin/store-categories?name=' + encodeURIComponent(sc.value)); if (pc.value) await api('POST', API + '/admin/product-categories?name=' + encodeURIComponent(pc.value)); sc.value = pc.value = ''; toast('دسته ثبت شد'); }) }, h('h3', {}, 'دسته‌بندی‌ها'), field('دسته فروشگاه', sc), field('دسته محصول', pc), h('button', { class: 'btn sec', type: 'submit' }, 'ثبت دسته‌ها'))]; },
    };
    async function show(s) { sub = s; window.__mpASub = s; snav.replaceChildren(...asubs.map(([k, l]) => h('button', { class: 'mp-tab' + (sub === k ? ' active' : ''), type: 'button', onclick: () => show(k) }, l))); body.replaceChildren(h('div', { class: 'sk line' })); try { body.replaceChildren(...[].concat(await av[s]())); } catch (e) { body.replaceChildren(h('div', { class: 'card' }, e.message)); } }
    await show(sub); return h('div', { class: 'stack' }, snav, body);
  }

  // ───────────── مسیریابی ─────────────
  async function draw() {
    nav.replaceChildren(...tabs.map(([k, l]) => h('button', { class: 'mp-tab' + (tab === k ? ' active' : ''), type: 'button', 'aria-pressed': tab === k, onclick: () => go(k) }, l)));
    content.replaceChildren(h('div', { class: 'sk line' }));
    try {
      status = await api('GET', API + '/status');
      if (status.flash) { const r = status.flash.result; toast(r === 'paid' ? 'پرداخت با موفقیت انجام شد' : r === 'pending' ? 'پرداخت در انتظار تأیید است؛ از «سفارش‌های من» بررسی کنید' : r === 'unfulfillable' ? 'پرداخت انجام شد اما موجودی تمام شده؛ مدیر با شما تماس می‌گیرد' : 'پرداخت ناموفق بود', r !== 'paid'); if (tab === 'products') { tab = 'orders'; nav.querySelectorAll('.mp-tab').forEach((b, i) => b.classList.toggle('active', tabs[i][0] === tab)); } }
      const fn = { products: viewProducts, stores: viewStores, cart: viewCart, orders: viewOrders, wallet: viewWallet, vendor: viewVendor, admin: viewAdmin }[tab];
      content.replaceChildren(await fn());
    } catch (e) { content.replaceChildren(h('div', { class: 'card' }, e.message || String(e))); }
  }
  search.addEventListener('input', () => { q = search.value; clearTimeout(window.__mpSearchTimer); window.__mpSearchTimer = setTimeout(draw, 300); });
  root.replaceChildren(h('section', { class: 'mp-page' }, h('div', { class: 'mp-heading' }, h('div', {}, h('h2', {}, 'فروشگاه‌ها'), h('p', { class: 'mut' }, 'بازار خرید و فروش در پلتفرم'))), nav, search, content));
  draw();
}
