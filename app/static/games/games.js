import { h, api, toast, guard, badge, empty, fmt, fa, confirmBox } from '/static/common.js?v=20261206-4';

const API = '/api/m/games';
const card = (game, actions = []) => h('article', { class: 'games-card' },
  game.thumbnail_url
    ? h('img', { class: 'games-thumb', src: game.thumbnail_url, alt: game.name, loading: 'lazy' })
    : h('div', { class: 'games-thumb games-thumb-placeholder', 'aria-hidden': 'true' }, '🎮'),
  h('div', { class: 'games-card-body' },
    h('div', { class: 'games-card-title' }, h('h3', {}, game.name), game.is_favorite ? badge('نشان‌شده', 'ok') : null),
    h('p', { class: 'mut games-desc' }, game.description || 'بدون توضیح'),
    h('div', { class: 'games-meta' }, badge(game.category || 'عمومی'),
      game.statistics?.best_score != null ? badge('رکورد: ' + fa(game.statistics.best_score) + ' ' + (game.score_unit || ''), 'pri') : null),
    h('div', { class: 'games-actions' }, ...actions))
);

function nonce() {
  const bytes = new Uint8Array(18);
  crypto.getRandomValues(bytes);
  return Array.from(bytes, x => x.toString(16).padStart(2, '0')).join('');
}

