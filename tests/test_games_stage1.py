"""مرحلهٔ ۱ ماژول بازی: رجیستری موتورها، SDK/چرخهٔ عمر، بازی دوز، مکث/ادامه و پاک‌سازی Session."""
from datetime import timedelta
from sqlalchemy import select
from app.core import db as dbm
from app.core.db import utcnow
from app.modules.impl.games.models import Game, GameSession
from app.users.models import User

API = '/api/m/games'


def uid(email):
    db = dbm.SessionLocal()
    try:
        return db.scalar(select(User.id).where(User.email == email))
    finally:
        db.close()


def open_game(owner, slug, *users):
    games = owner.get(f'{API}/admin/games').json()
    game = next(g for g in games if g['slug'] == slug)
    assert owner.post(f"{API}/admin/games/{game['id']}/publish").status_code == 200
    assert owner.post(f"{API}/admin/games/{game['id']}/activate").status_code == 200
    if users:
        r = owner.post(f"{API}/admin/games/{game['id']}/access", json={'user_ids': list(users), 'expires_at': None})
        assert r.status_code == 200, r.text
    return game['id']


def backdate(session_id, **delta):
    db = dbm.SessionLocal()
    try:
        row = db.get(GameSession, session_id)
        row.started_at = utcnow() - timedelta(**delta)
        db.commit()
    finally:
        db.close()


WIN_MOVES = [0, 3, 1, 4, 2]            # X ردیف بالا را کامل می‌کند
LOSS_MOVES = [0, 4, 1, 2, 8, 6]        # O قطر ۲-۴-۶ را کامل می‌کند
DRAW_MOVES = [0, 1, 2, 4, 3, 5, 7, 6, 8]


def test_second_game_is_seeded_as_draft_and_registered(owner, user_a):
    games = owner.get(f'{API}/admin/games').json()
    ttt = next(g for g in games if g['slug'] == 'tic-tac-toe')
    assert ttt['entry_point'] == 'tictactoe'
    assert ttt['publication_status'] == 'draft' and not ttt['is_active']
    assert ttt['score_direction'] == 'higher'
    assert user_a.get(f'{API}/library').json()['games'] == []
    points = owner.get(f'{API}/admin/entrypoints')
    assert points.status_code == 200
    assert {p['key'] for p in points.json()} >= {'reaction', 'tictactoe'}
    assert user_a.get(f'{API}/admin/entrypoints').status_code == 403


def test_unknown_entry_point_is_rejected(owner):
    r = owner.post(f'{API}/admin/games', json={'slug': 'evil', 'name': 'بازی ناشناخته', 'entry_point': 'os_system'})
    assert r.status_code == 422


def test_score_direction_comes_from_engine_not_client(owner):
    r = owner.post(f'{API}/admin/games', json={'slug': 'ttt-two', 'name': 'دوز دوم',
                                               'entry_point': 'tictactoe', 'score_direction': 'lower'})
    assert r.status_code == 201, r.text
    assert r.json()['score_direction'] == 'higher'


def test_tictactoe_server_replays_moves_and_scores(owner, user_a):
    gid = open_game(owner, 'tic-tac-toe', uid('a@example.com'))
    sid = user_a.post(f'{API}/games/{gid}/sessions').json()['id']
    # بازی ناقص / داده نامعتبر → ۴۲۲ و Session همچنان فعال می‌ماند.
    backdate(sid, seconds=60)
    assert user_a.post(f'{API}/sessions/{sid}/finish').status_code == 422
    assert user_a.post(f'{API}/sessions/{sid}/finish', json={'report': {'moves': [0, 1, 3, 2, 8]}}).status_code == 422
    assert user_a.post(f'{API}/sessions/{sid}/finish', json={'report': {'moves': [0, 0, 1, 2, 3]}}).status_code == 422
    assert user_a.post(f'{API}/sessions/{sid}/finish', json={'report': {'moves': [0, 3, 1, 4, 2, 5]}}).status_code == 422
    # امتیاز/نتیجهٔ جعلی کلاینت نادیده گرفته می‌شود؛ فقط بازپخش حرکت‌ها ملاک است.
    done = user_a.post(f'{API}/sessions/{sid}/finish',
                       json={'report': {'moves': LOSS_MOVES}, 'score': 100, 'result': 'win'})
    assert done.status_code == 200, done.text
    body = done.json()
    assert body['result'] == 'loss' and body['score'] == 0
    assert body['score_unit'] == 'امتیاز' and body['outcome']['title']
    # دور دوم: برد؛ best_score با جهت «higher» به‌روز می‌شود.
    sid2 = user_a.post(f'{API}/games/{gid}/sessions').json()['id']
    backdate(sid2, seconds=60)
    won = user_a.post(f'{API}/sessions/{sid2}/finish', json={'report': {'moves': WIN_MOVES}}).json()
    assert won['result'] == 'win' and won['score'] == 100
    assert won['statistics']['best_score'] == 100 and won['statistics']['total_sessions'] == 2
    sid3 = user_a.post(f'{API}/games/{gid}/sessions').json()['id']
    backdate(sid3, seconds=60)
    drew = user_a.post(f'{API}/sessions/{sid3}/finish', json={'report': {'moves': DRAW_MOVES}}).json()
    assert drew['result'] == 'draw' and drew['score'] == 40 and drew['statistics']['best_score'] == 100


