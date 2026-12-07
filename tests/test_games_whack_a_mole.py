"""بازی «مول‌زنی ۹۰ ثانیه‌ای» (whack_a_mole): موتور، پیکربندی، برنامهٔ ظهور، اعتبارسنجی سمت سرور، منطق جاوااسکریپت و یکپارچگی."""
import json
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from app.modules.impl.games import assets
from app.modules.impl.games.engines import whack_a_mole as wam
from app.modules.impl.games.registry import EngineError, engine_keys, get_engine

API = '/api/m/games'
SLUG = 'whack-a-mole'
HARNESS = Path(__file__).parent / 'js_whack_a_mole_harness.js'


def sess(i=1):
    return NS(id=i, started_at=datetime(2026, 12, 7, 10, 0, i % 60))


def ctx(i=1):
    return wam._context(sess(i))


def valid_hits(c, delay=150):
    return [[i, delay] for i, s in enumerate(c.spawns) if s[0] + delay < wam.DURATION_MS and delay <= s[3]]


def report(c, hits=None):
    return {'c': c.fp, 'hits': valid_hits(c) if hits is None else hits}


def run_eval(i, rep, active_ms=95_000):
    return wam._evaluate(sess(i), rep, None, active_ms)


# ---------------- ثبت و شناسه‌ها ----------------
def test_engine_registered_with_required_identifiers():
    assert 'whack_a_mole' in engine_keys()
    e = get_engine('whack_a_mole')
    assert e.seed['slug'] == SLUG and e.asset_slots == wam.SLOTS == 12 and e.score_direction == 'higher'
    assert wam.DURATION_MS == 90_000 and wam.HOLES == 9 and e.normalize_config is not None


# ---------------- پیکربندی ----------------
def test_default_config_has_example_targets_and_is_valid():
    cfg = wam.normalize_config(None)
    assert len(cfg['targets']) == 12
    assert [(t['points'], t['active']) for t in cfg['targets'][:4]] == [(10, True), (20, True), (30, True), (50, True)]
    assert not any(t['active'] for t in cfg['targets'][4:])
    assert wam.normalize_config(cfg) == cfg  # idempotent


def test_config_validation_rejects_bad_values():
    bad = [
        {'targets': [{'slot': 12}]}, {'targets': [{'slot': -1}]}, {'targets': [{'slot': 0}, {'slot': 0}]},
        {'targets': [{'slot': 0, 'points': 0}]}, {'targets': [{'slot': 0, 'points': 10 ** 6}]},
        {'targets': [{'slot': 0, 'points': True}]}, {'targets': [{'slot': 0, 'points': '5'}]},
        {'targets': [{'slot': 0, 'weight': 0}]}, {'targets': [{'slot': 0, 'weight': 101}]},
        {'targets': [{'slot': 0, 'name': ''}]}, {'targets': [{'slot': 0, 'name': 'x' * 61}]},
        {'targets': [{'slot': 0, 'name': 5}]}, {'targets': [{'slot': 0, 'active': 1}]},
        {'targets': 'x'}, {'targets': [{'slot': 0}] * 13}, {'difficulty': {'nope': 1}},
        {'difficulty': {'max_simultaneous': 9}}, {'difficulty': {'visible_start_ms': 10}},
        {'difficulty': {'spawn_interval_start_ms': 400, 'spawn_interval_end_ms': 800}},
        {'difficulty': {'visible_start_ms': 600, 'visible_end_ms': 900}}, {'difficulty': {'max_simultaneous': 1.5}},
        [], 'x',
    ]
    for raw in bad:
        with pytest.raises(EngineError):
            wam.normalize_config(raw)


def test_partial_config_merges_with_defaults():
    cfg = wam.normalize_config({'targets': [{'slot': 1, 'points': 77, 'name': ' جایزه ', 'active': False}]})
    t = cfg['targets'][1]
    assert (t['points'], t['name'], t['active'], t['weight']) == (77, 'جایزه', False, 30)
    assert cfg['targets'][0]['points'] == 10


