// کارت‌های حافظه (شبیه Anki): دسته‌ها، ورود فایل، مرور فاصله‌دار، مرور کارت‌ها، آمار
import { h, api, toast, guard, fa, ico, badge, field, openModal, confirmBox, empty, errorState, load, state } from '/static/common.js';

const TZ = () => new Date().getTimezoneOffset();
const U = '/api/m/anki';
const CLOZE = /\{\{c(\d+)::(.*?)(?:::(.*?))?\}\}/gs;

export const fmtIvl = s => s < 60 ? '<۱ د' : s < 3600 ? fa(Math.round(s / 60)) + ' د' : s < 86400 ? fa(Math.round(s / 3600)) + ' س'
  : s < 86400 * 30 ? fa(Math.round(s / 86400)) + ' روز' : s < 86400 * 365 ? fa(+(s / 86400 / 30).toFixed(1)) + ' ماه' : fa(+(s / 86400 / 365).toFixed(1)) + ' سال';

// متن cloze → گره‌های DOM. روی پرسش: جای خالی؛ روی پاسخ: جواب پررنگ
export function renderFace(c, reveal) {
  if (c.kind !== 'cloze') return [c.front];
  const out = []; let last = 0, m; CLOZE.lastIndex = 0;
  while ((m = CLOZE.exec(c.front))) {
    out.push(c.front.slice(last, m.index)); last = m.index + m[0].length;
    if (+m[1] === c.cloze_idx) out.push(h('span', { class: reveal ? 'ak-hit' : 'ak-hole' }, reveal ? m[2] : '[' + (m[3] || '…') + ']'));
    else out.push(m[2]);
  }
  out.push(c.front.slice(last)); return out;
}

