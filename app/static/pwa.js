/* ثبت Service Worker و دکمهٔ «نصب برنامه» */
(() => {
  if ('serviceWorker' in navigator) addEventListener('load', () => navigator.serviceWorker.register('/sw.js', { scope: '/' }).catch(() => {}));
  const standalone = matchMedia('(display-mode: standalone)').matches || navigator.standalone === true;
  if (standalone) return;
  let deferred = null, box = null;
  const remove = () => { if (box) { box.remove(); box = null; } };
  const show = (text, onclick) => {
    remove();
    box = document.createElement('div'); box.className = 'pwa-install'; box.setAttribute('role', 'region'); box.setAttribute('aria-label', 'نصب برنامه');
    const msg = document.createElement('span'); msg.textContent = text; box.append(msg);
    if (onclick) { const b = document.createElement('button'); b.type = 'button'; b.className = 'btn sm'; b.textContent = 'نصب'; b.addEventListener('click', onclick); box.append(b); }
    const x = document.createElement('button'); x.type = 'button'; x.className = 'btn ghost sm'; x.setAttribute('aria-label', 'بستن'); x.textContent = '✕';
    x.addEventListener('click', () => { try { localStorage.setItem('pwa-dismissed', String(Date.now())); } catch (e) {} remove(); });
    box.append(x); document.body.append(box);
  };
  const dismissed = () => { try { return Date.now() - Number(localStorage.getItem('pwa-dismissed') || 0) < 7 * 864e5; } catch (e) { return false; } };
  addEventListener('beforeinstallprompt', e => {
    e.preventDefault(); deferred = e;
    if (!dismissed()) show('این برنامه را روی دستگاه نصب کنید', async () => { deferred.prompt(); await deferred.userChoice.catch(() => {}); deferred = null; remove(); });
  });
  addEventListener('appinstalled', remove);
  // iOS Safari رویداد نصب ندارد؛ راهنمای دستی
  const ios = /iphone|ipad|ipod/i.test(navigator.userAgent) && !/crios|fxios/i.test(navigator.userAgent);
  if (ios && !dismissed()) setTimeout(() => show('برای نصب: دکمهٔ Share را بزنید و «Add to Home Screen» را انتخاب کنید'), 2500);
})();