# ---------------- برنامهٔ ظهور ----------------
def test_schedule_is_deterministic_and_well_formed():
    a, b = ctx(5), ctx(5)
    assert a.spawns == b.spawns and a.fp == b.fp and len(a.spawns) > 60
    assert ctx(5).spawns != ctx(6).spawns
    last_end = {}
    prev_t = -1
    for t, hole, slot, vis in a.spawns:
        assert t >= prev_t and 0 <= t < wam.DURATION_MS and 0 <= hole < 9 and slot in a.targets and vis >= 400
        assert last_end.get(hole, -1) <= t, 'سوراخ پیش از آزاد شدن دوباره استفاده شد'
        last_end[hole] = t + vis + wam.RETREAT_MS
        prev_t = t


def test_schedule_difficulty_progresses_and_respects_simultaneous_cap():
    for i in range(1, 6):
        sp = ctx(i).spawns
        first, last = sp[:15], sp[-15:]
        assert sum(s[3] for s in first) / 15 > sum(s[3] for s in last) / 15
        gaps_first = (first[-1][0] - first[0][0]) / 14
        gaps_last = (last[-1][0] - last[0][0]) / 14
        assert gaps_first > gaps_last
        for t0, _h, _s, _v in sp:
            live = sum(1 for t, _h2, _s2, v in sp if t <= t0 < t + v)
            assert live <= 2
            if t0 < 0.2 * wam.DURATION_MS:
                assert live == 1


def test_schedule_only_uses_given_targets_and_respects_weights():
    diff = wam.DEFAULT_DIFFICULTY
    sp = wam.build_schedule('seed-w', [(0, 90), (3, 10)], diff)
    slots = [s[2] for s in sp]
    assert set(slots) == {0, 3} and slots.count(0) > 3 * slots.count(3)
    assert {s[2] for s in wam.build_schedule('x', [(7, 1)], diff)} == {7}
    big = wam.build_schedule('y', [(0, 1)], {**diff, 'max_simultaneous': 4})
    assert max(sum(1 for t, _h, _s, v in big if t <= x[0] < t + v) for x in big) <= 4


def test_every_target_can_appear_with_equal_weights():
    sp = wam.build_schedule('eq', [(0, 1), (1, 1), (2, 1), (3, 1)], wam.DEFAULT_DIFFICULTY)
    assert {s[2] for s in sp} == {0, 1, 2, 3} and len({s[1] for s in sp}) == 9


# ---------------- ارزیابی سمت سرور ----------------
def test_perfect_game_score_is_sum_of_server_side_points():
    c = ctx(2)
    rep = report(c)
    out = run_eval(2, rep)
    expected = sum(c.targets[c.spawns[i][2]]['points'] for i, _ in rep['hits'])
    assert out.result == 'completed' and out.score == expected > 0
    assert out.score <= sum(c.targets[s[2]]['points'] for s in c.spawns)  # سقف نظری


def test_points_come_from_each_target_and_client_score_is_ignored():
    c = ctx(3)
    for slot, t in c.targets.items():
        idx = next(i for i, s in enumerate(c.spawns) if s[2] == slot)
        out = run_eval(3, {'c': c.fp, 'hits': [[idx, 200]], 'score': 10 ** 9})
        assert out.score == t['points']
    assert run_eval(3, {'c': c.fp, 'hits': []}).score == 0


def test_duplicate_scoring_is_rejected():
    c = ctx(4)
    for rep in ({'c': c.fp, 'hits': [[0, 150], [0, 160]]}, {'c': c.fp, 'hits': [[1, 150]] * 2}):
        with pytest.raises(EngineError):
            run_eval(4, rep)


def test_hit_outside_target_visibility_window_or_after_deadline_is_rejected():
    c = ctx(4)
    t0, _h, _s, vis = c.spawns[3]
    for delay in (vis + 1, vis + 5000, -1, 0, wam.MIN_REACTION_MS - 1):
        with pytest.raises(EngineError):
            run_eval(4, {'c': c.fp, 'hits': [[3, delay]]})
    assert run_eval(4, {'c': c.fp, 'hits': [[3, vis]]}).score > 0            # آخرین میلی‌ثانیهٔ نمایش
    # ضربه‌ای که زمان مطلقش به ۹۰ ثانیه یا بیشتر می‌رسد، همیشه رد می‌شود (امتیاز پس از مهلت ممکن نیست)
    for li in range(len(c.spawns) - 5, len(c.spawns)):
        t, _h, _s, vis = c.spawns[li]
        with pytest.raises(EngineError):
            run_eval(4, {'c': c.fp, 'hits': [[li, wam.DURATION_MS - t]]})
        with pytest.raises(EngineError):
            run_eval(4, {'c': c.fp, 'hits': [[li, wam.DURATION_MS - t + 300]]})


