// ابزارهای مشترک: ساخت DOM بدون innerHTML (ضد XSS) و کلاینت API با CSRF
export function h(tag, attrs = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === 'class') e.className = v;
    else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
    else if (v !== false && v != null) e.setAttribute(k, v === true ? '' : v);
  }
  for (const k of kids.flat()) if (k != null && k !== false) e.append(k.nodeType ? k : document.createTextNode(String(k)));
  return e;
}
let csrf = null;
export const state = { user: null };
export async function api(method, url, body, isForm) {
  if (!csrf) csrf = (await (await fetch('/api/auth/csrf')).json()).csrf;
  const opt = { method, headers: { 'x-csrf-token': csrf }, credentials: 'same-origin' };
  if (body && !isForm) { opt.headers['content-type'] = 'application/json'; opt.body = JSON.stringify(body); }
  if (isForm) opt.body = body;
  const r = await fetch(url, opt);
  if (r.status === 204) return null;
  let d = null; try { d = await r.json(); } catch (_) {}
  if (!r.ok) {
    const m = d && d.detail; throw new Error(typeof m === 'string' ? m : Array.isArray(m) ? m.map(x => x.msg).join('، ') : 'خطا');
  }
  if (d && d.csrf) csrf = d.csrf;
  return d;
}
export function toast(msg, err) {
  const t = h('div', { class: 'toast' + (err ? ' err' : '') }, msg);
  document.body.append(t); setTimeout(() => t.remove(), 3500);
}
export const guard = fn => async (...a) => { try { await fn(...a); } catch (e) { toast(e.message, true); } };
export function applyTheme(t) { document.documentElement.dataset.theme = t || (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'); }
export const fmt = d => d ? new Date(d + 'Z').toLocaleString('fa-IR') : '—';
export const bytes = n => n > 1048576 ? (n / 1048576).toFixed(1) + ' MB' : Math.ceil(n / 1024) + ' KB';
