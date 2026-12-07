"""بازی «حافظهٔ تصویری» (memory_images): موتور، اعتبارسنجی تصویر، مدیریت تصاویر، یکپارچگی با پلتفرم."""
import io
import struct
import zlib
from datetime import datetime, timedelta
from types import SimpleNamespace as NS

import pytest

from app.modules.impl.games import assets
from app.modules.impl.games.engines import memory_images as mi
from app.modules.impl.games.registry import EngineError, engine_keys, get_engine

API = '/api/m/games'
SLUG = 'memory-image-match'


def sess(i=1):
    return NS(id=i, started_at=datetime(2026, 12, 7, 10, 0, i % 60))


def png(w=128, h=128):
    def chunk(t, d):
        c = struct.pack('>I', len(d)) + t + d
        return c + struct.pack('>I', zlib.crc32(t + d) & 0xffffffff)
    raw = b''.join(b'\x00' + b'\x80\x40\xc0' * w for _ in range(h))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b''))


def perfect(deck):
    pos = {}
    for i, v in enumerate(deck):
        pos.setdefault(v, []).append(i)
    return [x for p in pos.values() for x in p]


# ---------------- موتور (بدون دیتابیس) ----------------
def test_engine_registered_with_required_identifiers():
    assert 'memory_images' in engine_keys()
    e = get_engine('memory_images')
    assert e.seed['slug'] == SLUG and e.asset_slots == 8 and e.score_direction == 'higher'


def test_deck_has_16_cards_8_unique_images_each_twice_and_is_deterministic():
    for i in range(1, 30):
        deck = mi._deck(sess(i))
        assert len(deck) == 16 and set(deck) == set(range(8))
        assert all(deck.count(x) == 2 for x in range(8))
        assert deck == mi._deck(sess(i))
    assert len({tuple(mi._deck(sess(i))) for i in range(1, 30)}) > 1  # دسته‌ها واقعاً تصادفی‌اند


def test_perfect_game_scores_1000_and_completes():
    s = sess(3)
    out = mi._evaluate(s, {'flips': perfect(mi._deck(s))}, None, 16 * 1000)
    assert out.result == 'completed' and out.score == 1000


def _game_with_misses(s, misses):
    """بازی کامل با تعداد مشخصی حرکت اشتباه (دو کارت نامتناظر)."""
    deck, flips, matched = mi._deck(s), [], set()
    pairs = {}
    for i, v in enumerate(deck):
        pairs.setdefault(v, []).append(i)
    keys = list(pairs)
    for m in range(misses):
        a, b = pairs[keys[0]][0], pairs[keys[1]][0]
        flips += [a, b]
    for v in keys:
        flips += pairs[v]
    return flips


def test_moves_counting_and_score_decreases_with_each_miss():
    s = sess(4)
    scores = []
    for misses in range(0, 6):
        flips = _game_with_misses(s, misses)
        out = mi._evaluate(s, {'flips': flips}, None, 10 ** 6)
        assert out.score == 1000 - 50 * misses and len(flips) // 2 == 8 + misses
        scores.append(out.score)
    assert scores == sorted(scores, reverse=True)
    assert mi.score_for(8) == 1000 and mi.score_for(10 ** 4) == mi.MIN_SCORE


def test_incomplete_or_invalid_reports_are_rejected():
    s = sess(5)
    good = perfect(mi._deck(s))
    bad_reports = [None, {}, {'flips': 'x'}, {'flips': good[:-2]}, {'flips': good[:-1]},
                   {'flips': good + [0]}, {'flips': [0] * 16}, {'flips': good[:-1] + [99]},
                   {'flips': [True] * 16}, {'flips': good + [good[0], good[0]]}, {'flips': list(range(16))}]
    for report in bad_reports:
        with pytest.raises(EngineError):
            mi._evaluate(s, report, None, 10 ** 6)


def test_impossibly_fast_result_is_rejected():
    s = sess(6)
    with pytest.raises(EngineError):
        mi._evaluate(s, {'flips': perfect(mi._deck(s))}, None, 500)


def test_config_contains_signed_urls_not_base64(monkeypatch):
    monkeypatch.setattr(assets, '_secret', lambda: b'k' * 40)
    cfg = mi._config(sess(7), None)
    assert len(cfg['deck']) == 16 and len(cfg['images']) == 8
    for slot, url in enumerate(cfg['images']):
        assert url.startswith(f'/api/m/games/runtime-asset/7/{slot}?t=') and 'base64' not in url
        token = url.split('t=')[1].split('&')[0]
        assert assets.verify(7, slot, token) and not assets.verify(8, slot, token)
        assert not assets.verify(7, (slot + 1) % 8, token)