def test_hits_on_empty_holes_cannot_exist_in_a_report():
    c = ctx(4)
    for bad in ([[len(c.spawns), 150]], [[-1, 150]], [[10 ** 6, 150]]):
        with pytest.raises(EngineError):
            run_eval(4, {'c': c.fp, 'hits': bad})


def test_malformed_reports_are_rejected():
    c = ctx(6)
    bad = [None, {}, [], 'x', {'c': 'zzz', 'hits': []}, {'c': c.fp}, {'c': c.fp, 'hits': 'x'},
           {'c': c.fp, 'hits': [[0]]}, {'c': c.fp, 'hits': [[0, 150, 1]]}, {'c': c.fp, 'hits': [['0', 150]]},
           {'c': c.fp, 'hits': [[True, 150]]}, {'c': c.fp, 'hits': [[0, 150.5]]}, {'c': c.fp, 'hits': [0]},
           {'c': c.fp, 'hits': [[0, 150]] * (len(c.spawns) + 1)}]
    for rep in bad:
        with pytest.raises(EngineError):
            run_eval(6, rep)


def test_stale_config_fingerprint_gives_409_and_game_must_last_90_seconds():
    c = ctx(7)
    with pytest.raises(EngineError) as e:
        run_eval(7, {'c': 'deadbeefdeadbeef', 'hits': []})
    assert e.value.status == 409
    for active in (0, 10_000, 88_999):
        with pytest.raises(EngineError):
            run_eval(7, report(c), active_ms=active)
    assert run_eval(7, report(c), active_ms=wam.DURATION_MS - wam.DURATION_TOLERANCE_MS).score > 0


def test_impossible_tap_gap_is_rejected():
    c = ctx(8)
    pair = None
    for a in range(len(c.spawns)):
        for b in range(a + 1, min(a + 4, len(c.spawns))):
            ta, _h, _s, va = c.spawns[a]
            tb, _h2, _s2, vb = c.spawns[b]
            db_ = 100
            da = tb + db_ + 10 - ta          # ضربهٔ a فقط ۱۰ms پس از ضربهٔ b
            if wam.MIN_REACTION_MS <= da <= va and db_ <= vb:
                pair = (a, da, b, db_)
                break
        if pair:
            break
    assert pair, 'جفت ظهور هم‌پوشان برای آزمون پیدا نشد'
    a, da, b, db_ = pair
    with pytest.raises(EngineError):
        run_eval(8, {'c': c.fp, 'hits': [[a, da], [b, db_]]})
    ok_da = c.spawns[b][0] + db_ + wam.MIN_TAP_GAP_MS + 5 - c.spawns[a][0]   # همان دو ضربه با فاصلهٔ کافی معتبر است
    if ok_da <= c.spawns[a][3]:
        assert run_eval(8, {'c': c.fp, 'hits': [[a, ok_da], [b, db_]]}).score > 0


def test_config_changes_alter_fingerprint_and_score_table(monkeypatch):
    base = ctx(9)
    assert ctx(9).fp == base.fp
    orig = wam.normalize_config

    def points_changed(raw):
        cfg = orig(raw)
        cfg['targets'][0]['points'] = 11
        return cfg

    monkeypatch.setattr(wam, 'normalize_config', points_changed)
    changed = ctx(9)       # بدون دیتابیس، _context مستقیم از normalize_config(None) می‌خواند
    assert changed.fp != base.fp and changed.targets[0]['points'] == 11 and changed.spawns == base.spawns
    with pytest.raises(EngineError) as e:   # گزارش دورهٔ قدیمی با اثرانگشت جدید همخوان نیست
        run_eval(9, {'c': base.fp, 'hits': []})
    assert e.value.status == 409