def test_tictactoe_rejects_implausibly_fast_report(owner, user_a):
    gid = open_game(owner, 'tic-tac-toe', uid('a@example.com'))
    sid = user_a.post(f'{API}/games/{gid}/sessions').json()['id']
    # Session همین الان شروع شده؛ ۳ حرکت انسان در چند میلی‌ثانیه معتبر نیست.
    assert user_a.post(f'{API}/sessions/{sid}/finish', json={'report': {'moves': WIN_MOVES}}).status_code == 422


def test_report_cannot_be_used_across_users(owner, user_a, user_b):
    gid = open_game(owner, 'tic-tac-toe', uid('a@example.com'), uid('b@example.com'))
    sid = user_a.post(f'{API}/games/{gid}/sessions').json()['id']
    backdate(sid, seconds=60)
    assert user_b.post(f'{API}/sessions/{sid}/finish', json={'report': {'moves': WIN_MOVES}}).status_code == 404


def test_pause_resume_blocks_finish_while_paused(owner, user_a):
    gid = open_game(owner, 'tic-tac-toe', uid('a@example.com'))
    sid = user_a.post(f'{API}/games/{gid}/sessions').json()['id']
    backdate(sid, seconds=60)
    assert user_a.patch(f'{API}/sessions/{sid}', json={'action': 'pause'}).json()['status'] == 'paused'
    assert user_a.patch(f'{API}/sessions/{sid}', json={'action': 'pause'}).status_code == 409
    assert user_a.post(f'{API}/sessions/{sid}/finish', json={'report': {'moves': WIN_MOVES}}).status_code == 409
    assert user_a.patch(f'{API}/sessions/{sid}', json={'action': 'resume'}).json()['status'] == 'started'
    assert user_a.post(f'{API}/sessions/{sid}/finish', json={'report': {'moves': WIN_MOVES}}).status_code == 200


def test_starting_new_session_abandons_previous_active_one(owner, user_a):
    gid = open_game(owner, 'tic-tac-toe', uid('a@example.com'))
    first = user_a.post(f'{API}/games/{gid}/sessions').json()['id']
    second = user_a.post(f'{API}/games/{gid}/sessions').json()['id']
    db = dbm.SessionLocal()
    try:
        assert db.get(GameSession, first).status == 'abandoned'
        assert db.get(GameSession, second).status == 'started'
    finally:
        db.close()
    # Session رهاشده دیگر runtime ندارد.
    assert user_a.get(f'{API}/runtime/tic-tac-toe?session_id={first}').status_code == 404


def test_stale_sessions_are_expired_by_owner_cleanup(owner, user_a):
    gid = open_game(owner, 'tic-tac-toe', uid('a@example.com'))
    sid = user_a.post(f'{API}/games/{gid}/sessions').json()['id']
    backdate(sid, hours=7)
    assert user_a.post(f'{API}/admin/sessions/cleanup').status_code == 403
    assert owner.post(f'{API}/admin/sessions/cleanup').json() == {'expired': 1}
    db = dbm.SessionLocal()
    try:
        row = db.get(GameSession, sid)
        assert row.status == 'abandoned' and row.result == 'expired'
    finally:
        db.close()
    assert owner.post(f'{API}/admin/sessions/cleanup').json() == {'expired': 0}


def test_entry_point_cannot_change_after_history_exists(owner, user_a):
    gid = open_game(owner, 'tic-tac-toe', uid('a@example.com'))
    sid = user_a.post(f'{API}/games/{gid}/sessions').json()['id']
    backdate(sid, seconds=60)
    assert user_a.post(f'{API}/sessions/{sid}/finish', json={'report': {'moves': WIN_MOVES}}).status_code == 200
    r = owner.patch(f'{API}/admin/games/{gid}', json={'entry_point': 'reaction'})
    assert r.status_code == 409


def test_tictactoe_runtime_uses_shared_sdk_and_same_csp(owner, user_a):
    gid = open_game(owner, 'tic-tac-toe', uid('a@example.com'))
    start = user_a.post(f'{API}/games/{gid}/sessions').json()
    r = user_a.get(start['runtime_url'])
    assert r.status_code == 200
    csp = r.headers['content-security-policy']
    assert "connect-src 'none'" in csp and "frame-ancestors 'self'" in csp and "default-src 'none'" in csp
    assert 'unsafe-inline' not in csp and 'unsafe-eval' not in csp
    assert 'GameSDK' in r.text and 'game:pause' in r.text and 'game:destroy' in r.text
    assert 'document.cookie' not in r.text and 'fetch(' not in r.text
    assert r.headers['cache-control'] == 'no-store'


def test_memory_game_server_rebuilds_deck_and_scores(owner, user_a):
    from app.modules.impl.games.engines.memory import _deck
    gid = open_game(owner, 'memory-cards', uid('a@example.com'))
    sid = user_a.post(f'{API}/games/{gid}/sessions').json()['id']
    cfg_page = user_a.get(f'{API}/runtime/memory-cards?session_id={sid}')
    assert cfg_page.status_code == 200 and 'GameSDK' in cfg_page.text
    backdate(sid, seconds=120)
    db = dbm.SessionLocal()
    try:
        deck = _deck(db.get(GameSession, sid))
    finally:
        db.close()
    pos = {}
    for i, v in enumerate(deck):
        pos.setdefault(v, []).append(i)
    perfect = [x for p in pos.values() for x in p]
    assert user_a.post(f'{API}/sessions/{sid}/finish', json={'report': {'flips': perfect[:-2]}}).status_code == 422
    done = user_a.post(f'{API}/sessions/{sid}/finish', json={'report': {'flips': perfect}, 'score': 5})
    assert done.status_code == 200, done.text
    assert done.json()['score'] == 1000 and done.json()['result'] == 'completed'
