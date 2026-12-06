from datetime import timedelta
from sqlalchemy import select
from app.core import db as dbm
from app.core.db import utcnow
from app.modules.impl.games.models import Game, GameAccessGrant, GameSession, GameStatistics
from app.modules.models import Module


def seeded_game(owner):
    games = owner.get('/api/m/games/admin/games')
    assert games.status_code == 200, games.text
    game = next(g for g in games.json() if g['slug'] == 'reaction-challenge')
    assert owner.post(f"/api/m/games/admin/games/{game['id']}/publish").status_code == 200
    assert owner.post(f"/api/m/games/admin/games/{game['id']}/activate").status_code == 200
    return game['id']


def grant(owner, game_id, *users, expires_at=None):
    return owner.post(f'/api/m/games/admin/games/{game_id}/access',
                      json={'user_ids': [u for u in users], 'expires_at': expires_at})


def test_games_module_is_registered_and_seeded(owner, user_a):
    modules = owner.get('/api/admin/modules').json()
    item = next(m for m in modules if m['key'] == 'games')
    assert item['implemented'] is True
    assert item['is_active'] is True
    catalog = owner.get('/api/m/games/admin/games')
    assert catalog.status_code == 200
    assert any(g['slug'] == 'reaction-challenge' and g['publication_status'] == 'draft'
               and not g['is_active'] for g in catalog.json())
    # پیش‌نویس به کتابخانهٔ کاربر افشا نمی‌شود.
    assert user_a.get('/api/m/games/library').status_code == 200
    assert user_a.get('/api/m/games/library').json()['games'] == []


def test_user_cannot_create_or_manage_games(owner, user_a):
    response = user_a.post('/api/m/games/admin/games', json={'slug': 'bad', 'name': 'غیرمجاز'})
    assert response.status_code == 403
    assert user_a.get('/api/m/games/admin/games').status_code == 403


def test_games_write_endpoints_keep_platform_csrf_protection(owner):
    response = owner.post('/api/m/games/admin/games', csrf=False,
                          json={'slug': 'csrf-check', 'name': 'تست CSRF'})
    assert response.status_code == 403


def test_publication_activation_and_game_grant_are_separate(owner, user_a):
    game_id = seeded_game(owner)
    # انتشار به‌تنهایی دسترسی ایجاد نمی‌کند.
    assert user_a.get('/api/m/games/library').json()['games'] == []
    assert user_a.get('/api/m/games/games/reaction-challenge').status_code == 404
    # حالت «همه کاربران» مستقل از انتشار است و فقط پس از فعال‌سازی معتبر می‌شود.
    assert owner.patch(f'/api/m/games/admin/games/{game_id}', json={'availability_mode': 'all'}).status_code == 200
    assert len(user_a.get('/api/m/games/games').json()) == 1
    assert owner.post(f'/api/m/games/admin/games/{game_id}/disable').status_code == 200
    assert user_a.get('/api/m/games/games/reaction-challenge').status_code == 404
    assert owner.post(f'/api/m/games/admin/games/{game_id}/activate').status_code == 200


def test_selected_access_and_multiple_user_grants(owner, user_a, user_b):
    game_id = seeded_game(owner)
    denied = user_a.get('/api/m/games/games/reaction-challenge')
    assert denied.status_code == 404
    db = dbm.SessionLocal()
    try:
        from app.users.models import User
        uid_a = db.scalar(select(User.id).where(User.email == 'a@example.com'))
        uid_b = db.scalar(select(User.id).where(User.email == 'b@example.com'))
    finally:
        db.close()
    response = grant(owner, game_id, uid_a, uid_b)
    assert response.status_code == 200, response.text
    assert len(user_a.get('/api/m/games/games').json()) == 1
    assert len(user_b.get('/api/m/games/games').json()) == 1
    session = user_a.post(f'/api/m/games/games/{game_id}/sessions')
    assert session.status_code == 201
    assigned = owner.get(f'/api/m/games/admin/games/{game_id}/access')
    assert assigned.status_code == 200
    assert {row['user_id'] for row in assigned.json()} == {uid_a, uid_b}
    revoked = owner.delete(f'/api/m/games/admin/games/{game_id}/access/{uid_a}')
    assert revoked.status_code == 200
    assigned_after_revoke = owner.get(f'/api/m/games/admin/games/{game_id}/access').json()
    assert next(row for row in assigned_after_revoke if row['user_id'] == uid_a)['is_active'] is False
    assert user_a.get('/api/m/games/games/reaction-challenge').status_code == 404
    # حتی بعد از revoke، کاربر فقط می‌تواند Session خودش را abandon کند.
    assert user_a.patch(f"/api/m/games/sessions/{session.json()['id']}", json={'action': 'abandon'}).status_code == 200
    assert user_b.get('/api/m/games/games/reaction-challenge').status_code == 200


def test_expired_access_grant_is_denied(owner, user_a):
    game_id = seeded_game(owner)
    db = dbm.SessionLocal()
    try:
        from app.users.models import User
        uid = db.scalar(select(User.id).where(User.email == 'a@example.com'))
        db.add(GameAccessGrant(user_id=uid, game_id=game_id, granted_by=None,
                               granted_at=utcnow() - timedelta(days=2),
                               expires_at=utcnow() - timedelta(seconds=1), is_active=True))
        db.commit()
    finally:
        db.close()
    assert user_a.get('/api/m/games/games/reaction-challenge').status_code == 404