export async function mount(box, ctx = {}) {
  const body = h('div', { class: 'stack' }), seg = h('div', { class: 'seg', role: 'group', 'aria-label': 'بخش‌ها' });
  let tab = 'decks', cleanup = null;
  ctx.onLeave?.(() => cleanup?.());
  const tabs = [['decks', 'دسته‌ها'], ['browse', 'مرور کارت‌ها'], ['stats', 'آمار']];
  const go = t => { cleanup?.(); cleanup = null; tab = t; drawSeg(); VIEW[t](); };
  const drawSeg = () => seg.replaceChildren(...tabs.map(([k, l]) => h('button', { type: 'button', 'aria-pressed': k === tab, onclick: () => go(k) }, l)));
  const holder = h('div'); body.append(holder);
  const show = (...n) => holder.replaceChildren(...n.flat());

  // ───── دسته‌ها ─────
  async function decks() {
    await load(holder, () => api('GET', `${U}/decks?tz=${TZ()}`), list => {
      const acts = h('div', { class: 'row' },
        h('button', { class: 'btn', type: 'button', onclick: importDialog }, ico('dl'), 'ورود فایل کارت'),
        h('button', { class: 'btn sec', type: 'button', onclick: () => deckDialog() }, ico('plus'), 'دستهٔ جدید'),
        h('button', { class: 'btn sec', type: 'button', disabled: !list.length, onclick: () => cardDialog(list) }, ico('card'), 'کارت جدید'));
      if (!list.length) return [acts, h('p'), empty('card', 'هنوز دسته‌ای ندارید', 'فایل Anki (apkg) یا فایل متنی/CSV وارد کنید، یا دسته و کارت دستی بسازید.')];
      return [acts, h('p'), h('div', { class: 'ak-decks' }, list.map(d => h('article', { class: 'card ak-deck' },
        h('div', {}, h('h3', {}, d.name), h('span', { class: 'mut' }, fa(d.total) + ' کارت')),
        h('div', { class: 'ak-cnt', 'aria-label': 'کارت‌های امروز' },
          cnt('جدید', d.new_today, 'ak-n'), cnt('یادگیری', d.learn, 'ak-l'), cnt('مرور', d.due, 'ak-r')),
        h('div', { class: 'row ak-acts' },
          h('button', { class: 'btn', type: 'button', disabled: !(d.new_today + d.learn + d.due), onclick: () => study(d) }, 'مطالعه'),
          h('button', { class: 'btn ghost sm icon', type: 'button', 'aria-label': 'تنظیمات ' + d.name, onclick: () => deckDialog(d) }, ico('settings')),
          h('button', { class: 'btn ghost sm icon', type: 'button', 'aria-label': 'خروجی TSV ' + d.name, onclick: guard(() => download(d, 'tsv')) }, ico('send')),
          h('button', { class: 'btn ghost sm icon', type: 'button', 'aria-label': 'حذف ' + d.name, onclick: guard(async () => {
            if (await confirmBox('حذف دسته', `«${d.name}» با ${fa(d.total)} کارت و تاریخچه‌اش حذف شود؟ قابل بازگشت نیست.`, 'حذف')) { await api('DELETE', `${U}/decks/${d.id}`); toast('حذف شد'); decks(); } }) }, ico('trash'))))))];
    });
  }
  const cnt = (l, n, c) => h('span', { class: c + (n ? '' : ' ak-z') }, fa(n), h('small', {}, l));

  async function download(d, fmt) {
    const r = await fetch(`${U}/decks/${d.id}/export?fmt=${fmt}`, { credentials: 'same-origin' });
    if (!r.ok) throw new Error('دریافت خروجی ناموفق بود');
    const a = h('a', { href: URL.createObjectURL(await r.blob()), download: `${d.name.replace(/[^\p{L}\p{N} _-]/gu, '')}.${fmt === 'json' ? 'json' : 'txt'}` });
    document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 4000);
  }

  function deckDialog(d) {
    const name = h('input', { value: d?.name || '', maxlength: 80 }), npd = h('input', { type: 'number', min: 0, max: 1000, value: d?.new_per_day ?? 20, inputmode: 'numeric' });
    const fn = field('نام دسته', name), fl = field('کارت جدید در هر روز', npd, 'حداکثر تعداد کارت‌هایی که هر روز برای اولین بار یاد می‌گیرید.');
    const m = openModal(d ? 'تنظیمات دسته' : 'دستهٔ جدید', h('form', { novalidate: true, class: 'mbody', onsubmit: guard(async e => {
      e.preventDefault(); if (!fn.setError(name.value.trim() ? '' : 'نام را وارد کنید')) return;
      const b = { name: name.value.trim(), new_per_day: Math.max(0, Math.min(1000, +npd.value || 0)) };
      try { d ? await api('PATCH', `${U}/decks/${d.id}`, b) : await api('POST', `${U}/decks`, b); } catch (x) { fn.setError(x.message); throw x; }
      m.close(); decks(); }) }, fn, fl, h('div', { class: 'row end' }, d ? h('button', { class: 'btn sec', type: 'button', onclick: guard(() => download(d, 'json')) }, 'خروجی JSON') : null, h('button', { class: 'btn', type: 'submit' }, 'ذخیره'))));
    name.focus();
  }

  function cardDialog(list, card, after) {
    const sel = h('select', {}, list.map(d => h('option', { value: d.id }, d.name))), fr = h('textarea', { rows: 3 }), bk = h('textarea', { rows: 3 }), tg = h('input', { class: 'ak-tags', placeholder: 'tag1 tag2' });
    if (card) { sel.value = card.deck_id; fr.value = card.front; bk.value = card.back; tg.value = card.tags; }
    const ff = field('روی کارت', fr, card?.kind === 'cloze' ? 'متن cloze: بخش پنهان را به شکل {{c1::پاسخ}} بنویسید.' : 'برای cloze بنویسید: پایتخت ایران {{c1::تهران}} است.'), fb = field('پشت کارت', bk, 'برای کارت cloze اختیاری است (توضیح اضافه).');
    const m = openModal(card ? 'ویرایش کارت' : 'کارت جدید', h('form', { novalidate: true, class: 'mbody', onsubmit: guard(async e => {
      e.preventDefault(); const f = fr.value.trim(), b = bk.value.trim(), cl = /\{\{c\d+::/.test(f);
      if (!ff.setError(f ? '' : 'متن روی کارت لازم است') || !fb.setError(b || cl || card ? '' : 'متن پشت کارت لازم است')) return;
      if (card) await api('PATCH', `${U}/cards/${card.id}`, { front: f, back: b, tags: tg.value, deck_id: +sel.value });
      else { const r = await api('POST', `${U}/cards`, { deck_id: +sel.value, front: f, back: b, tags: tg.value }); toast(r.created > 1 ? `${fa(r.created)} کارت cloze ساخته شد` : 'کارت اضافه شد'); }
      if (card || !e.submitter?.dataset.more) { m.close(); after ? after() : go(tab); } else { fr.value = bk.value = ''; fr.focus(); } }) },
      field('دسته', sel), ff, fb, field('برچسب‌ها', tg), h('div', { class: 'row end' }, card ? null : h('button', { class: 'btn sec', type: 'submit', 'data-more': 1 }, 'افزودن و کارت بعدی'), h('button', { class: 'btn', type: 'submit' }, card ? 'ذخیره' : 'افزودن'))));
    fr.focus();
  }

  function importDialog() {
    const file = h('input', { type: 'file', accept: '.apkg,.txt,.csv,.tsv,.json,.text', class: 'sr', tabindex: '-1' }), name = h('input', { value: 'عمومی', maxlength: 80 });
    const label = h('strong', {}, 'انتخاب فایل'), drop = h('div', { class: 'ak-drop', role: 'button', tabindex: '0', onclick: () => file.click(), onkeydown: e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); file.click(); } } },
      ico('dl'), label, h('span', { class: 'mut' }, 'apkg ، txt ، csv ، tsv ، json — حداکثر ۴۰ مگابایت'));
    const pick = f => { if (f) label.textContent = f.name; };
    file.addEventListener('change', () => pick(file.files[0]));
    for (const ev of ['dragover', 'dragenter']) drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.add('on'); });
    for (const ev of ['dragleave', 'drop']) drop.addEventListener(ev, () => drop.classList.remove('on'));
    drop.addEventListener('drop', e => { e.preventDefault(); if (e.dataTransfer.files[0]) { file.files = e.dataTransfer.files; pick(file.files[0]); } });
    const fe = h('div', { class: 'ferr', role: 'alert' }), fn = field('نام دسته (برای فایل‌های متنی/CSV)', name, 'فایل apkg نام دسته‌ها را خودش دارد.');
    const go_ = h('button', { class: 'btn', type: 'submit' }, 'وارد کردن');
    const m = openModal('ورود فایل کارت', h('form', { novalidate: true, class: 'mbody', onsubmit: guard(async e => {
      e.preventDefault(); fe.textContent = ''; if (!file.files[0]) { fe.textContent = 'ابتدا یک فایل انتخاب کنید'; return; }
      const fd = new FormData(); fd.append('file', file.files[0]); fd.append('deck', name.value.trim() || 'عمومی'); go_.setAttribute('aria-busy', 'true'); go_.disabled = true;
      try { const r = await api('POST', `${U}/import`, fd, true); m.close(); toast(`${fa(r.total)} کارت وارد شد` + (r.media_skipped ? ` (${fa(r.media_skipped)} تصویر/صدا نادیده گرفته شد)` : '')); decks(); }
      catch (x) { fe.textContent = x.message; throw x; } finally { go_.removeAttribute('aria-busy'); go_.disabled = false; } }) },
      drop, file, fe, fn,
      h('details', {}, h('summary', {}, 'فرمت فایل‌ها'), h('ul', { class: 'mut' },
        h('li', {}, 'apkg: خروجی Anki. هنگام Export گزینهٔ «Support older Anki versions» را روشن کنید. فقط متن و برچسب وارد می‌شود؛ تصویر/صدا و پیشرفت قبلی نه.'),
        h('li', {}, 'txt / csv / tsv: هر خط یک کارت؛ ستون‌ها: روی کارت، پشت کارت، برچسب (اختیاری). جداکننده Tab، ویرگول یا ; است.'),
        h('li', {}, 'cloze: در ستون اول بنویسید {{c1::پاسخ}}. JSON: فهرستی از {front, back, tags}.'))),
      h('div', { class: 'row end' }, h('button', { class: 'btn sec', type: 'button', onclick: () => m.close() }, 'انصراف'), go_)));
  }

  // ───── مطالعه ─────
  async function study(d) {
    cleanup?.(); show(h('div', { class: 'sk card' }));
    let q; try { q = await api('GET', `${U}/decks/${d.id}/queue?tz=${TZ()}`); } catch (e) { return show(errorState(e, () => study(d))); }
    const mk = c => ({ ...c, t: Date.parse(c.due_at) });
    let learn = q.learn.map(mk), rev = q.review.map(mk), nw = q.new.map(mk), cur = null, shown = false, busy = false, done = 0;
    const counts = h('div', { class: 'ak-cnt', 'aria-live': 'polite' }), stage = h('div', { class: 'card ak-stage' }), rate = h('div', { class: 'ak-rate' });
    const next = () => {
      const now = Date.now(), ready = learn.filter(c => c.t <= now).sort((a, b) => a.t - b.t)[0];
      if (ready) { learn.splice(learn.indexOf(ready), 1); return ready; }
      return rev.shift() || nw.shift() || learn.sort((a, b) => a.t - b.t).shift() || null;
    };
    function draw() {
      counts.replaceChildren(cnt('جدید', nw.length + (cur && cur.state === 0 ? 1 : 0), 'ak-n'), cnt('یادگیری', learn.length + (cur && (cur.state === 1 || cur.state === 3) ? 1 : 0), 'ak-l'), cnt('مرور', rev.length + (cur && cur.state === 2 ? 1 : 0), 'ak-r'));
      if (!cur) { rate.replaceChildren(); stage.replaceChildren(empty('check', 'تمام شد 🎉', done ? `${fa(done)} مرور انجام دادید. فردا ادامه دهید.` : 'کارتی برای مرور نیست.', h('button', { class: 'btn', type: 'button', onclick: back }, 'بازگشت به دسته‌ها'))); return; }
      stage.replaceChildren(h('div', { class: 'ak-face' }, renderFace(cur, false)));
      if (shown) {
        stage.append(h('div', { class: 'ak-face ans', 'aria-live': 'polite' }, ...(cur.kind === 'cloze' ? [renderFace(cur, true), cur.back ? h('div', { class: 'mut' }, cur.back) : null] : [cur.back])));
        const L = [['again', 'دوباره'], ['hard', 'سخت'], ['good', 'خوب'], ['easy', 'آسان']];
        rate.replaceChildren(...L.map(([k, l], i) => h('button', { class: 'btn ' + k, type: 'button', disabled: busy, 'aria-label': `${l} — ${fmtIvl(cur.next[i])} (کلید ${i + 1})`, onclick: () => answer(i + 1) }, l, h('small', {}, fmtIvl(cur.next[i])))));
      } else rate.replaceChildren(h('button', { class: 'btn wide', type: 'button', onclick: reveal }, 'نمایش پاسخ (فاصله یا Enter)'));
    }
    const reveal = () => { if (cur && !shown) { shown = true; draw(); } };
    async function answer(r) {
      if (!cur || !shown || busy) return; busy = true; draw();
      try {
        const u = mk(await api('POST', `${U}/cards/${cur.id}/review`, { rating: r })); done++;
        if (u.state === 1 || u.state === 3) learn.push(u);
        cur = next(); shown = false;
      } catch (e) { toast(e.message, true); } finally { busy = false; draw(); }
    }
    const key = e => {
      if (e.target.closest('input,textarea,select,dialog')) return;
      if (e.key === ' ' || e.key === 'Enter') { if (!shown) { e.preventDefault(); reveal(); } else if (e.key === ' ') { e.preventDefault(); answer(3); } }
      else if (shown && '1234'.includes(e.key) && e.key) answer(+e.key);
    };
    addEventListener('keydown', key); cleanup = () => removeEventListener('keydown', key);
    const back = () => go('decks');
    cur = next(); show(h('div', { class: 'ak-top' }, h('div', { class: 'row' }, h('button', { class: 'btn ghost sm', type: 'button', onclick: back }, ico('up'), 'بازگشت'), h('h3', {}, q.deck.name)), counts), h('p'), stage, h('p'), rate); draw();
  }

  // ───── مرور کارت‌ها ─────
  async function browse() {
    let ds = []; try { ds = await api('GET', `${U}/decks?tz=${TZ()}`); } catch (e) { return show(errorState(e, browse)); }
    let q = '', did = '', off = 0, t = null; const SZ = 25, list = h('div'), info = h('span', { class: 'mut', 'aria-live': 'polite' });
    const prev = h('button', { class: 'btn sec sm', type: 'button', onclick: () => { off = Math.max(0, off - SZ); run(); } }, 'قبلی'), nx = h('button', { class: 'btn sec sm', type: 'button', onclick: () => { off += SZ; run(); } }, 'بعدی');
    const sel = h('select', { 'aria-label': 'فیلتر دسته', onchange: e => { did = e.target.value; off = 0; run(); } }, h('option', { value: '' }, 'همهٔ دسته‌ها'), ds.map(d => h('option', { value: d.id }, d.name)));
    const srch = h('div', { class: 'search' }, ico('search'), h('input', { type: 'search', 'aria-label': 'جست‌وجوی کارت', placeholder: 'جست‌وجو در روی/پشت/برچسب…', oninput: e => { clearTimeout(t); t = setTimeout(() => { q = e.target.value; off = 0; run(); }, 300); } }));
    const ST = ['جدید', 'یادگیری', 'مرور', 'یادگیری مجدد'], names = Object.fromEntries(ds.map(d => [d.id, d.name]));
    async function run() {
      try {
        const r = await api('GET', `${U}/cards?limit=${SZ}&offset=${off}&q=${encodeURIComponent(q)}${did ? '&deck_id=' + did : ''}`);
        info.textContent = `${fa(r.total)} کارت · صفحه ${fa(Math.floor(off / SZ) + 1)} از ${fa(Math.max(1, Math.ceil(r.total / SZ)))}`; prev.disabled = off === 0; nx.disabled = off + SZ >= r.total;
        list.replaceChildren(r.items.length ? h('div', { class: 'scroll' }, h('table', { 'aria-label': 'کارت‌ها' }, h('thead', {}, h('tr', {}, ['روی کارت', 'پشت کارت', 'دسته', 'وضعیت', ''].map(x => h('th', { scope: 'col' }, x)))),
          h('tbody', {}, r.items.map(c => h('tr', {}, h('td', { class: 'ak-clip', title: c.front }, c.kind === 'cloze' ? `✂ ${c.front}` : c.front), h('td', { class: 'ak-clip', title: c.back }, c.back), h('td', {}, names[c.deck_id] || ''),
            h('td', {}, badge(ST[c.state], c.state === 2 ? 'ok' : c.state === 0 ? 'pri' : 'warn')),
            h('td', {}, h('div', { class: 'row' }, h('button', { class: 'btn ghost sm icon', type: 'button', 'aria-label': 'ویرایش کارت', onclick: () => cardDialog(ds, c, run) }, ico('edit')),
              h('button', { class: 'btn ghost sm icon', type: 'button', 'aria-label': 'حذف کارت', onclick: guard(async () => { if (await confirmBox('حذف کارت', 'این کارت حذف شود؟', 'حذف')) { await api('DELETE', `${U}/cards/${c.id}`); toast('حذف شد'); run(); } }) }, ico('trash')))))))))
          : empty('inbox', q || did ? 'کارتی پیدا نشد' : 'هنوز کارتی ندارید'));
      } catch (e) { list.replaceChildren(errorState(e, run)); }
    }
    show(h('div', { class: 'card' }, h('div', { class: 'row' }, srch, sel), h('p'), list, h('div', { class: 'pager' }, info, h('div', { class: 'row' }, prev, nx)))); run();
  }

  // ───── آمار ─────
  async function stats() {
    await load(holder, () => api('GET', `${U}/stats?tz=${TZ()}`), s => {
      const max = Math.max(1, ...s.days.map(d => d.count)), kv = (l, v) => h('div', {}, h('div', { class: 'mut' }, l), h('div', { class: 'stat' }, v));
      return [h('div', { class: 'card' }, h('h3', {}, 'کارت‌ها'), h('p'), h('div', { class: 'kv' }, kv('کل', fa(s.total)), kv('جدید', fa(s.new)), kv('در حال یادگیری', fa(s.learning)), kv('جوان (کمتر از ۲۱ روز)', fa(s.young)), kv('بالغ', fa(s.mature)))),
        h('div', { class: 'card' }, h('h3', {}, 'مرورها'), h('p'), h('div', { class: 'kv' }, kv('امروز', fa(s.today)), kv('۳۰ روز اخیر', fa(s.reviews_30d)), kv('نرخ یادآوری ۳۰ روز', s.retention == null ? '—' : fa(s.retention) + '٪')),
          h('p'), h('div', { class: 'ak-days', role: 'img', 'aria-label': 'مرورهای ۷ روز اخیر: ' + s.days.map(d => fa(d.count)).join('، ') },
            s.days.map(d => h('div', { class: 'ak-day' }, h('span', { class: 'mut' }, fa(d.count)), h('i', { class: 'h' + (d.count ? Math.max(1, Math.round(d.count / max * 7)) : 0) }), h('span', { class: 'mut' }, new Date(d.date + 'T12:00:00').toLocaleDateString('fa-IR', { weekday: 'short' }))))))];
    });
  }

  const VIEW = { decks, browse, stats };
  box.replaceChildren(h('div', { class: 'head' }, h('h2', {}, 'کارت‌های حافظه'), seg), body);
  go('decks');
}
