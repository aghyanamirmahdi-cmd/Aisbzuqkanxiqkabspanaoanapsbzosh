// SMART SCREEN: غربالگری و اولویت‌بندی مقالات علمی (تصمیم نهایی با پژوهشگر است)
import { h, api, toast, guard, fa, ico, badge, field, openModal, confirmBox, empty, errorState, load, fmt } from '/static/common.js';

const U = '/api/m/smart-screen';
const CAT = { A: ['A · بسیار مرتبط', 'ok'], B: ['B · مرتبط', 'ok'], C: ['C · زمینه‌ای', ''], D: ['D · نیازمند بررسی', 'warn'], E: ['E · احتمالاً نامرتبط', 'bad'] };
const DEC = { include: 'ورود', exclude: 'خروج', maybe: 'شاید', uncertain: 'نامشخص', unscreened: 'غربالگری‌نشده' };
const JST = { queued: 'در صف', running: 'در حال اجرا', paused: 'متوقف', completed: 'کامل', failed: 'ناموفق', cancelled: 'لغوشده', model_unavailable: 'مدل در دسترس نیست' };
const FLAG = { low_confidence: 'اطمینان پایین', incomplete_metadata: 'متادیتای ناقص', signal_disagreement: 'اختلاف سیگنال‌ها', ambiguous_exclusion: 'معیار خروج مبهم',
  insufficient_information: 'اطلاعات ناکافی', missing_abstract: 'بدون چکیده', borderline: 'مرزی' };
const REASON = { wrong_population: 'جمعیت نامناسب', wrong_exposure_intervention: 'مداخله/مواجهه نامناسب', wrong_outcome: 'پیامد نامناسب', wrong_study_design: 'طراحی نامناسب',
  wrong_publication_type: 'نوع انتشار نامناسب', outside_date_range: 'خارج از بازه سال', animal_only: 'فقط حیوانی', no_abstract_or_insufficient_information: 'اطلاعات ناکافی',
  duplicate: 'تکراری', wrong_language: 'زبان نامناسب', other: 'سایر' };
const CONF_NOTE = 'اطمینان تخمینی: شاخصی اکتشافی و کالیبره‌نشده است؛ احتمال آماری صحت تصمیم نیست.';
const num = (v, d = 1) => v == null ? '—' : fa(+(+v).toFixed(d));
const ltr = t => h('span', { dir: 'ltr', class: 'ss-ltr' }, t || '—');
const catBadge = c => c ? badge(CAT[c][0], CAT[c][1]) : badge('—');
const decBadge = d => badge(DEC[d] || '—', d === 'include' ? 'ok' : d === 'exclude' ? 'bad' : d ? 'warn' : '');
const btn = (label, fn, cls = 'btn sec sm', icon) => h('button', { class: cls, type: 'button', onclick: guard(fn) }, icon ? ico(icon) : null, label);

async function download(url, name) {
  const r = await fetch(url, { credentials: 'same-origin' });
  if (!r.ok) throw new Error('دریافت فایل ناموفق بود');
  const a = h('a', { href: URL.createObjectURL(await r.blob()), download: name });
  document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 4000);
}