def test_module_deactivation_blocks_game_api_without_deleting_game(owner, user_a):
    game_id = seeded_game(owner)
    module = owner.get('/api/admin/modules').json()
    games_module = next(x for x in module if x['key'] == 'games')
    assert owner.patch(f"/api/admin/modules/{games_module['id']}", json={'is_active': False}).status_code == 200
    assert user_a.get('/api/m/games/library').status_code == 403
    db = dbm.SessionLocal()
    try:
        assert db.get(Game, game_id) is not None
    finally:
        db.close()
    assert owner.patch(f"/api/admin/modules/{games_module['id']}", json={'is_active': True}).status_code == 200


def test_session_ownership_server_timed_score_and_statistics_isolation(owner, user_a, user_b):
    game_id = seeded_game(owner)
    db = dbm.SessionLocal()
    try:
        from app.users.models import User
        uid_a = db.scalar(select(User.id).where(User.email == 'a@example.com'))
        uid_b = db.scalar(select(User.id).where(User.email == 'b@example.com'))
    finally:
        db.close()
    assert grant(owner, game_id, uid_a, uid_b).status_code == 200
    created = user_a.post(f'/api/m/games/games/{game_id}/sessions')
    assert created.status_code == 201, created.text
    sid = created.json()['id']
    # کاربر دوم حتی با دسترسی به همان بازی نمی‌تواند جلسهٔ کاربر اول را بخواند یا تمام کند.
    assert user_b.post(f'/api/m/games/sessions/{sid}/finish').status_code == 404
    assert user_b.get('/api/m/games/statistics').json()['total_games_played'] == 0
    db = dbm.SessionLocal()
    try:
        session = db.get(GameSession, sid)
        session.challenge_ready_at = utcnow() - timedelta(milliseconds=400)
        db.commit()
    finally:
        db.close()
    # مقدار جعلی ارسالی از مرورگر نادیده گرفته می‌شود؛ امتیاز از ساعت سرور محاسبه می‌شود.
    finished = user_a.post(f'/api/m/games/sessions/{sid}/finish', json={'score': 999999999})
    assert finished.status_code == 200, finished.text
    result = finished.json()
    assert result['result'] == 'completed'
    assert 0 <= result['score'] < 120000
    assert user_a.get('/api/m/games/statistics').json()['total_games_played'] == 1
    assert user_b.get('/api/m/games/statistics').json()['total_games_played'] == 0
    owner_stats = owner.get('/api/m/games/admin/statistics').json()
    reaction_stats = next(row for row in owner_stats['per_game'] if row['game_id'] == game_id)
    assert reaction_stats['sessions'] == 1
    assert user_a.post(f'/api/m/games/sessions/{sid}/finish').status_code == 409


def test_favorites_are_private_per_user(owner, user_a, user_b):
    game_id = seeded_game(owner)
    db = dbm.SessionLocal()
    try:
        from app.users.models import User
        uid_a = db.scalar(select(User.id).where(User.email == 'a@example.com'))
        uid_b = db.scalar(select(User.id).where(User.email == 'b@example.com'))
    finally:
        db.close()
    assert grant(owner, game_id, uid_a, uid_b).status_code == 200
    assert user_a.post(f'/api/m/games/favorites/{game_id}').status_code == 201
    assert len(user_a.get('/api/m/games/favorites').json()) == 1
    assert user_b.get('/api/m/games/favorites').json() == []
    assert user_b.delete(f'/api/m/games/favorites/{game_id}').status_code == 200
    assert len(user_a.get('/api/m/games/favorites').json()) == 1


def test_runtime_is_sandboxed_and_has_restrictive_csp(owner, user_a):
    game_id = seeded_game(owner)
    db = dbm.SessionLocal()
    try:
        from app.users.models import User
        uid = db.scalar(select(User.id).where(User.email == 'a@example.com'))
    finally:
        db.close()
    assert grant(owner, game_id, uid).status_code == 200
    start = user_a.post(f'/api/m/games/games/{game_id}/sessions').json()
    response = user_a.get(start['runtime_url'])
    assert response.status_code == 200
    assert "connect-src 'none'" in response.headers['content-security-policy']
    assert "frame-ancestors 'self'" in response.headers['content-security-policy']
    assert response.headers['x-frame-options'] == 'SAMEORIGIN'
    assert 'document.cookie' not in response.text
    assert 'game:init' in response.text
    assert "event.key === 'Enter'" in response.text


def test_owner_can_create_edit_archive_and_only_delete_without_history(owner):
    created = owner.post('/api/m/games/admin/games', json={
        'slug': 'reaction-demo-2', 'name': 'بازی آزمایشی', 'description': 'توضیح',
        'instructions': 'راهنما', 'category': 'تست', 'entry_point': 'reaction',
        'supported_devices': ['android', 'desktop'], 'display_order': 5,
        'score_direction': 'lower'
    })
    assert created.status_code == 201, created.text
    gid = created.json()['id']
    edited = owner.patch(f'/api/m/games/admin/games/{gid}', json={'name': 'بازی ویرایش‌شده'})
    assert edited.status_code == 200 and edited.json()['name'] == 'بازی ویرایش‌شده'
    assert owner.post(f'/api/m/games/admin/games/{gid}/archive').status_code == 200
    assert owner.delete(f'/api/m/games/admin/games/{gid}').status_code == 200


def test_rate_limit_on_session_creation(owner, user_a):
    game_id = seeded_game(owner)
    db = dbm.SessionLocal()
    try:
        from app.users.models import User
        uid = db.scalar(select(User.id).where(User.email == 'a@example.com'))
    finally:
        db.close()
    assert grant(owner, game_id, uid).status_code == 200
    statuses = [user_a.post(f'/api/m/games/games/{game_id}/sessions').status_code for _ in range(13)]
    assert statuses[:12] == [201] * 12
    assert statuses[12] == 429