def test_runtime_markup_is_touch_friendly_and_has_no_embedded_images():
    html = mi.BODY + mi.CSS + mi.SCRIPT
    assert 'base64' not in html and 'fetch(' not in html and 'XMLHttpRequest' not in html
    assert 'object-fit:cover' in html and 'touch-action:manipulation' in html
    assert 'rotateY(180deg)' in html and 'aria-live' in html and 'repeat(4,1fr)' in html


# ---------------- اعتبارسنجی تصویر ----------------
def test_default_images_exist_and_are_valid():
    for slot in range(8):
        data, mime = assets.default_bytes('memory_images', slot)
        info = assets.inspect_image(data)
        assert mime == info['content_type'] == 'image/webp'


def test_inspect_accepts_png_and_rejects_bad_files():
    info = assets.inspect_image(png(200, 100))
    assert (info['content_type'], info['width'], info['height']) == ('image/png', 200, 100)
    for data, status in ((b'', 422), (b'GIF89a' + b'0' * 100, 415), (b'<svg xmlns="http://www.w3.org/2000/svg"/>', 415),
                         (png(10, 10), 422), (png(5000, 64)[:60] + b'0' * 10, 422),
                         (b'\xff\xd8\xff' + b'0' * 100, 422), (b'x' * (assets.MAX_IMAGE_BYTES + 1), 413)):
        with pytest.raises(assets.ImageError) as exc:
            assets.inspect_image(data)
        assert exc.value.status == status, (data[:12], exc.value.message)


# ---------------- یکپارچگی (نیازمند FastAPI/SQLAlchemy؛ با pytest کامل پروژه اجرا می‌شود) ----------------
def _prep(owner, *users):
    from tests.test_games_stage1 import open_game
    return open_game(owner, SLUG, *users)


def test_game_seeded_as_draft_and_hidden_until_published(owner, user_a):
    games = owner.get(f'{API}/admin/games').json()
    g = next(x for x in games if x['slug'] == SLUG)
    assert g['entry_point'] == 'memory_images' and g['publication_status'] == 'draft' and not g['is_active']
    assert g['asset_slots'] == 8
    assert all(x['slug'] != SLUG for x in user_a.get(f'{API}/library').json()['games'])
    assert user_a.get(f'{API}/games/{SLUG}').status_code == 404


def test_access_control_for_session_and_runtime(owner, user_a, user_b):
    from tests.test_games_stage1 import uid
    gid = _prep(owner, uid('a@example.com'))
    assert user_b.post(f'{API}/games/{gid}/sessions').status_code == 404
    sid = user_a.post(f'{API}/games/{gid}/sessions').json()['id']
    assert user_b.get(f'{API}/runtime/{SLUG}?session_id={sid}').status_code == 404
    page = user_a.get(f'{API}/runtime/{SLUG}?session_id={sid}')
    assert page.status_code == 200 and "img-src data: 'self'" in page.headers['content-security-policy']
    assert 'connect-src \'none\'' in page.headers['content-security-policy'] and 'base64' not in page.text


def test_other_games_keep_strict_img_csp(owner, user_a):
    from tests.test_games_stage1 import open_game, uid
    gid = open_game(owner, 'memory-cards', uid('a@example.com'))
    sid = user_a.post(f'{API}/games/{gid}/sessions').json()['id']
    csp = user_a.get(f'{API}/runtime/memory-cards?session_id={sid}').headers['content-security-policy']
    assert "img-src data:;" in csp and "'self'" not in csp.split('img-src')[1].split(';')[0]


def test_runtime_asset_needs_valid_token_and_active_session(owner, user_a):
    from tests.test_games_stage1 import uid
    gid = _prep(owner, uid('a@example.com'))
    sid = user_a.post(f'{API}/games/{gid}/sessions').json()['id']
    html = user_a.get(f'{API}/runtime/{SLUG}?session_id={sid}').text
    import html as H, json, re
    cfg = json.loads(H.unescape(re.search(r'data-config="([^"]*)"', html).group(1)))
    for slot, url in enumerate(cfg['images']):
        r = user_a.get(url)  # بدون وابستگی به کوکی: همان URL امضاشده
        assert r.status_code == 200 and r.headers['content-type'] == 'image/webp'
        assert r.headers['x-content-type-options'] == 'nosniff'
        assert user_a.get(url.split('?')[0] + '?t=' + 'a' * 40).status_code == 404
        assert user_a.get(url.split('?')[0] + '?').status_code == 404
    assert user_a.get(f'{API}/runtime-asset/{sid}/8?t=' + 'a' * 40).status_code == 404
    user_a.patch(f'{API}/sessions/{sid}', json={'action': 'abandon'})
    assert user_a.get(cfg['images'][0]).status_code == 404  # Session بسته شد → تصویر در دسترس نیست