export async function mount(box, ctx = {}) {
  box.classList.add('ss');
  const timers = new Set();
  ctx.onLeave?.(() => { timers.forEach(clearInterval); timers.clear(); });
  const poll = (fn, ms = 3000) => { const t = setInterval(fn, ms); timers.add(t); return () => { clearInterval(t); timers.delete(t); }; };
  let cfg = null;
  const root = h('div', { class: 'stack' });
  box.replaceChildren(root);
  try { cfg = await api('GET', `${U}/config`); } catch (e) { root.replaceChildren(errorState(e, () => mount(box, ctx))); return; }

  // ───────── فهرست پروژه‌ها ─────────
  async function projects() {
    timers.forEach(clearInterval); timers.clear();
    const body = h('div');
    root.replaceChildren(
      h('div', { class: 'head' }, h('div', {}, h('h2', {}, 'SMART SCREEN'), h('p', { class: 'mut', dir: 'ltr' }, 'AI-Powered Scientific Literature Screening & Ranking')),
        h('button', { class: 'btn', type: 'button', onclick: newProject }, ico('plus'), 'پروژهٔ جدید')),
      h('div', { class: 'card flat ss-note' }, ico('shield'), 'این ابزار پیشنهاددهندهٔ اولویت‌بندی است و جایگزین ارزیابی انسانی نیست. هیچ مقاله‌ای به‌صورت خودکار و غیرقابل‌بازگشت حذف نمی‌شود.'), body);
    await load(body, () => api('GET', `${U}/projects`), list => list.length ? h('div', { class: 'ss-grid' }, list.map(p => h('article', { class: 'card ss-proj' },
      h('h3', {}, p.title), h('p', { class: 'mut' }, p.description || '—'),
      h('div', { class: 'row wrap' }, badge(fa(p.article_count) + ' مقاله'), p.last_job ? badge(JST[p.last_job.status] || p.last_job.status, p.last_job.status === 'completed' ? 'ok' : '') : badge('بدون پردازش'),
        p.protocol_approved ? badge('پروتکل تأییدشده', 'ok') : badge('پروتکل تأییدنشده', 'warn')),
      h('p', { class: 'mut' }, 'به‌روزرسانی: ' + fmt(p.updated_at)),
      h('div', { class: 'row' }, h('button', { class: 'btn', type: 'button', onclick: () => project(p.id) }, 'باز کردن'),
        h('button', { class: 'btn ghost sm icon', type: 'button', 'aria-label': 'حذف ' + p.title, onclick: guard(async () => {
          if (await confirmBox('حذف پروژه', `پروژهٔ «${p.title}» با همهٔ مقالات، فایل‌ها و تصمیم‌ها برای همیشه حذف شود؟`, 'حذف')) { await api('DELETE', `${U}/projects/${p.id}`); toast('پروژه حذف شد'); projects(); } }) }, ico('trash')))))) :
      empty('box', 'هنوز پروژه‌ای ندارید', 'یک پروژهٔ پژوهشی بسازید، پروتکل را تعریف و فایل‌های PubMed را وارد کنید.'));
  }

  function newProject() {
    const t = h('input', { maxlength: 200 }), d = h('textarea', { rows: 3, maxlength: 4000 }), ft = field('عنوان پروژه', t), fd = field('توضیح (اختیاری)', d);
    const m = openModal('پروژهٔ جدید', ft, fd, h('div', { class: 'row end' }, h('button', { class: 'btn', type: 'button', onclick: guard(async () => {
      if (!ft.setError(t.value.trim() ? '' : 'عنوان لازم است')) return;
      const p = await api('POST', `${U}/projects`, { title: t.value.trim(), description: d.value.trim() }); m.close(); project(p.id, 'protocol'); }) }, 'ساخت پروژه')));
    t.focus();
  }

  // ───────── صفحهٔ پروژه ─────────
  async function project(pid, tab = 'overview') {
    timers.forEach(clearInterval); timers.clear();
    let P;
    try { P = await api('GET', `${U}/projects/${pid}`); } catch (e) { root.replaceChildren(errorState(e, () => project(pid, tab))); return; }
    const tabs = [['overview', 'پردازش و خلاصه'], ['protocol', 'پروتکل'], ['import', 'ورود فایل'], ['results', 'نتایج'], ['review', 'صف بازبینی'], ['dups', 'تکراری‌ها'], ['export', 'خروجی و PRISMA'], ['settings', 'تنظیمات']];
    const holder = h('div'), seg = h('div', { class: 'seg ss-seg', role: 'group', 'aria-label': 'بخش‌های پروژه' });
    const go = t => { timers.forEach(clearInterval); timers.clear(); tab = t; draw(); VIEW[t](); };
    const draw = () => seg.replaceChildren(...tabs.map(([k, l]) => h('button', { type: 'button', 'aria-pressed': k === tab, onclick: () => go(k) }, l)));
    root.replaceChildren(h('div', { class: 'head' }, h('div', {}, h('h2', {}, P.title), h('p', { class: 'mut' }, P.description || '')),
      h('button', { class: 'btn sec', type: 'button', onclick: projects }, 'همهٔ پروژه‌ها')), seg, holder);
    const show = (...n) => holder.replaceChildren(...n.flat());
    const VIEW = {
      overview: () => overview(P, holder, () => project(pid, 'overview')),
      protocol: () => protocolView(P, holder, () => project(pid, 'protocol')),
      import: () => importView(P, holder, go),
      results: () => resultsView(P, holder, { queue: false }),
      review: () => resultsView(P, holder, { queue: true }),
      dups: () => dupsView(P, holder),
      export: () => exportView(P, holder),
      settings: () => settingsView(P, holder, () => project(pid, 'settings')),
    };
    draw(); VIEW[tab]();
  }

  // ───────── خلاصه و پردازش ─────────
  async function overview(P, holder, reload) {
    const jobBox = h('div'), statBox = h('div'), wkBox = h('div');
    holder.replaceChildren(h('div', { class: 'stack' }, jobBox, wkBox, statBox));
    let lastStatus = null;
    async function tick() {
      let jobs, st, wk;
      try { [jobs, st, wk] = await Promise.all([api('GET', `${U}/projects/${P.id}/jobs`), api('GET', `${U}/projects/${P.id}/statistics`), api('GET', `${U}/worker-status`)]); } catch (e) { return; }
      const j = jobs[0], active = j && ['queued', 'running'].includes(j.status);
      if (!jobBox.isConnected) return;
      jobBox.replaceChildren(jobCard(j, P, tick, wk));
      wkBox.replaceChildren(workerCard(wk));
      statBox.replaceChildren(statsCard(st));
      if (lastStatus && lastStatus !== j?.status && j?.status === 'completed') toast('غربالگری کامل شد');
      lastStatus = j?.status;
    }
    await tick(); poll(tick, 3000);
  }

  function jobCard(j, P, refresh, wk) {
    const start = backend => guard(async () => { const r = await api('POST', `${U}/projects/${P.id}/jobs/screen`, { backend }); if (r.message) toast(r.message); await refresh(); });
    const be = P.settings.model_backend;
    const startRow = h('div', { class: 'row wrap' }, h('button', { class: 'btn', type: 'button', onclick: start(be) }, ico('refresh'), 'شروع غربالگری (' + be + ')'),
      be !== 'lexical_only' ? h('button', { class: 'btn sec', type: 'button', onclick: start('lexical_only') }, 'غربالگری واژگانی (بدون مدل)') : null);
    if (!j) return h('div', { class: 'card' }, h('h3', {}, 'غربالگری'), h('p', { class: 'mut' }, 'پس از ورود فایل‌ها و تأیید پروتکل، غربالگری را شروع کنید. پردازش در پس‌زمینه (worker) انجام می‌شود.'), startRow);
    const act = ['queued', 'running', 'paused', 'model_unavailable'].includes(j.status);
    const ctl = a => guard(async () => { await api('POST', `${U}/jobs/${j.id}/${a}`); await refresh(); });
    const ri = j.run_info || {};
    return h('div', { class: 'card' }, h('div', { class: 'row between' }, h('h3', {}, (j.job_type === 'import' ? 'ورود فایل' : 'غربالگری') + ' #' + fa(j.id)), badge(JST[j.status] || j.status, j.status === 'completed' ? 'ok' : ['failed', 'model_unavailable'].includes(j.status) ? 'bad' : '')),
      h('div', { class: 'ss-prog', role: 'progressbar', 'aria-valuenow': Math.round(j.progress_percent), 'aria-valuemin': 0, 'aria-valuemax': 100 }, h('div', { style: `width:${j.progress_percent}%` })),
      h('p', {}, `${fa(j.progress_done)} از ${fa(j.progress_total)} (${num(j.progress_percent)}٪) · مرحله: ${j.current_stage}` + (j.progress_failed ? ` · ${fa(j.progress_failed)} رکورد ناموفق` : '')),
      j.error_summary ? h('p', { class: 'ferr', role: 'alert' }, j.error_summary) : null,
      j.status === 'queued' && !(j.backend === 'lexical_only' || j.job_type === 'import' ? wk.any_online : wk.model_worker_online) ? h('p', { class: 'ss-warn' }, 'هیچ worker مناسب متصل نیست؛ job در صف می‌ماند و درخواست HTTP معطل نمی‌شود.') : null,
      h('p', { class: 'mut' }, `روش: ${ri.method || j.backend || '—'}` + (ri.model_id ? ` · مدل: ${ri.model_id} (${ri.model_version || 'نسخه نامشخص'})` : '') + (ri.method === 'lexical_fallback' ? ' · ⚠ جایگزین واژگانی؛ اجرای مدل AI نبوده است' : '') + ` · آخرین heartbeat: ${fmt(j.heartbeat_at)}`),
      h('div', { class: 'row wrap' }, j.status === 'running' || j.status === 'queued' ? btn('توقف', ctl('pause'), 'btn sec sm') : null,
        ['paused', 'model_unavailable', 'failed'].includes(j.status) ? btn('ادامه / تلاش مجدد', ctl('resume'), 'btn sm') : null,
        act || j.status === 'failed' ? btn('لغو', ctl('cancel'), 'btn ghost sm') : null,
        !act ? startRow : null));
  }

  const workerCard = wk => h('div', { class: 'card flat' }, h('h3', {}, 'وضعیت worker'),
    wk.workers.length ? h('div', { class: 'stack' }, wk.workers.slice(0, 4).map(w => h('div', { class: 'row wrap' }, badge(w.online ? 'متصل' : 'قطع', w.online ? 'ok' : 'bad'),
      badge(w.mode === 'embedded' ? 'جاسازی‌شده (بدون مدل)' : 'مستقل'), w.backend ? ltr(w.backend) : null, w.model_loaded ? badge('مدل بارگذاری‌شده', 'ok') : null,
      h('span', { class: 'mut' }, 'آخرین heartbeat: ' + fmt(w.last_heartbeat)), w.last_error ? h('span', { class: 'ferr' }, w.last_error) : null))) :
      h('p', { class: 'mut' }, 'هنوز هیچ worker ثبت نشده است. برای مدل E5 باید worker مستقل اجرا شود (راهنما در README).'));

  function statsCard(s) {
    const cats = ['A', 'B', 'C', 'D', 'E'];
    return h('div', { class: 'card' }, h('h3', {}, 'خلاصهٔ نتایج'),
      h('div', { class: 'ss-kpis' }, [['کل مقالات', s.total], ['دارای چکیده', s.with_abstract], ['نیازمند بازبینی', s.needs_review], ['بازبینی‌شده توسط انسان', s.human_reviewed], ['احتمال تکراری', s.possible_duplicates]]
        .map(([l, v]) => h('div', {}, h('div', { class: 'stat' }, fa(v)), h('div', { class: 'mut' }, l)))),
      h('div', { class: 'row wrap' }, cats.map(c => h('span', { class: 'ss-cat' }, catBadge(c), ' ' + fa(s.by_category[c] || 0))), s.by_category['-'] ? badge('غربالگری‌نشده ' + fa(s.by_category['-'])) : null),
      h('p', { class: 'mut ss-small' }, CONF_NOTE));
  }

  // ───────── پروتکل ─────────
  async function protocolView(P, holder, reload) {
    await load(holder, () => api('GET', `${U}/projects/${P.id}/protocol`), r => {
      const p = r.protocol, F = {};
      const ta = (k, label, hint, rows = 2) => { F[k] = h('textarea', { rows, maxlength: 2000, dir: 'auto' }); F[k].value = p[k] || ''; return field(label, F[k], hint); };
      const lst = (k, label, hint) => { F[k] = h('textarea', { rows: 4, dir: 'auto' }); F[k].value = (p[k] || []).join('\n'); return field(label, F[k], hint); };
      F.framework = h('select', {}, ['PICO', 'PECO', 'PICOS', 'SPIDER', 'CUSTOM'].map(x => h('option', { value: x, selected: x === p.framework }, x === 'CUSTOM' ? 'سفارشی' : x)));
      F.species = h('select', {}, [['any', 'همه'], ['human', 'فقط انسان'], ['animal', 'فقط حیوان']].map(([v, l]) => h('option', { value: v, selected: v === p.species }, l)));
      F.from = h('input', { type: 'number', min: 1500, max: 2200, dir: 'ltr', value: p.publication_year_range.from ?? '' });
      F.to = h('input', { type: 'number', min: 1500, max: 2200, dir: 'ltr', value: p.publication_year_range.to ?? '' });
      F.lang = h('input', { dir: 'ltr', placeholder: 'eng, fre', value: (p.language_criteria || []).join(', ') });
      const collect = () => ({ framework: F.framework.value, research_question: F.research_question.value, research_objective: F.research_objective.value, population: F.population.value,
        exposure_intervention: F.exposure_intervention.value, comparator: F.comparator.value, outcomes: F.outcomes.value, context: F.context.value, additional_notes: F.additional_notes.value,
        study_designs: F.study_designs.value.split('\n').map(x => x.trim()).filter(Boolean), inclusion_criteria: F.inclusion_criteria.value.split('\n').map(x => x.trim()).filter(Boolean),
        exclusion_criteria: F.exclusion_criteria.value.split('\n').map(x => x.trim()).filter(Boolean), species: F.species.value,
        language_criteria: F.lang.value.split(/[,\s]+/).filter(Boolean), publication_year_range: { from: F.from.value || null, to: F.to.value || null } });
      const save = approve => guard(async () => { const x = await api('PUT', `${U}/projects/${P.id}/protocol`, { protocol: collect(), approve });
        toast(approve ? `پروتکل نسخهٔ ${fa(x.version)} تأیید شد` : `پیش‌نویس نسخهٔ ${fa(x.version)} ذخیره شد`); reload(); });
      return [h('div', { class: 'card' },
        h('p', { class: 'mut' }, `نسخهٔ فعلی: ${r.version ? fa(r.version) : 'ندارد'} · ${r.approved_at ? 'تأیید‌شده در ' + fmt(r.approved_at) : 'تأییدنشده'}`),
        h('div', { class: 'ss-note card flat' }, ico('alert'), 'مفاهیم را با «;» یا خط جدید جدا کنید و مترادف‌ها را با «|» (مثلاً: type 2 diabetes | T2DM). غربالگری فقط پس از تأیید شما اجرا می‌شود و هیچ معیاری بی‌صدا تغییر نمی‌کند.'),
        h('div', { class: 'grid two' }, field('چارچوب', F.framework), field('گونه', F.species)),
        ta('research_question', 'سؤال پژوهش', null, 3), ta('research_objective', 'هدف'),
        h('div', { class: 'grid two' }, ta('population', 'جمعیت / نمونه (P)'), ta('exposure_intervention', 'مداخله / مواجهه (I/E)'), ta('comparator', 'مقایسه (C)'), ta('outcomes', 'پیامدها (O)')),
        ta('context', 'زمینه / بافت'),
        lst('study_designs', 'نوع مطالعه (هر خط یکی؛ مثل randomized controlled trial)'),
        lst('inclusion_criteria', 'معیارهای ورود (هر خط یکی)'), lst('exclusion_criteria', 'معیارهای خروج (هر خط یکی)'),
        h('div', { class: 'grid two' }, field('سال از', F.from), field('سال تا', F.to)), field('زبان‌ها (کد سه‌حرفی PubMed)', F.lang),
        ta('additional_notes', 'یادداشت', null, 2),
        h('div', { class: 'row wrap' }, h('button', { class: 'btn sec', type: 'button', onclick: save(false) }, 'ذخیرهٔ پیش‌نویس'), h('button', { class: 'btn', type: 'button', onclick: save(true) }, ico('check'), 'تأیید نهایی پروتکل')))];
    });
  }

  // ───────── ورود فایل ─────────
  async function importView(P, holder, go) {
    const list = h('div'), drop = h('div', { class: 'ss-drop', tabindex: 0, role: 'button', 'aria-label': 'انتخاب یا رها کردن فایل' },
      ico('dl'), h('p', {}, 'فایل‌ها را اینجا رها کنید یا برای انتخاب کلیک کنید'),
      h('p', { class: 'mut' }, `فرمت‌ها: NBIB, XML (PubMed), RIS, CSV, BibTeX, JSON, TXT · حداکثر ${fa(cfg.max_file_mb)} مگابایت برای هر فایل · حداکثر ${fa(cfg.max_import_records)} رکورد برای هر پروژه`));
    const inp = h('input', { type: 'file', multiple: true, accept: '.nbib,.xml,.ris,.csv,.bib,.json,.txt', hidden: true });
    const up = async files => { for (const f of files) { if (f.size > cfg.max_file_mb * 1048576) { toast(`${f.name}: حجم بیش از حد مجاز`, true); continue; }
      const fd = new FormData(); fd.append('file', f);
      try { const r = await api('POST', `${U}/projects/${P.id}/imports`, fd, true); toast(`${f.name} در صف پردازش قرار گرفت`); if (r.message) toast(r.message); } catch (e) { toast(`${f.name}: ${e.message}`, true); } }
      refresh(); };
    drop.onclick = () => inp.click(); drop.onkeydown = e => (e.key === 'Enter' || e.key === ' ') && (e.preventDefault(), inp.click());
    inp.onchange = () => up([...inp.files]);
    drop.ondragover = e => { e.preventDefault(); drop.classList.add('over'); }; drop.ondragleave = () => drop.classList.remove('over');
    drop.ondrop = e => { e.preventDefault(); drop.classList.remove('over'); up([...e.dataTransfer.files]); };
    holder.replaceChildren(h('div', { class: 'stack' }, drop, inp, list));
    async function refresh() {
      let rows; try { rows = await api('GET', `${U}/projects/${P.id}/imports`); } catch (e) { return; }
      if (!list.isConnected) return;
      list.replaceChildren(rows.length ? h('div', { class: 'stack' }, rows.map(i => h('div', { class: 'card' }, h('div', { class: 'row between' }, h('strong', { dir: 'auto' }, i.filename), badge(({ queued: 'در صف', processing: 'در حال پردازش', completed: 'کامل', failed: 'ناموفق', cancelled: 'لغوشده' })[i.status] || i.status, i.status === 'completed' ? 'ok' : i.status === 'failed' ? 'bad' : '')),
        h('p', { class: 'mut' }, `فرمت ${i.format || '—'} · کل ${fa(i.total_records)} · واردشده ${fa(i.imported_records)} · تکراری قطعی ${fa(i.duplicate_records)} · احتمال تکراری ${fa(i.possible_duplicate_records)} · ناموفق ${fa(i.failed_records)}`),
        i.warnings.length ? h('p', { class: 'ss-warn' }, 'هشدار: ' + i.warnings.join('، ')) : null,
        i.error_summary.length ? h('details', {}, h('summary', {}, `خطاها (${fa(i.error_summary.length)})`), h('ul', {}, i.error_summary.slice(0, 20).map(e => h('li', {}, `رکورد ${e.index >= 0 ? fa(e.index + 1) : ''}: ${e.message}`)))) : null,
        i.preview.length ? h('details', {}, h('summary', {}, 'پیش‌نمایش چند رکورد اول'), h('ul', {}, i.preview.map(r => h('li', { dir: 'auto' }, `${r.title || '(بدون عنوان)'} — ${(r.authors || []).join('; ')} ${r.year || ''}${r.has_abstract ? '' : ' [بدون چکیده]'}`)))) : null,
        i.status === 'failed' ? btn('تلاش مجدد', async () => { const j = (await api('GET', `${U}/imports/${i.id}`)).job; if (j) await api('POST', `${U}/jobs/${j.id}/resume`); refresh(); }) : null))) : empty('file', 'هنوز فایلی وارد نشده است'));
      if (rows.every(i => ['completed', 'failed', 'cancelled'].includes(i.status))) { /* polling ادامه دارد اما سبک است */ }
    }
    await refresh(); poll(refresh, 3000);
  }

  // ───────── نتایج و صف بازبینی ─────────
  function resultsView(P, holder, { queue }) {
    const S = { page: 1, q: '', category: '', decision: '', sort: 'relevance', order: 'desc', kind: 'all', has_abstract: '' };
    const sel = new Set(); const tbl = h('div');
    const qi = h('input', { type: 'search', placeholder: 'جست‌وجو در عنوان/DOI/PMID/ژورنال', 'aria-label': 'جست‌وجو', oninput: e => { clearTimeout(qi._t); qi._t = setTimeout(() => { S.q = e.target.value.trim(); S.page = 1; fetchRows(); }, 350); } });
    const mk = (opts, key) => h('select', { 'aria-label': key, onchange: e => { S[key] = e.target.value; S.page = 1; fetchRows(); } }, opts.map(([v, l]) => h('option', { value: v }, l)));
    const filters = h('div', { class: 'row wrap ss-filters' }, qi,
      queue ? mk([['all', 'همهٔ موارد بازبینی'], ['uncertain', 'دستهٔ D'], ['low_confidence', 'اطمینان پایین'], ['incomplete_metadata', 'متادیتای ناقص'], ['disagreement', 'اختلاف سیگنال'], ['ambiguous_exclusion', 'معیار خروج مبهم']], 'kind') :
        mk([['', 'همهٔ دسته‌ها'], ['A', 'A'], ['B', 'B'], ['C', 'C'], ['D', 'D'], ['E', 'E']], 'category'),
      queue ? null : mk([['', 'همهٔ تصمیم‌ها'], ['include', 'ورود'], ['maybe', 'شاید'], ['uncertain', 'نامشخص'], ['exclude', 'خروج'], ['unscreened', 'غربالگری‌نشده']], 'decision'),
      queue ? null : mk([['', 'چکیده: همه'], ['true', 'دارای چکیده'], ['false', 'بدون چکیده']], 'has_abstract'),
      mk([['relevance', 'مرتب‌سازی: ارتباط'], ['confidence', 'اطمینان'], ['year', 'سال'], ['title', 'عنوان'], ['id', 'ترتیب ورود']], 'sort'),
      mk([['desc', 'نزولی'], ['asc', 'صعودی']], 'order'));
    const bulk = h('div', { class: 'row wrap', hidden: true });
    holder.replaceChildren(h('div', { class: 'card' }, queue ? h('p', { class: 'mut' }, 'مواردی که سامانه از تصمیم خود مطمئن نیست و هنوز توسط شما بازبینی نشده‌اند.') : null, filters, bulk, tbl));
    const drawBulk = () => { bulk.hidden = !sel.size; bulk.replaceChildren(h('span', {}, fa(sel.size) + ' مورد انتخاب شد'),
      ...['include', 'maybe', 'exclude'].map(d => btn('ثبت «' + DEC[d] + '»', async () => bulkSet(d), 'btn sec sm')), btn('لغو انتخاب', async () => { sel.clear(); drawBulk(); fetchRows(); }, 'btn ghost sm')); };
    async function bulkSet(d) {
      const reason = prompt(`دلیل ثبت «${DEC[d]}» برای ${sel.size} مقاله (الزامی):`); if (!reason || !reason.trim()) return;
      if (!await confirmBox('تأیید ثبت گروهی', `تصمیم «${DEC[d]}» برای ${fa(sel.size)} مقاله ثبت شود؟ همهٔ تغییرات در تاریخچه می‌ماند و رکوردی حذف نمی‌شود.`, 'ثبت', false)) return;
      await api('POST', `${U}/projects/${P.id}/articles/bulk-decision`, { article_ids: [...sel], decision: d, reason: reason.trim(), reason_code: d === 'exclude' ? 'other' : null });
      sel.clear(); drawBulk(); toast('ثبت شد'); fetchRows();
    }
    async function fetchRows() {
      const ps = new URLSearchParams({ page: S.page, page_size: 25, sort: S.sort, order: S.order });
      if (S.q) ps.set('q', S.q);
      if (queue) { ps.set('kind', S.kind); } else { for (const k of ['category', 'decision', 'has_abstract']) if (S[k]) ps.set(k, S[k]); }
      tbl.setAttribute('aria-busy', 'true');
      try {
        const r = await api('GET', `${U}/projects/${P.id}/${queue ? 'review-queue' : 'articles'}?${ps}`);
        tbl.replaceChildren(r.items.length ? h('div', {}, h('div', { class: 'scroll' }, h('table', { 'aria-label': 'مقالات' }, h('thead', {}, h('tr', {}, ['', 'عنوان', 'سال', 'ژورنال', 'DOI / PMID', 'ارتباط', 'اطمینان تخمینی', 'دسته', 'تصمیم', 'چکیده'].map(x => h('th', { scope: 'col' }, x)))),
          h('tbody', {}, r.items.map(a => h('tr', {}, h('td', {}, h('input', { type: 'checkbox', 'aria-label': 'انتخاب', checked: sel.has(a.id), onchange: e => { e.target.checked ? sel.add(a.id) : sel.delete(a.id); drawBulk(); } })),
            h('td', { class: 'ss-title' }, h('a', { href: '#', dir: 'auto', onclick: e => { e.preventDefault(); articleDialog(a.id, fetchRows); } }, a.title || '(بدون عنوان)'), a.dup_status === 'possible' ? badge('احتمال تکراری', 'warn') : null),
            h('td', {}, a.publication_year ? fa(a.publication_year).replace(/٬/g, '') : '—'), h('td', { dir: 'auto' }, a.journal || '—'), h('td', {}, ltr(a.doi), h('br'), ltr(a.pmid)),
            h('td', {}, num(a.relevance_score, 0)), h('td', { title: CONF_NOTE }, a.confidence_estimate == null ? '—' : num(a.confidence_estimate * 100, 0) + '٪'),
            h('td', {}, catBadge(a.category)), h('td', {}, decBadge(a.final_decision), a.human_decision ? badge('انسانی', 'ok') : null), h('td', {}, a.has_abstract ? '✓' : '—')))))),
          h('div', { class: 'pager' }, h('span', { class: 'mut' }, `${fa(r.total)} مورد · صفحه ${fa(r.page)} از ${fa(Math.max(1, Math.ceil(r.total / r.page_size)))}`),
            h('div', { class: 'row' }, h('button', { class: 'btn sec sm', type: 'button', disabled: S.page <= 1, onclick: () => { S.page--; fetchRows(); } }, 'قبلی'),
              h('button', { class: 'btn sec sm', type: 'button', disabled: S.page * r.page_size >= r.total, onclick: () => { S.page++; fetchRows(); } }, 'بعدی')))) :
          empty('inbox', queue ? 'موردی برای بازبینی نیست' : 'مقاله‌ای یافت نشد'));
      } catch (e) { tbl.replaceChildren(errorState(e, fetchRows)); } finally { tbl.removeAttribute('aria-busy'); }
    }
    fetchRows();
  }

  // ───────── جزئیات مقاله ─────────
  async function articleDialog(id, onChange) {
    const m = openModal('جزئیات مقاله', h('div', { class: 'sk line' }));
    m.el.classList.add('ss-modal');
    const render = async () => {
      let a; try { a = await api('GET', `${U}/articles/${id}`); } catch (e) { m.set(errorState(e, render)); return; }
      const cur = a.decisions.find(d => d.is_current) || a.decisions[0], ev = cur?.evidence || {};
      const comp = ev.components || {}, CL = { semantic: 'شباهت معنایی', title_keyword: 'عنوان/کلیدواژه', population: 'جمعیت', intervention: 'مداخله/مواجهه', outcome: 'پیامد', design: 'نوع مطالعه', criteria: 'معیارهای ورود' };
      const crit = (ev.evidence?.criteria || { inclusion: [], exclusion: [] });
      const drow = (l, v) => h('div', {}, h('dt', {}, l), h('dd', {}, v));
      const sec = (t, ...c) => h('section', { class: 'ss-sec' }, h('h4', {}, t), ...c);
      const dsel = h('select', {}, [['include', 'ورود'], ['maybe', 'شاید'], ['uncertain', 'نامشخص'], ['exclude', 'خروج']].map(([v, l]) => h('option', { value: v, selected: v === a.final_decision }, l)));
      const rsel = h('select', {}, [['', '— دلیل ساختاریافته (برای خروج) —'], ...Object.entries(REASON)].map(([v, l]) => h('option', { value: v }, l)));
      const why = h('input', { maxlength: 300, placeholder: 'دلیل (الزامی)' }), notes = h('textarea', { rows: 2, maxlength: 4000, placeholder: 'یادداشت' });
      const setDec = d => guard(async () => { if (!why.value.trim() && d !== null) { toast('ثبت دلیل الزامی است', true); return; }
        await api('PATCH', `${U}/articles/${id}/decision`, { decision: d, reason: why.value.trim() || 'بازگشت به پیشنهاد AI', reason_code: d === 'exclude' ? (rsel.value || 'other') : null, notes: notes.value });
        toast('تصمیم ثبت شد'); onChange?.(); render(); });
      m.set(h('div', { class: 'stack' },
        h('h3', { dir: 'auto' }, a.title || '(بدون عنوان)'),
        h('div', { class: 'row wrap' }, catBadge(a.category), decBadge(a.final_decision), a.human_decision ? badge('تصمیم انسانی', 'ok') : badge('پیشنهاد AI'), ...a.review_flags.map(f => badge(FLAG[f] || f, 'warn'))),
        h('dl', { class: 'ss-dl' }, drow('نویسندگان', h('span', { dir: 'auto' }, (a.authors || []).join('؛ ') || '—')), drow('ژورنال', h('span', { dir: 'auto' }, `${a.journal || '—'} ${a.publication_year || ''} ${a.volume ? 'جلد ' + a.volume : ''} ${a.pages || ''}`)),
          drow('DOI', a.links.doi ? h('a', { href: a.links.doi, target: '_blank', rel: 'noopener noreferrer', dir: 'ltr' }, a.doi) : '—'), drow('PMID', a.links.pubmed ? h('a', { href: a.links.pubmed, target: '_blank', rel: 'noopener noreferrer', dir: 'ltr' }, a.pmid) : '—'),
          drow('نوع انتشار', (a.publication_type || []).join('؛') || '—'), drow('کلیدواژه‌ها', h('span', { dir: 'auto' }, (a.keywords || []).join('؛') || '—')), drow('منابع', (a.sources || []).map(s => s.filename).filter(Boolean).join('، ') || '—')),
        sec('چکیده', a.abstract ? h('p', { class: 'ss-abs', dir: 'auto' }, a.abstract) : h('p', { class: 'ss-warn' }, 'چکیده موجود نیست (این به‌معنی نامعتبر بودن رکورد نیست).')),
        cur ? sec('امتیاز و دلیل', h('div', { class: 'ss-kpis' }, [['امتیاز ارتباط (۰–۱۰۰)', num(cur.relevance_score, 0)], ['اطمینان تخمینی', cur.confidence_score_estimate == null ? '—' : num(cur.confidence_score_estimate * 100, 0) + '٪'],
          ['شباهت معنایی (cosine خام)', num(cur.semantic_similarity_score, 3)], ['امتیاز واژگانی', num(cur.lexical_score, 0)], ['تطبیق معیارها', num(cur.criteria_match_score, 0)]].map(([l, v]) => h('div', {}, h('div', { class: 'stat' }, v), h('div', { class: 'mut' }, l)))),
          h('p', { class: 'mut ss-small' }, CONF_NOTE + ' امتیاز ارتباط به‌معنی کیفیت علمی مطالعه نیست.'),
          h('p', {}, a.rationale || cur.rationale), a.reason_code ? h('p', {}, 'کد دلیل: ', badge(REASON[a.reason_code] || a.reason_code)) : null,
          h('p', { class: 'mut ss-small', dir: 'ltr' }, `method=${cur.method} · model=${cur.model_id || '—'} · version=${cur.model_version || '—'} · algorithm=${cur.algorithm_version} · protocol v${cur.protocol_version}`),
          cur.missing_fields?.length ? h('p', { class: 'ss-warn' }, 'اطلاعات ناموجود: ' + cur.missing_fields.join('، ')) : null,
          h('h5', {}, 'مؤلفه‌های امتیاز (نبود داده = نادیده، نه صفر)'), h('ul', {}, Object.entries(CL).map(([k, l]) => h('li', {}, `${l}: ` + (comp[k] == null ? 'غیرقابل‌ارزیابی' : num(comp[k] * 100, 0) + '٪')))),
          ev.evidence?.design ? h('p', {}, `نوع مطالعه (تشخیص از متن): ${ev.evidence.design.design} · اطمینان ${num(ev.evidence.design.confidence * 100, 0)}٪ · منبع: ${ev.evidence.design.source || '—'}`) : null,
          h('h5', {}, 'شواهد مفاهیم پروتکل'), h('ul', {}, Object.entries(ev.evidence?.concepts || {}).filter(([k]) => k !== 'title_keyword').flatMap(([k, ms]) => ms.map(x => h('li', { dir: 'auto' }, `${k} · «${x.concept}»: ` + (x.source ? `${x.source} — ${x.evidence_text}` : 'یافت نشد'))))),
          h('h5', {}, 'معیارهای ورود/خروج'), h('ul', {}, [...crit.inclusion.map(c => ['ورود', c]), ...crit.exclusion.map(c => ['خروج', c])].map(([t, c]) => h('li', { dir: 'auto' },
            `[${t}] ${c.criterion} — تطبیق واژگانی ${c.lexical_fraction == null ? '—' : num(c.lexical_fraction * 100, 0) + '٪'}` + (c.evidence_text ? ` · شاهد (${c.source}): ${c.evidence_text}` : ''))))) : sec('غربالگری', h('p', { class: 'mut' }, 'این مقاله هنوز غربالگری نشده است.')),
        sec('اطلاعات استخراج‌شده از چکیده (با شاهد؛ ناموجود = not reported)', h('ul', {}, Object.entries(a.abstract_extraction || {}).map(([k, v]) => h('li', { dir: 'auto' }, `${k}: ` + (v.status === 'found' ? `${typeof v.value === 'object' ? (v.value || []).join('، ') : v.value} ← «${v.evidence_text}»` : v.status))))),
        sec('تصمیم انسانی', h('div', { class: 'grid two' }, field('تصمیم جدید', dsel), field('کد دلیل خروج', rsel)), field('دلیل', why), field('یادداشت', notes),
          h('div', { class: 'row wrap' }, h('button', { class: 'btn', type: 'button', onclick: guard(async (e) => setDec(dsel.value)(e)) }, 'ثبت تصمیم'), a.human_decision ? btn('بازگشت به پیشنهاد AI', async (e) => setDec(null)(e), 'btn sec sm') : null)),
        sec('تاریخچه', a.review_actions.length ? h('ul', {}, a.review_actions.map(r => h('li', {}, `${fmt(r.created_at)} · ${DEC[r.previous_decision] || '—'} ← ${DEC[r.new_decision] || 'بازگشت به AI'} · ${r.reason}${r.notes ? ' — ' + r.notes : ''}`))) : h('p', { class: 'mut' }, 'تغییر انسانی ثبت نشده است.'),
          a.decisions.length > 1 ? h('p', { class: 'mut' }, `${fa(a.decisions.length)} اجرای غربالگری ثبت شده است.`) : null)));
    };
    render();
  }

  // ───────── تکراری‌ها ─────────
  async function dupsView(P, holder) {
    const body = h('div'); holder.replaceChildren(body);
    const run = () => load(body, () => api('GET', `${U}/projects/${P.id}/duplicates?page_size=50`), r => r.items.length ? r.items.map(a => h('div', { class: 'card' },
      h('div', { class: 'grid two' }, h('div', {}, badge('رکورد جدید (احتمال تکراری ' + num((a.dup_similarity || 0) * 100, 0) + '٪)', 'warn'), h('p', { dir: 'auto' }, a.title), h('p', { class: 'mut' }, `${a.journal || ''} ${a.publication_year || ''}`), h('p', {}, ltr(a.doi), ' ', ltr(a.pmid))),
        h('div', {}, badge('رکورد موجود'), h('p', { dir: 'auto' }, a.original?.title || '—'), h('p', { class: 'mut' }, `${a.original?.journal || ''} ${a.original?.publication_year || ''}`), h('p', {}, ltr(a.original?.doi), ' ', ltr(a.original?.pmid)))),
      h('div', { class: 'row wrap' }, btn('ادغام در رکورد موجود', async () => { if (await confirmBox('ادغام', 'این رکورد در رکورد موجود ادغام شود؟ شناسه‌ها و منبع حفظ می‌شود.', 'ادغام', false)) { await api('POST', `${U}/articles/${a.id}/merge`, { into: a.duplicate_of_id }); run(); } }, 'btn sm'),
        btn('تکراری نیست', async () => { await api('POST', `${U}/articles/${a.id}/not-duplicate`); run(); })))) :
      empty('check', 'تکراری احتمالی در انتظار بازبینی نیست', 'تکراری‌های قطعی (DOI/PMID/عنوان+سال+نویسنده) هنگام ورود به‌صورت خودکار ادغام و در گزارش PRISMA شمرده می‌شوند.'));
    run();
  }

  // ───────── خروجی و PRISMA ─────────
  async function exportView(P, holder) {
    const fmtSel = h('select', {}, cfg.export_formats.map(f => h('option', { value: f }, f === 'prisma' ? 'گزارش PRISMA (JSON)' : f.toUpperCase())));
    const cat = h('select', {}, [['', 'همهٔ مقالات'], ['A', 'فقط A'], ['B', 'فقط B'], ['C', 'فقط C'], ['D', 'فقط D'], ['E', 'فقط E']].map(([v, l]) => h('option', { value: v }, l)));
    const dec = h('select', {}, [['', 'همهٔ تصمیم‌ها'], ['include', 'ورود'], ['maybe', 'شاید'], ['uncertain', 'نامشخص'], ['exclude', 'خروج']].map(([v, l]) => h('option', { value: v }, l)));
    const list = h('div'), prisma = h('div');
    holder.replaceChildren(h('div', { class: 'stack' }, h('div', { class: 'card' }, h('h3', {}, 'ساخت خروجی'), h('div', { class: 'grid three' }, field('فرمت', fmtSel), field('دسته', cat), field('تصمیم', dec)),
      h('p', { class: 'mut ss-small' }, 'CSV با UTF-8 (سازگار با Excel)، DOI/PMID به‌صورت متن. خروجی شامل همهٔ تصمیم‌ها، دلایل، مدل و نسخهٔ الگوریتم است.'),
      h('button', { class: 'btn', type: 'button', onclick: guard(async () => { await api('POST', `${U}/projects/${P.id}/exports`, { format: fmtSel.value, category: cat.value || null, decision: dec.value || null }); toast('خروجی ساخته شد'); refresh(); }) }, ico('dl'), 'ساخت خروجی')), list, prisma));
    async function refresh() {
      await load(list, () => api('GET', `${U}/projects/${P.id}/exports`), r => r.length ? h('div', { class: 'card' }, h('h3', {}, 'خروجی‌های ساخته‌شده'), h('div', { class: 'stack' }, r.map(e => h('div', { class: 'row between wrap' }, h('span', { dir: 'ltr' }, e.filename), h('span', { class: 'mut' }, `${fa(e.row_count)} ردیف · ${fmt(e.created_at)}`),
        h('div', { class: 'row' }, btn('دانلود', () => download(`${U}/exports/${e.id}/download`, e.filename), 'btn sm', 'dl'), btn('حذف', async () => { await api('DELETE', `${U}/exports/${e.id}`); refresh(); }, 'btn ghost sm', 'trash')))))) : empty('file', 'خروجی‌ای نساخته‌اید'));
      const s = await api('GET', `${U}/projects/${P.id}/statistics`), p = s.prisma, nr = v => v == null ? h('em', { class: 'mut' }, 'ثبت نشده') : fa(v);
      prisma.replaceChildren(h('div', { class: 'card' }, h('h3', {}, 'جریان PRISMA (شمارش‌های ثبت‌شده)'),
        h('table', { 'aria-label': 'PRISMA' }, h('tbody', {}, [['رکوردهای شناسایی‌شده', p.records_identified], ['رکوردهای خوانده‌نشده (خطای parse)', p.records_not_parsed], ['تکراری حذف‌شده (خودکار)', p.duplicate_records_removed], ['ادغام دستی', p.records_merged_manually],
          ['پس از حذف تکراری', p.records_after_duplicates_removed], ['احتمال تکراری در انتظار بازبینی', p.possible_duplicates_pending_review], ['غربال‌شده (عنوان/چکیده)', p.records_screened_title_abstract], ['حذف‌شده (عنوان/چکیده)', p.records_excluded_title_abstract],
          ['نامشخص — در انتظار بازبینی انسانی', p.records_uncertain_pending_human_review], ['گزارش‌های درخواست‌شده برای متن کامل', p.reports_sought_for_retrieval], ['متن کامل بررسی‌شده', p.fulltext_reports_assessed], ['مطالعات واردشده', p.studies_included]].map(([l, v]) => h('tr', {}, h('td', {}, l), h('td', {}, nr(v)))))),
        Object.keys(p.excluded_title_abstract_by_reason).length ? h('div', {}, h('h4', {}, 'دلایل حذف (عنوان/چکیده)'), h('ul', {}, Object.entries(p.excluded_title_abstract_by_reason).map(([k, n]) => h('li', {}, `${REASON[k] || k}: ${fa(n)}`)))) : null,
        s.prisma_problems.length ? h('p', { class: 'ferr', role: 'alert' }, 'ناسازگاری: ' + s.prisma_problems.join('؛ ')) : null,
        h('p', { class: 'mut ss-small' }, 'مرحلهٔ متن کامل هنوز در این نسخه ثبت نمی‌شود (ثبت نشده ≠ صفر). استفاده از این گزارش به‌معنای انطباق کامل مرور با PRISMA 2020 نیست.')));
    }
    refresh();
  }

  // ───────── تنظیمات ─────────
  function settingsView(P, holder, reload) {
    const s = P.settings, th = s.thresholds, w = s.weights, F = {};
    F.backend = h('select', {}, cfg.backends.map(b => h('option', { value: b, selected: b === s.model_backend }, b === 'lexical_only' ? 'lexical_only (بدون مدل)' : b)));
    F.batch = h('input', { type: 'number', min: 1, max: 128, dir: 'ltr', value: s.batch_size });
    F.fb = h('input', { type: 'checkbox', checked: !!s.allow_fallback });
    F.dup = h('input', { type: 'number', step: 0.01, min: 0.8, max: 1, dir: 'ltr', value: s.dup_fuzzy_threshold });
    for (const k of ['A', 'B', 'C', 'E']) F['t' + k] = h('input', { type: 'number', min: 0, max: 100, dir: 'ltr', value: th[k] });
    const WL = { semantic: 'شباهت معنایی', title_keyword: 'عنوان/کلیدواژه', population: 'جمعیت', intervention: 'مداخله', outcome: 'پیامد', design: 'نوع مطالعه', criteria: 'معیارهای ورود' };
    for (const k of Object.keys(WL)) F['w' + k] = h('input', { type: 'number', step: 0.05, min: 0, max: 1, dir: 'ltr', value: w[k] ?? 0 });
    const save = guard(async () => { const weights = {}; for (const k of Object.keys(WL)) weights[k] = +F['w' + k].value;
      await api('PATCH', `${U}/projects/${P.id}`, { settings: { model_backend: F.backend.value, batch_size: +F.batch.value, allow_fallback: F.fb.checked, dup_fuzzy_threshold: +F.dup.value, weights,
        thresholds: { A: +F.tA.value, B: +F.tB.value, C: +F.tC.value, E: +F.tE.value } } }); toast('تنظیمات ذخیره شد'); reload(); });
    const edit = guard(async () => { const t = prompt('عنوان جدید پروژه', P.title); if (t && t.trim()) { await api('PATCH', `${U}/projects/${P.id}`, { title: t.trim() }); reload(); } });
    holder.replaceChildren(h('div', { class: 'stack' }, h('div', { class: 'card' }, h('h3', {}, 'موتور تحلیل'),
      h('p', { class: 'mut' }, `مدل پیش‌فرض embedding: ${cfg.embedding_model} (چندزبانه، MIT). اجرای مدل به worker مستقل با CPU/RAM کافی نیاز دارد؛ «رایگان بودن مدل» به‌معنی رایگان بودن سخت‌افزار نیست.`),
      h('div', { class: 'grid two' }, field('backend', F.backend, 'lexical_only مدلی اجرا نمی‌کند و نتیجه به‌عنوان اجرای مدل AI گزارش نمی‌شود'), field('اندازهٔ batch', F.batch)),
      h('label', { class: 'row' }, F.fb, 'اجازهٔ fallback واژگانی در صورت نبود مدل (با برچسب «lexical_fallback» ثبت می‌شود)'),
      field('آستانهٔ شباهت عنوان برای «احتمال تکراری»', F.dup)),
      h('div', { class: 'card' }, h('h3', {}, 'آستانهٔ دسته‌ها (امتیاز ۰–۱۰۰)'), h('div', { class: 'grid four' }, field('A ≥', F.tA), field('B ≥', F.tB), field('C ≥', F.tC), field('E <', F.tE)),
        h('p', { class: 'mut ss-small' }, 'بین E و C دستهٔ D (نامشخص) است. موارد مرزی، ناکامل یا دارای اختلاف سیگنال به D هدایت می‌شوند.')),
      h('div', { class: 'card' }, h('h3', {}, 'وزن مؤلفه‌ها'), h('div', { class: 'grid four' }, Object.entries(WL).map(([k, l]) => field(l, F['w' + k]))),
        h('p', { class: 'mut ss-small' }, 'وزن‌ها در هر اجرا snapshot می‌شوند. مؤلفه‌های غیرقابل‌ارزیابی از ترکیب کنار گذاشته و وزن‌ها بازنرمال می‌شوند.')),
      h('div', { class: 'row wrap' }, h('button', { class: 'btn', type: 'button', onclick: save }, 'ذخیرهٔ تنظیمات'), h('button', { class: 'btn sec', type: 'button', onclick: edit }, ico('edit'), 'تغییر عنوان پروژه'))));
  }

  projects();
}
