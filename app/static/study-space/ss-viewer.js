// نمایش‌دهنده‌ی PDF (بوم تک‌صفحه‌ای؛ برگرفته از نمونه‌ی اتاق مخفی) و فایل HTML ایزوله.
// فایل‌ها فقط با لینک امضاشده‌ی کوتاه‌عمر (POST /library/files/{id}/url) خوانده می‌شوند؛ هیچ مسیر عمومی‌ای وجود ندارد.
import { call, L } from '/static/study-space/ss-core.js';

const MAX_PX = 10e6, ZMIN = 1, ZMAX = 5;
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
const el = (c, t = 'div') => { const e = document.createElement(t); if (c) e.className = c; return e; };
let lib = null;
async function pdfjs() {
  if (lib) return lib;
  const m = await import('/static/study-space/vendor/pdf.min.js');
  m.GlobalWorkerOptions.workerSrc = '/static/study-space/vendor/pdf.worker.min.js';
  return (lib = m);
}
export const signedUrl = fid => call('POST', `/library/files/${fid}/url`);

export function createViewer(host, o = {}) {
  const root = el('rv'), stage = el('rv-stage'), sheet = el('rv-sheet'), msg = el('rv-msg');
  host.append(root); stage.tabIndex = 0; stage.setAttribute('role', 'document'); stage.setAttribute('aria-label', 'محتوای کتاب');
  msg.setAttribute('role', 'status'); stage.append(sheet); root.append(stage, msg);
  const S = { doc: null, n: 1, N: 0, zoom: 1, fit: 'width', rtl: !!o.rtl, theme: o.theme || 'paper', cv: null, rt: 0, task: null, renders: 0, dead: false };
  const emit = () => o.onChange && o.onChange({ page: S.n, pages: S.N, zoom: S.zoom, fit: S.fit, theme: S.theme });
  const say = (t, bad) => { msg.textContent = t || ''; msg.hidden = !t; msg.className = 'rv-msg' + (bad ? ' bad' : ''); };
  const applyTheme = () => { root.classList.remove('rv-paper', 'rv-night', 'rv-plain'); root.classList.add('rv-' + S.theme); };
  applyTheme(); say(''); stage.style.touchAction = 'pan-y';

  async function render() {
    if (!S.doc || S.dead) return;
    const my = ++S.rt;
    if (S.task) { try { S.task.cancel(); } catch (_) { /* */ } S.task = null; }
    let page;
    try { page = await S.doc.getPage(S.n); } catch (_) { if (my === S.rt && !S.dead) say('بارگذاری صفحه ناموفق بود', true); return; }
    if (my !== S.rt || S.dead) return;
    const vp1 = page.getViewport({ scale: 1 });
    const W = stage.clientWidth || 360, H = stage.clientHeight || 600;
    const css = (S.fit === 'page' ? Math.min(W / vp1.width, H / vp1.height) : W / vp1.width) * S.zoom;
    let out = css * Math.min(window.devicePixelRatio || 1, 2);
    const px = vp1.width * out * vp1.height * out; if (px > MAX_PX) out *= Math.sqrt(MAX_PX / px);
    const vp = page.getViewport({ scale: out });
    const cv = document.createElement('canvas'); cv.className = 'rv-cv';
    cv.width = Math.max(1, Math.floor(vp.width)); cv.height = Math.max(1, Math.floor(vp.height));
    cv.style.width = vp1.width * css + 'px'; cv.style.height = vp1.height * css + 'px';
    const ctx = cv.getContext('2d', { alpha: false }); ctx.fillStyle = '#fff'; ctx.fillRect(0, 0, cv.width, cv.height);
    const task = page.render({ canvasContext: ctx, viewport: vp }); S.task = task;
    try { await task.promise; } catch (e) {
      if (e && e.name === 'RenderingCancelledException') return;
      if (my === S.rt && !S.dead) { cv.width = cv.height = 0; say('نمایش این صفحه ناموفق بود', true); } return;
    }
    if (my !== S.rt || S.dead) { cv.width = cv.height = 0; return; }
    S.task = null; say('');
    const old = S.cv; S.cv = cv; sheet.replaceChildren(cv); if (old) old.width = old.height = 0;
    S.renders++; try { page.cleanup(); } catch (_) { /* */ }
    if (S.renders % 8 === 0) { try { S.doc.cleanup(); } catch (_) { /* */ } }
    if (S.n < S.N) S.doc.getPage(S.n + 1).catch(() => {});
  }
  let rq = 0; const later = (ms = 0) => { clearTimeout(rq); rq = setTimeout(render, ms); };
  function goto(n, { silent } = {}) {
    if (!S.N) return false; n = clamp(Math.round(+n) || 1, 1, S.N); if (n === S.n) return false;
    S.n = n; stage.scrollTop = 0; if (!silent) emit(); later(); return true;
  }
  const fwd = () => goto(S.n + 1), back = () => goto(S.n - 1);
  const physical = side => (S.rtl ? (side === 'left' ? fwd : back) : (side === 'left' ? back : fwd))();
  function setZoom(z, cx, cy) {
    z = clamp(z, ZMIN, ZMAX); if (Math.abs(z - S.zoom) < 0.001) return;
    const c = S.cv, r = c ? c.getBoundingClientRect() : null, sr = stage.getBoundingClientRect();
    const px = cx == null ? sr.left + sr.width / 2 : cx, py = cy == null ? sr.top + sr.height / 2 : cy;
    let fx = .5, fy = 0; if (r && r.width && r.height) { fx = clamp((px - r.left) / r.width, 0, 1); fy = clamp((py - r.top) / r.height, 0, 1); }
    const k = z / S.zoom; S.zoom = z; stage.style.touchAction = z > 1.02 ? 'pan-x pan-y' : 'pan-y'; stage.classList.toggle('rv-zoomed', z > 1.02);
    if (c) { c.style.width = parseFloat(c.style.width) * k + 'px'; c.style.height = parseFloat(c.style.height) * k + 'px';
      const r2 = c.getBoundingClientRect(); stage.scrollLeft += (r2.left + fx * r2.width) - px; stage.scrollTop += (r2.top + fy * r2.height) - py; }
    emit(); later(120);
  }
  const setFit = f => { S.fit = f === 'page' ? 'page' : 'width'; S.zoom = 1; stage.style.touchAction = 'pan-y'; stage.classList.remove('rv-zoomed'); stage.scrollTop = stage.scrollLeft = 0; emit(); later(); };

  // ورودی لمس/ماوس: تپ لبه = ورق، سوایپ = ورق، دابل‌تپ = زوم، پینچ
  let pd = null, lastTap = 0, lastX = 0, lastY = 0, tapTimer = 0, pinching = false;
  stage.addEventListener('pointerdown', e => { if (!e.isPrimary || pinching) return; pd = { x: e.clientX, y: e.clientY, lx: e.clientX, ly: e.clientY, t: Date.now(), sl: stage.scrollLeft, st: stage.scrollTop }; });
  stage.addEventListener('pointercancel', () => { pd = null; stage.classList.remove('rv-grab'); });
  stage.addEventListener('pointermove', e => {
    if (!pd || !e.isPrimary || e.pointerType !== 'mouse' || !(e.buttons & 1) || S.zoom <= 1.02) return;
    stage.scrollLeft -= e.clientX - pd.lx; stage.scrollTop -= e.clientY - pd.ly; pd.lx = e.clientX; pd.ly = e.clientY; stage.classList.add('rv-grab');
  });
  stage.addEventListener('pointerup', e => {
    if (!pd || !e.isPrimary || pinching) { pd = null; return; }
    const dx = e.clientX - pd.x, dy = e.clientY - pd.y, dt = Date.now() - pd.t;
    const moved = Math.hypot(dx, dy) > 10 || Math.abs(stage.scrollLeft - pd.sl) > 2 || Math.abs(stage.scrollTop - pd.st) > 2;
    pd = null; stage.classList.remove('rv-grab');
    if (moved) { if (S.zoom <= 1.02 && Math.abs(dx) > 60 && Math.abs(dx) > 1.6 * Math.abs(dy) && dt < 700) { const toRight = dx > 0; (S.rtl ? toRight : !toRight) ? fwd() : back(); } return; }
    const r = stage.getBoundingClientRect(), rx = (e.clientX - r.left) / r.width, now = Date.now();
    if (S.zoom <= 1.02 && (rx < .3 || rx > .7)) { clearTimeout(tapTimer); physical(rx < .3 ? 'left' : 'right'); return; }
    if (now - lastTap < 320 && Math.hypot(e.clientX - lastX, e.clientY - lastY) < 40) { clearTimeout(tapTimer); lastTap = 0; setZoom(S.zoom > 1.02 ? 1 : 2.5, e.clientX, e.clientY); return; }
    lastTap = now; lastX = e.clientX; lastY = e.clientY; clearTimeout(tapTimer); tapTimer = setTimeout(() => { lastTap = 0; o.onTap && o.onTap(); }, 330);
  });
  let p0 = null; const dist = t => Math.hypot(t[0].clientX - t[1].clientX, t[0].clientY - t[1].clientY);
  stage.addEventListener('touchstart', e => { if (e.touches.length === 2) { pinching = true; pd = null; p0 = { d: dist(e.touches), z: S.zoom }; } }, { passive: true });
  stage.addEventListener('touchmove', e => { if (e.touches.length !== 2 || !p0) return; e.preventDefault(); setZoom(p0.z * dist(e.touches) / p0.d, (e.touches[0].clientX + e.touches[1].clientX) / 2, (e.touches[0].clientY + e.touches[1].clientY) / 2); }, { passive: false });
  stage.addEventListener('touchend', e => { if (e.touches.length < 2) { p0 = null; if (!e.touches.length) setTimeout(() => { pinching = false; }, 50); } }, { passive: true });
  stage.addEventListener('wheel', e => { if (!e.ctrlKey) return; e.preventDefault(); setZoom(S.zoom * (e.deltaY < 0 ? 1.1 : 1 / 1.1), e.clientX, e.clientY); }, { passive: false });
  let keysOn = o.keys !== false;
  const onKey = e => {
    if (!keysOn || e.ctrlKey || e.metaKey || e.altKey || (e.target && /^(INPUT|SELECT|TEXTAREA)$/.test(e.target.tagName))) return;
    const k = e.key; let hnd = true;
    if (S.zoom > 1.02 && (k === 'ArrowLeft' || k === 'ArrowRight')) stage.scrollBy({ left: k === 'ArrowLeft' ? -120 : 120 });
    else if (k === 'ArrowLeft') physical('left'); else if (k === 'ArrowRight') physical('right');
    else if (k === 'PageDown' || (k === ' ' && !e.shiftKey)) fwd(); else if (k === 'PageUp' || (k === ' ' && e.shiftKey)) back();
    else if (k === 'Home') goto(1); else if (k === 'End') goto(S.N);
    else if (k === '+' || k === '=') setZoom(S.zoom * 1.25); else if (k === '-') setZoom(S.zoom / 1.25); else if (k === '0') setFit(S.fit);
    else hnd = false;
    if (hnd) e.preventDefault();
  };
  document.addEventListener('keydown', onKey);
  let ro = null; if (window.ResizeObserver) { let first = true; ro = new ResizeObserver(() => { if (first) { first = false; return; } later(180); }); ro.observe(stage); }

  let task = null;
  async function open(fid, { page = 1 } = {}) {
    say('در حال بازکردن کتاب…');
    try {
      const [lb, u] = await Promise.all([pdfjs(), signedUrl(fid)]);
      const r = await fetch(u.url, { credentials: 'same-origin', cache: 'no-store' });
      if (!r.ok) throw new Error(r.status === 404 ? 'این کتاب پیدا نشد یا دسترسی شما به آن بسته شده است' : 'دریافت کتاب ناموفق بود');
      task = lb.getDocument({ data: new Uint8Array(await r.arrayBuffer()), isEvalSupported: false, enableXfa: false });
      S.doc = await task.promise;
    } catch (e) { say(e.name === 'PasswordException' ? 'این فایل رمزدار است و قابل نمایش نیست' : e.message || 'باز کردن کتاب ناموفق بود', true); throw e; }
    S.N = S.doc.numPages; S.n = clamp(Math.round(+page) || 1, 1, S.N); emit(); await render(); return { pages: S.N };
  }
  function destroy() {
    S.dead = true; clearTimeout(rq); clearTimeout(tapTimer); document.removeEventListener('keydown', onKey); if (ro) ro.disconnect();
    if (S.task) { try { S.task.cancel(); } catch (_) { /* */ } } if (S.cv) S.cv.width = S.cv.height = 0;
    sheet.replaceChildren(); if (task) { try { task.destroy(); } catch (_) { /* */ } } root.remove();
  }
  return { kind: 'pdf', open, destroy, goto, next: fwd, prev: back, setKeys: b => { keysOn = !!b; }, zoomBy: f => setZoom(S.zoom * f), setFit,
    setRtl(b) { S.rtl = !!b; }, setTheme(t) { S.theme = ['paper', 'night', 'plain'].includes(t) ? t : 'paper'; applyTheme(); emit(); },
    state: () => ({ page: S.n, pages: S.N, zoom: S.zoom, fit: S.fit, theme: S.theme }), stage, watch() {} };
}