export function mount(root) {
  let library = null, query = '', category = '', tab = 'all', active = null;
  const head = h('div', { class: 'games-heading' },
    h('div', {}, h('h2', {}, 'مرکز بازی‌ها'), h('p', { class: 'mut' }, 'بازی‌های فعال و مجاز حساب شما')),
    h('div', { class: 'games-summary', id: 'games-summary' }));
  const search = h('input', { type: 'search', class: 'games-search', placeholder: 'جست‌وجوی بازی…', 'aria-label': 'جست‌وجوی بازی', oninput: e => { query = e.target.value.trim(); draw(); } });
  const categorySelect = h('select', { class: 'games-select', 'aria-label': 'دسته‌بندی', onchange: e => { category = e.target.value; draw(); } });
  const tabs = h('div', { class: 'games-tabs', role: 'tablist' });
  const content = h('div', { class: 'games-content' });
  root.replaceChildren(head, h('section', { class: 'games-toolbar' }, search, categorySelect), tabs, content);

  function visibleGames() {
    let source = tab === 'favorites' ? library.favorites : tab === 'recent' ? library.recently_played : library.games;
    return source.filter(g => (!category || g.category === category) &&
      (!query || (g.name + ' ' + g.description + ' ' + g.category).toLocaleLowerCase().includes(query.toLocaleLowerCase())));
  }
  function draw() {
    if (!library) return;
    tabs.replaceChildren(...[['all', 'همه بازی‌ها'], ['recent', 'اخیراً بازی‌شده'], ['favorites', 'علاقه‌مندی‌ها']].map(([key, label]) =>
      h('button', { type: 'button', class: 'games-tab' + (tab === key ? ' active' : ''), 'aria-pressed': tab === key,
        onclick: () => { tab = key; draw(); } }, label)));
    const allCategories = ['همه دسته‌ها', ...library.categories];
    categorySelect.replaceChildren(...allCategories.map((label, index) => h('option', { value: index ? label : '', selected: (index ? label : '') === category }, label)));
    const items = visibleGames();
    if (!items.length) {
      content.replaceChildren(empty(tab === 'favorites' ? 'heart' : 'gamepad-2',
        tab === 'favorites' ? 'هنوز بازی موردعلاقه‌ای ندارید' : tab === 'recent' ? 'هنوز بازی‌ای انجام نداده‌اید' : 'بازی‌ای در دسترس نیست',
        tab === 'all' ? 'بازی‌ها پس از انتشار و اعطای دسترسی توسط مالک نمایش داده می‌شوند.' : 'با تغییر فیلترها دوباره بررسی کنید.'));
      return;
    }
    content.replaceChildren(h('div', { class: 'games-grid' }, ...items.map(game => card(game, [
      h('button', { class: 'btn games-play', type: 'button', onclick: guard(() => openGame(game)) }, 'بازی کن'),
      h('button', { class: 'btn sec sm', type: 'button', 'aria-label': game.is_favorite ? 'حذف از علاقه‌مندی‌ها' : 'افزودن به علاقه‌مندی‌ها',
        onclick: guard(async () => { await api(game.is_favorite ? 'DELETE' : 'POST', API + '/favorites/' + game.id); await refresh(); }) }, game.is_favorite ? '♥' : '♡'),
      h('button', { class: 'btn ghost sm', type: 'button', onclick: () => showInstructions(game) }, 'راهنما'),
    ]))));
  }
  function showInstructions(game) {
    const dialog = h('dialog', { class: 'games-dialog' }, h('div', { class: 'games-dialog-head' },
      h('h3', {}, game.name), h('button', { class: 'btn ghost sm', type: 'button', onclick: () => dialog.close() }, 'بستن')),
      h('p', {}, game.description || ''), h('h4', {}, 'راهنمای بازی'), h('p', {}, game.instructions || 'راهنمایی ثبت نشده است'),
      h('div', { class: 'row end' }, h('button', { class: 'btn', type: 'button', onclick: () => { dialog.close(); openGame(game).catch(e => toast(e.message, true)); } }, 'شروع بازی')));
    document.body.append(dialog); dialog.showModal(); dialog.addEventListener('close', () => dialog.remove(), { once: true });
  }
  async function refresh() {
    content.replaceChildren(h('div', { class: 'games-loading' }, 'در حال دریافت فهرست بازی‌ها…'));
    library = await api('GET', API + '/library');
    head.querySelector('#games-summary').replaceChildren(
      badge(fa(library.summary.total_games_played) + ' بار بازی', 'pri'),
      badge(fa(Math.floor(library.summary.total_gaming_time_seconds / 60)) + ' دقیقه بازی'));
    draw();
  }
  async function openGame(game) {
    if (active) return;
    const session = await api('POST', API + '/games/' + game.id + '/sessions');
    const bridge = nonce();
    let paused = false;
    const send = type => frame.contentWindow && frame.contentWindow.postMessage({ channel: 'games-v1', type, nonce: bridge }, '*');
    const pauseBtn = h('button', { class: 'btn sec sm', type: 'button', disabled: true, onclick: guard(() => setPaused(!paused)) }, 'توقف');
    const title = h('div', { class: 'games-play-head' }, h('div', {}, h('h3', {}, game.name), h('p', { class: 'mut' }, 'بازی در محیط ایزوله اجرا می‌شود')),
      h('div', { class: 'games-play-controls' }, pauseBtn,
        h('button', { class: 'btn sec sm', type: 'button', onclick: guard(async () => { if (!await confirmBox('شروع دوباره', 'دور جاری نیمه‌تمام ثبت می‌شود و دور تازه‌ای شروع خواهد شد. ادامه می‌دهید؟', 'شروع دوباره')) return; await restartGame(); }) }, 'شروع دوباره'),
        h('button', { class: 'btn sec sm', type: 'button', onclick: guard(async () => { if (!await confirmBox('خروج از بازی', 'جلسهٔ جاری نیمه‌تمام ثبت می‌شود. خارج شوید؟', 'خروج')) return; await leaveGame(); }) }, 'خروج'),
        h('button', { class: 'btn ghost sm', type: 'button', onclick: guard(async () => { if (frame.requestFullscreen) await frame.requestFullscreen(); else toast('تمام‌صفحه در این مرورگر پشتیبانی نمی‌شود', true); }) }, 'تمام‌صفحه')));
    const frame = h('iframe', { class: 'games-frame', title: 'بازی ' + game.name, src: session.runtime_url,
      sandbox: 'allow-scripts', allow: 'fullscreen', referrerpolicy: 'no-referrer', loading: 'eager' });
    const status = h('p', { class: 'games-runtime-status', role: 'status', 'aria-live': 'polite' }, 'در حال بارگذاری بازی…');
    const screen = h('section', { class: 'games-play-screen' }, title, frame, status);
    active = { game, session, frame, bridge, screen, finished: false, handler: null, visHandler: null, pauseBtn, isPaused: () => paused };

    // مکث/ادامه: ابتدا بازی را در iframe متوقف می‌کنیم، سپس سرور را مطلع می‌کنیم؛ در صورت خطا برمی‌گردیم.
    async function setPaused(next) {
      if (!active || active.session.id !== session.id || active.finished || next === paused) return;
      paused = next; send(next ? 'game:pause' : 'game:resume');
      pauseBtn.textContent = next ? 'ادامه' : 'توقف';
      status.textContent = next ? 'بازی متوقف شد' : 'ادامه بازی…';
      try { await api('PATCH', API + '/sessions/' + session.id, { action: next ? 'pause' : 'resume' }); }
      catch (e) {
        paused = !next; send(paused ? 'game:pause' : 'game:resume');
        pauseBtn.textContent = paused ? 'ادامه' : 'توقف'; throw e;
      }
    }
    active.visHandler = () => { if (document.hidden && !paused && !pauseBtn.disabled) setPaused(true).catch(() => {}); };
    document.addEventListener('visibilitychange', active.visHandler);

    active.handler = async event => {
      const current = active;
      if (!current || event.source !== current.frame.contentWindow || event.origin !== 'null') return;
      const data = event.data;
      if (!data || data.channel !== 'games-v1' || data.nonce !== current.bridge) return;
      if (data.type === 'game:ready') {
        clearTimeout(current.loadTimeout);
        pauseBtn.disabled = false;
        if (!paused) status.textContent = 'بازی شروع شد';
      } else if (data.type === 'game:error') {
        status.textContent = 'خطا در اجرای بازی؛ می‌توانید خارج شوید یا دوباره شروع کنید.';
        toast('اجرای بازی با خطا روبه‌رو شد', true);
      } else if (data.type === 'game:finish' && !current.finished) {
        current.finished = true;
        pauseBtn.disabled = true;
        clearTimeout(current.loadTimeout);
        cleanupListeners(current);
        status.textContent = 'در حال ثبت نتیجه…';
        const report = data.report && typeof data.report === 'object' ? data.report : null;
        try {
          if (report && JSON.stringify(report).length > 12000) throw new Error('گزارش بازی نامعتبر است');
          const result = await api('POST', API + '/sessions/' + current.session.id + '/finish', report ? { report } : undefined);
          frame.hidden = true;
          const unit = result.score_unit ? ' ' + result.score_unit : '';
          screen.append(h('div', { class: 'games-result' }, h('h3', {}, result.outcome?.title || 'بازی تمام شد'),
            h('p', {}, result.outcome?.message || ''),
            h('p', { class: 'mut' }, result.statistics.best_score == null ? 'هنوز رکوردی ثبت نشده است' : 'بهترین رکورد: ' + fa(result.statistics.best_score) + unit),
            h('div', { class: 'row end' }, h('button', { class: 'btn sec', type: 'button', onclick: guard(async () => { active = null; await refresh(); }) }, 'بازگشت به بازی‌ها'),
              h('button', { class: 'btn', type: 'button', onclick: guard(async () => { active = null; await openGame(game); }) }, 'بازی دوباره'))));
          status.textContent = 'نتیجه ثبت شد.';
        } catch (e) {
          status.textContent = e.message; toast(e.message, true);
          screen.append(h('div', { class: 'row end' }, h('button', { class: 'btn sec', type: 'button', onclick: guard(async () => { active = null; await refresh(); }) }, 'بازگشت به بازی‌ها')));
        }
      }
    };
    addEventListener('message', active.handler);
    frame.addEventListener('load', () => {
      if (!active || active.session.id !== session.id) return;
      send('game:init');
      status.textContent = 'در حال آماده‌سازی…';
    }, { once: true });
    root.replaceChildren(screen);
    active.loadTimeout = setTimeout(() => {
      if (active && active.session.id === session.id && !active.finished && pauseBtn.disabled) {
        status.textContent = 'بازی بارگذاری نشد یا پاسخ نداد؛ خارج شوید و دوباره تلاش کنید.';
        toast('اجرای بازی با خطا روبه‌رو شد', true);
      }
    }, 12000);
  }
  function cleanupListeners(current) {
    clearTimeout(current.loadTimeout);
    removeEventListener('message', current.handler);
    if (current.visHandler) document.removeEventListener('visibilitychange', current.visHandler);
  }
  async function closeActive() {
    const current = active;
    if (!current) return null;
    cleanupListeners(current);
    try {
      current.frame.contentWindow?.postMessage({ channel: 'games-v1', type: 'game:destroy', nonce: current.bridge }, '*');
      if (!current.finished) await api('PATCH', API + '/sessions/' + current.session.id, { action: 'abandon' });
    } finally { active = null; }
    return current.game;
  }
  async function leaveGame() {
    try { await closeActive(); } finally { await refresh(); }
  }
  async function restartGame() {
    const game = await closeActive();
    if (game) await openGame(game);
  }

  refresh().catch(e => content.replaceChildren(empty('alert', 'دریافت بازی‌ها ناموفق بود', e.message,
    h('button', { class: 'btn sec', type: 'button', onclick: guard(refresh) }, 'تلاش دوباره'))));
}