def test_admin_upload_replace_preview_delete_and_validation(owner, user_a):
    gid = _prep(owner)
    base = f'{API}/admin/games/{gid}/assets'
    data = owner.get(base).json()
    assert data['slots'] == 8 and all(a['source'] == 'default' for a in data['assets'])
    r = owner.put(f'{base}/2', files={'file': ('a.png', png(300, 200), 'image/png')}, data={'label': 'سفارشی'})
    assert r.status_code == 200, r.text
    assert r.json()['source'] == 'custom' and (r.json()['width'], r.json()['height']) == (300, 200)
    pv = owner.get(f'{base}/2/preview')
    assert pv.status_code == 200 and pv.headers['content-type'] == 'image/png' and pv.content == png(300, 200)
    # جایگزینی + رد فایل‌های نامعتبر (نوع واقعی از signature، نه Content-Type کلاینت)
    assert owner.put(f'{base}/2', files={'file': ('b.png', png(100, 100), 'image/png')}).status_code == 200
    assert owner.get(f'{base}/2/preview').content == png(100, 100)
    for body, ctype, code in ((b'GIF89a' + b'0' * 99, 'image/png', 415), (b'<svg/>', 'image/svg+xml', 415),
                              (png(20, 20), 'image/png', 422), (b'', 'image/png', 422),
                              (b'0' * (assets.MAX_IMAGE_BYTES + 5), 'image/png', 413)):
        assert owner.put(f'{base}/3', files={'file': ('x', body, ctype)}).status_code == code
    assert owner.put(f'{base}/8', files={'file': ('a.png', png(), 'image/png')}).status_code == 404
    assert owner.delete(f'{base}/2').json()['source'] == 'default'
    assert owner.delete(f'{base}/2').status_code == 404
    # فقط مالک
    for call in (lambda: user_a.get(base), lambda: user_a.put(f'{base}/1', files={'file': ('a.png', png(), 'image/png')}),
                 lambda: user_a.delete(f'{base}/1'), lambda: user_a.get(f'{base}/1/preview')):
        assert call().status_code == 403
    # CSRF سراسری برقرار است
    assert owner.put(f'{base}/1', csrf=False, files={'file': ('a.png', png(), 'image/png')}).status_code == 403


def test_assets_rejected_for_games_without_configurable_images(owner):
    games = owner.get(f'{API}/admin/games').json()
    other = next(g for g in games if g['slug'] == 'memory-cards')
    assert owner.get(f'{API}/admin/games/{other["id"]}/assets').status_code == 409


def test_custom_image_is_served_to_session_and_full_flow_updates_statistics(owner, user_a):
    from sqlalchemy import select
    from app.core import db as dbm
    from app.modules.impl.games.models import GameSession, GameStatistics
    from tests.test_games_stage1 import backdate, uid
    gid = _prep(owner, uid('a@example.com'))
    owner.put(f'{API}/admin/games/{gid}/assets/0', files={'file': ('a.png', png(90, 90), 'image/png')})
    sid = user_a.post(f'{API}/games/{gid}/sessions').json()['id']
    import html as H, json, re
    cfg = json.loads(H.unescape(re.search(r'data-config="([^"]*)"', user_a.get(f'{API}/runtime/{SLUG}?session_id={sid}').text).group(1)))
    assert user_a.get(cfg['images'][0]).content == png(90, 90)
    backdate(sid, seconds=200)
    db = dbm.SessionLocal()
    try:
        deck = mi._deck(db.get(GameSession, sid))
    finally:
        db.close()
    assert deck == cfg['deck']
    fin = user_a.post(f'{API}/sessions/{sid}/finish', json={'report': {'flips': perfect(deck)}, 'score': 99999})
    assert fin.status_code == 200, fin.text
    assert fin.json()['score'] == 1000 and fin.json()['result'] == 'completed'
    assert fin.json()['statistics']['best_score'] == 1000 and fin.json()['statistics']['total_sessions'] == 1
    assert user_a.post(f'{API}/sessions/{sid}/finish', json={'report': {'flips': perfect(deck)}}).status_code == 409
    hist = user_a.get(f'{API}/history').json()
    assert hist[0]['game_slug'] == SLUG and hist[0]['score'] == 1000
    # پس از اتمام Session، تصویر دیگر قابل دریافت نیست
    assert user_a.get(cfg['images'][0]).status_code == 404
    # نتیجهٔ ناقص رد و Session خراب نمی‌شود
    sid2 = user_a.post(f'{API}/games/{gid}/sessions').json()['id']
    backdate(sid2, seconds=200)
    assert user_a.post(f'{API}/sessions/{sid2}/finish', json={'report': {'flips': [0, 1]}}).status_code == 422
    assert user_a.patch(f'{API}/sessions/{sid2}', json={'action': 'pause'}).status_code == 200
    assert user_a.patch(f'{API}/sessions/{sid2}', json={'action': 'resume'}).status_code == 200