# ---------------- پیکربندی ارسالی به مرورگر ----------------
def test_config_contains_signed_urls_points_and_no_base64(monkeypatch):
    monkeypatch.setattr(assets, '_secret', lambda: b'k' * 40)
    cfg = wam._config(sess(7), None)
    assert cfg['duration_ms'] == 90_000 and cfg['holes'] == 9 and len(cfg['spawns']) > 60
    assert set(cfg['targets']) == {'0', '1', '2', '3'}
    assert [cfg['targets'][k]['p'] for k in '0123'] == [10, 20, 30, 50]
    for slot, t in cfg['targets'].items():
        assert t['u'].startswith(f'/api/m/games/runtime-asset/7/{slot}?t=') and 'base64' not in t['u']
        assert assets.verify(7, int(slot), t['u'].split('t=')[1].split('&')[0])


def test_runtime_markup_has_no_network_calls_and_is_touch_friendly():
    html = wam.BODY + wam.CSS + wam.SCRIPT
    for banned in ('fetch(', 'XMLHttpRequest', 'WebSocket', 'sendBeacon', 'base64', 'localStorage', 'Math.random', 'Date.now'):
        assert banned not in html
    for needed in ('performance.now()', 'requestAnimationFrame', 'touch-action:none', 'object-fit:cover', 'repeat(3,1fr)',
                   'aria-live', 'role="timer"', 'prefers-reduced-motion', 'overscroll-behavior:none', 'pointerdown'):
        assert needed in html
    assert html.count('GameSDK.finish(') == 1  # فقط یک گزارش نهایی


def test_default_target_images_exist_and_are_valid():
    for slot in range(4):
        data, mime = assets.default_bytes('whack_a_mole', slot)
        assert assets.inspect_image(data)['content_type'] == mime == 'image/webp'
    assert assets.default_bytes('whack_a_mole', 4) is None


# ---------------- منطق جاوااسکریپت (Node + ساعت جعلی) ----------------
node = shutil.which('node')