// فایل HTML تعاملی: iframe با sandbox بدون allow-same-origin ⇒ مبدأ مات؛ به نشست/توکن‌های سایت دسترسی ندارد.
// پیام‌های iframe فقط از همین پنجره و پس از اعتبارسنجی SSLive.fromFrame پذیرفته می‌شود.
export function createHtmlViewer(host, o = {}) {
  const root = el('rv rv-html'), fr = el('rv-frame', 'iframe');
  fr.setAttribute('sandbox', 'allow-scripts allow-forms allow-modals'); fr.referrerPolicy = 'no-referrer'; fr.setAttribute('title', 'فایل تعاملی');
  root.append(fr); host.append(root);
  let dead = false, watching = false;
  const tell = () => { try { if (fr.contentWindow) fr.contentWindow.postMessage(L.watchCommand(watching), '*'); } catch (_) { /* */ } };
  const onMsg = e => {
    if (dead) return; const m = L.fromFrame(e, fr.contentWindow); if (!m) return;
    if (m.type === 'ready') tell(); else if (m.type === 'result') o.onResult && o.onResult(m);
    else if (m.type === 'snap') o.onSnap && o.onSnap(m); else if (m.type === 'toobig') o.onTooBig && o.onTooBig();
  };
  window.addEventListener('message', onMsg);
  async function open(fid) {
    const u = await signedUrl(fid);
    await new Promise((res, rej) => {
      const to = setTimeout(() => rej(new Error('بارگذاری فایل تعاملی طول کشید')), 30000);
      fr.onload = () => { clearTimeout(to); tell(); res(); };
      fr.src = u.url + '?bridge=1';
    });
    o.onChange && o.onChange({ page: 1, pages: 0 }); return { pages: 0 };
  }
  const no = () => false;
  return { kind: 'html', open, destroy() { dead = true; window.removeEventListener('message', onMsg); fr.src = 'about:blank'; root.remove(); },
    goto: no, next: no, prev: no, setKeys: no, zoomBy: no, setFit: no, setRtl: no, setTheme: no, watch(on) { watching = !!on; tell(); },
    state: () => ({ page: 1, pages: 0, zoom: 1, fit: 'width', theme: 'paper' }), stage: fr };
}