def run_js(tmp_path, scenario, monkeypatch, sid=11):
    monkeypatch.setattr(assets, '_secret', lambda: b'k' * 40)
    (tmp_path / 'sdk.js').write_text(__import__('app.modules.impl.games.runtime', fromlist=['x']).SDK_SCRIPT, encoding='utf-8')
    (tmp_path / 'game.js').write_text(wam.SCRIPT, encoding='utf-8')
    (tmp_path / 'cfg.json').write_text(json.dumps(wam._config(sess(sid), None)), encoding='utf-8')
    r = subprocess.run([node, str(HARNESS), *(str(tmp_path / n) for n in ('sdk.js', 'game.js', 'cfg.json')), scenario],
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr + r.stdout
    return json.loads(r.stdout.strip().splitlines()[-1]), sid


@pytest.mark.skipif(not node, reason='Node.js در دسترس نیست')
def test_js_perfect_game_runs_exactly_90_seconds_and_report_validates_on_server(tmp_path, monkeypatch):
    out, sid = run_js(tmp_path, 'perfect', monkeypatch)
    assert out['finish_count'] == 1 and out['finish_count_after'] == 1       # فقط یک گزارش نهایی و هیچ امتیازی پس از پایان
    assert 90_000 <= out['finish_at'] <= 90_040                              # پایان دقیقاً ۹۰ ثانیه (یک فریم تلورانس)
    rep = out['report']
    c = ctx(sid)
    assert rep['c'] == c.fp and len(rep['hits']) == len(valid_hits(c)) > 60
    ev = run_eval(sid, rep)
    assert ev.score == sum(c.targets[c.spawns[i][2]]['points'] for i, _ in rep['hits'])
    to_int = lambda t: int(''.join(str('۰۱۲۳۴۵۶۷۸۹'.index(ch)) for ch in t if ch in '۰۱۲۳۴۵۶۷۸۹') or 0)  # noqa: E731
    assert to_int(out['local_score']) == ev.score            # امتیاز نمایش‌داده‌شدهٔ مرورگر با ارزیابی سرور برابر است
    assert to_int(out['time_text']) == 0 and out['overlay_hidden'] is False


@pytest.mark.skipif(not node, reason='Node.js در دسترس نیست')
def test_js_duplicate_taps_score_once(tmp_path, monkeypatch):
    out, sid = run_js(tmp_path, 'duplicates', monkeypatch)
    hits = out['report']['hits']
    assert len({h[0] for h in hits}) == len(hits) == len(valid_hits(ctx(sid)))
    run_eval(sid, out['report'])


@pytest.mark.skipif(not node, reason='Node.js در دسترس نیست')
def test_js_taps_on_empty_holes_score_nothing(tmp_path, monkeypatch):
    out, sid = run_js(tmp_path, 'empty', monkeypatch)
    assert out['report']['hits'] == [] and run_eval(sid, out['report']).score == 0


@pytest.mark.skipif(not node, reason='Node.js در دسترس نیست')
def test_js_pause_excludes_paused_time_from_the_90_seconds(tmp_path, monkeypatch):
    out, sid = run_js(tmp_path, 'pause', monkeypatch)
    assert len(out['report']['hits']) > 100 and out['paused_ms'] >= 30_000
    assert 90_000 <= out['finish_at'] - out['paused_ms'] <= 90_040
    assert out['finish_count'] == 1
    run_eval(sid, out['report'], active_ms=out['finish_at'])


@pytest.mark.skipif(not node, reason='Node.js در دسترس نیست')
def test_js_slow_browser_still_ends_on_time_and_report_is_valid(tmp_path, monkeypatch):
    out, sid = run_js(tmp_path, 'slow', monkeypatch)
    assert len(out['report']['hits']) > 50
    assert out['finish_count'] == 1 and 90_000 <= out['finish_at'] <= 90_000 + 700   # بر پایهٔ زمان گذشته، نه تعداد فریم
    run_eval(sid, out['report'])


@pytest.mark.skipif(not node, reason='Node.js در دسترس نیست')
def test_js_spam_tapping_cannot_exceed_schedule_maximum(tmp_path, monkeypatch):
    out, sid = run_js(tmp_path, 'spam', monkeypatch)
    c = ctx(sid)
    assert len(out['report']['hits']) > 50
    ev = run_eval(sid, out['report'])
    assert ev.score <= sum(c.targets[s[2]]['points'] for s in c.spawns)
    assert len({h[0] for h in out['report']['hits']}) == len(out['report']['hits'])


# ---------------- یکپارچگی با پلتفرم ----------------
def _prep(owner, *users):
    from tests.test_games_stage1 import open_game
    return open_game(owner, SLUG, *users)


def _png(w=128, h=128):
    from tests.test_games_memory_images import png
    return png(w, h)


def _runtime_cfg(client, sid):
    import html as H, re
    page = client.get(f'{API}/runtime/{SLUG}?session_id={sid}')
    assert page.status_code == 200, page.text
    return json.loads(H.unescape(re.search(r'data-config="([^"]*)"', page.text).group(1))), page


def test_game_seeded_as_draft_hidden_and_exposes_config_kind(owner, user_a):
    games = owner.get(f'{API}/admin/games').json()
    g = next(x for x in games if x['slug'] == SLUG)
    assert g['entry_point'] == 'whack_a_mole' and g['publication_status'] == 'draft' and not g['is_active']
    assert g['asset_slots'] == 12 and g['config_kind'] == 'whack_a_mole'
    assert all(x['slug'] != SLUG for x in user_a.get(f'{API}/library').json()['games'])
    assert user_a.get(f'{API}/games/{SLUG}').status_code == 404
    memory = next(x for x in games if x['slug'] == 'memory-image-match')
    assert memory['config_kind'] == '' and memory['asset_slots'] == 8     # بازی اول دست‌نخورده


def test_admin_config_roundtrip_validation_and_permissions(owner, user_a):
    gid = _prep(owner)
    url = f'{API}/admin/games/{gid}/config'
    got = owner.get(url).json()
    assert got['kind'] == 'whack_a_mole' and got['duration_ms'] == 90_000 and got['slots'] == 12
    assert [t['points'] for t in got['config']['targets'][:4]] == [10, 20, 30, 50]
    new = {'config': {'targets': [{'slot': 0, 'points': 15, 'weight': 5, 'name': 'طلا', 'active': True},
                                  {'slot': 1, 'active': False}], 'difficulty': {'max_simultaneous': 3}}}
    r = owner.put(url, json=new)
    assert r.status_code == 200, r.text
    saved = owner.get(url).json()['config']
    assert saved['targets'][0]['points'] == 15 and saved['targets'][0]['name'] == 'طلا' and not saved['targets'][1]['active']
    assert saved['difficulty']['max_simultaneous'] == 3
    for bad in ({'config': {'targets': [{'slot': 0, 'points': -3}]}}, {'config': {'difficulty': {'visible_end_ms': 99999}}},
                {'config': {'targets': [{'slot': 99}]}}, {'config': 'x'}):
        assert owner.put(url, json=bad).status_code == 422
    # حداقل یک هدف فعال دارای تصویر لازم است
    off = {'config': {'targets': [{'slot': s, 'active': False} for s in range(12)]}}
    assert owner.put(url, json=off).status_code == 422
    act5 = {'config': {'targets': [{'slot': s, 'active': s == 5} for s in range(12)]}}
    assert owner.put(url, json=act5).status_code == 422            # جایگاه ۵ تصویر ندارد
    assert user_a.get(url).status_code == 403 and user_a.put(url, json=new).status_code == 403
    assert owner.put(url, json=new, csrf=False).status_code == 403
    other = next(g for g in owner.get(f'{API}/admin/games').json() if g['slug'] == 'memory-cards')
    assert owner.get(f'{API}/admin/games/{other["id"]}/config').status_code == 409


def test_session_runtime_uses_admin_points_and_full_flow_updates_statistics(owner, user_a, user_b):
    from app.core import db as dbm
    from app.modules.impl.games.models import GameSession
    from tests.test_games_stage1 import backdate, uid
    gid = _prep(owner, uid('a@example.com'))
    owner.put(f'{API}/admin/games/{gid}/assets/5', files={'file': ('a.png', _png(90, 90), 'image/png')})
    conf = {'config': {'targets': [{'slot': 0, 'points': 77}, {'slot': 3, 'points': 5, 'weight': 1},
                                   {'slot': 5, 'name': 'سفارشی', 'points': 99, 'weight': 20, 'active': True}]}}
    assert owner.put(f'{API}/admin/games/{gid}/config', json=conf).status_code == 200
    assert user_b.post(f'{API}/games/{gid}/sessions').status_code == 404            # کنترل دسترسی
    sid = user_a.post(f'{API}/games/{gid}/sessions').json()['id']
    assert user_b.get(f'{API}/runtime/{SLUG}?session_id={sid}').status_code == 404
    cfg0, page = _runtime_cfg(user_a, sid)
    csp = page.headers['content-security-policy']
    assert "connect-src 'none'" in csp and "img-src data: 'self'" in csp and 'base64' not in page.text
    assert {k: v['p'] for k, v in cfg0['targets'].items()} == {'0': 77, '1': 20, '2': 30, '3': 5, '5': 99}
    assert user_a.get(cfg0['targets']['5']['u']).content == _png(90, 90)            # تصویر سفارشی به Session تحویل می‌شود
    assert user_a.get(cfg0['targets']['0']['u']).headers['content-type'] == 'image/webp'  # تصویر پیش‌فرض
    # هنوز ۹۰ ثانیه نگذشته → نتیجه پذیرفته نمی‌شود (اثرانگشت پیکربندی به زمان شروع وابسته نیست)
    assert user_a.post(f'{API}/sessions/{sid}/finish', json={'report': {'c': cfg0['fp'], 'hits': []}}).status_code == 409
    backdate(sid, seconds=200)       # زمان شروع تغییر می‌کند؛ برنامهٔ ظهور از زمان شروع مشتق می‌شود، پس دوباره دریافت می‌شود
    cfg, _ = _runtime_cfg(user_a, sid)
    assert cfg['fp'] == cfg0['fp']
    db = dbm.SessionLocal()
    try:
        server_c = wam._context(db.get(GameSession, sid))
    finally:
        db.close()
    assert server_c.spawns == cfg['spawns']          # سرور همان برنامه‌ای را بازسازی می‌کند که مرورگر دریافت کرده
    hits = [[i, 150] for i, s in enumerate(cfg['spawns']) if s[0] + 150 < 90_000]
    rep = {'c': cfg['fp'], 'hits': hits}
    expected = sum(cfg['targets'][str(cfg['spawns'][i][2])]['p'] for i, _ in hits)
    fin = user_a.post(f'{API}/sessions/{sid}/finish', json={'report': rep, 'score': 10 ** 9})
    assert fin.status_code == 200, fin.text
    j = fin.json()
    assert j['score'] == expected and j['result'] == 'completed' and j['statistics']['best_score'] == expected
    assert j['statistics']['total_sessions'] == 1 and j['score_unit'] == 'امتیاز'
    assert user_a.post(f'{API}/sessions/{sid}/finish', json={'report': rep}).status_code == 409   # امتیاز دوباره ثبت نمی‌شود
    hist = user_a.get(f'{API}/history').json()
    assert hist[0]['game_slug'] == SLUG and hist[0]['score'] == expected
    assert user_a.get(cfg['targets']['0']['u']).status_code == 404                   # پس از پایان، تصویر در دسترس نیست
    # گزارش نامعتبر Session را خراب نمی‌کند و Session همچنان قابل مکث/ادامه است
    sid2 = user_a.post(f'{API}/games/{gid}/sessions').json()['id']
    backdate(sid2, seconds=200)
    assert user_a.post(f'{API}/sessions/{sid2}/finish', json={'report': {'c': 'x', 'hits': []}}).status_code == 409
    assert user_a.post(f'{API}/sessions/{sid2}/finish', json={'report': {'c': cfg['fp'], 'hits': [[0, 150]] * 2}}).status_code == 422
    assert user_a.patch(f'{API}/sessions/{sid2}', json={'action': 'pause'}).status_code == 200
    assert user_a.patch(f'{API}/sessions/{sid2}', json={'action': 'resume'}).status_code == 200


def test_changing_config_during_a_session_invalidates_that_round(owner, user_a):
    from tests.test_games_stage1 import backdate, uid
    gid = _prep(owner, uid('a@example.com'))
    sid = user_a.post(f'{API}/games/{gid}/sessions').json()['id']
    cfg, _ = _runtime_cfg(user_a, sid)
    owner.put(f'{API}/admin/games/{gid}/config', json={'config': {'targets': [{'slot': 0, 'points': 500}]}})
    backdate(sid, seconds=200)
    r = user_a.post(f'{API}/sessions/{sid}/finish', json={'report': {'c': cfg['fp'], 'hits': []}})
    assert r.status_code == 409


def test_runtime_refuses_to_start_without_a_usable_target(owner, user_a):
    from tests.test_games_stage1 import uid
    gid = _prep(owner, uid('a@example.com'))
    from app.core import db as dbm
    from app.modules.impl.games import game_config
    db = dbm.SessionLocal()
    try:
        game_config.save(db, gid, {'targets': [{'slot': s, 'active': False} for s in range(12)]})
        db.commit()
    finally:
        db.close()
    sid = user_a.post(f'{API}/games/{gid}/sessions').json()['id']
    assert user_a.get(f'{API}/runtime/{SLUG}?session_id={sid}').status_code == 409


def test_deleting_a_game_without_history_removes_its_config(owner):
    from app.core import db as dbm
    from app.core.models import Setting
    gid = _prep(owner)
    owner.put(f'{API}/admin/games/{gid}/config', json={'config': {'targets': [{'slot': 0, 'points': 12}]}})
    db = dbm.SessionLocal()
    try:
        assert db.get(Setting, f'games.config.{gid}') is not None
    finally:
        db.close()
    owner.post(f'{API}/admin/games/{gid}/unpublish')
    assert owner.delete(f'{API}/admin/games/{gid}').status_code == 200
    db = dbm.SessionLocal()
    try:
        assert db.get(Setting, f'games.config.{gid}') is None
    finally:
        db.close()


def test_oversized_report_is_rejected_by_schema(owner, user_a):
    from tests.test_games_stage1 import uid
    gid = _prep(owner, uid('a@example.com'))
    sid = user_a.post(f'{API}/games/{gid}/sessions').json()['id']
    huge = {'c': 'x', 'hits': [[1, 150]] * 2000}
    assert user_a.post(f'{API}/sessions/{sid}/finish', json={'report': huge}).status_code == 422
