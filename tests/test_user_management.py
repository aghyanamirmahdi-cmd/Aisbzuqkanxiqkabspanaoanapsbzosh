from datetime import timedelta

from app.core import db as dbm
from app.core.db import utcnow
from app.modules.models import Entitlement, Module
from app.modules.impl.question_bank.models import QBUserAccess
from app.users.models import User


def _create(owner, **overrides):
    body = {"email": "managed@example.com", "name": "Managed User", "generate_password": True,
            "modules": [{"module_key": "anki", "days": 14}]}
    body.update(overrides)
    return owner.post('/api/admin/users', json=body)


def test_owner_creates_managed_user_with_one_time_password(owner, new_client):
    created = _create(owner)
    assert created.status_code == 201, created.text
    data = created.json()
    assert data['temporary_password'] and data['must_change_password'] is True
    assert 'password_hash' not in created.text

    db = dbm.SessionLocal()
    try:
        user = db.query(User).filter_by(email='managed@example.com').one()
        assert user.module_access_managed is True
        assert user.must_change_password is True
        assert user.password_hash != data['temporary_password']
    finally:
        db.close()

    user_client = new_client()
    assert user_client.login('managed@example.com', data['temporary_password']).status_code == 200
    assert user_client.get('/api/me/notes').status_code == 403  # تغییر رمز اجباری است.
    assert user_client.get('/api/modules').status_code == 403  # تا پیش از تغییر رمز، حتی فهرست ماژول‌ها بسته است.
    assert user_client.get('/api/m/anki/decks').status_code == 403  # مسیر مستقیم API هم بسته است.
    changed = user_client.post('/api/auth/change-password', json={
        'current_password': data['temporary_password'], 'new_password': 'New-Password-8899'
    })
    assert changed.status_code == 200, changed.text
    modules = user_client.get('/api/modules').json()
    assert [m['key'] for m in modules] == ['anki']
    assert user_client.get('/api/m/anki/decks').status_code == 200
    assert user_client.get('/api/question-bank/bootstrap').status_code == 200
    assert user_client.get('/api/question-bank/bootstrap').json()['enabled'] is False


def test_question_bank_grant_and_revoke_syncs_qb_user_access(owner, new_client):
    created = owner.post('/api/admin/users', json={
        'email': 'qb-managed@example.com', 'name': 'QB Managed', 'generate_password': True,
        'modules': [{'module_key': 'question_bank', 'days': 30}]
    })
    assert created.status_code == 201, created.text
    data = created.json()
    c = new_client(); assert c.login('qb-managed@example.com', data['temporary_password']).status_code == 200
    assert c.post('/api/auth/change-password', json={
        'current_password': data['temporary_password'], 'new_password': 'New-Password-8899'
    }).status_code == 200
    assert c.get('/api/question-bank/bootstrap').json()['enabled'] is True

    uid = data['id']
    revoked = owner.put(f'/api/admin/users/{uid}/modules', json={'items': []})
    assert revoked.status_code == 200, revoked.text
    db = dbm.SessionLocal()
    try:
        row = db.query(QBUserAccess).filter_by(user_id=uid).one()
        assert row.enabled is False
    finally:
        db.close()
    assert c.get('/api/question-bank/bootstrap').json()['enabled'] is False
    assert c.get('/api/question-bank/dashboard').status_code == 403


def test_revoke_grant_does_not_remove_purchase(owner, new_client):
    created = _create(owner, email='purchase-kept@example.com')
    assert created.status_code == 201
    uid = created.json()['id']
    db = dbm.SessionLocal()
    try:
        user = db.query(User).filter_by(id=uid).one()
        module = db.query(Module).filter_by(key='anki').one()
        module.is_paid = True
        db.add(Entitlement(user_id=uid, module_id=module.id, source='purchase', expires_at=utcnow() + timedelta(days=30)))
        db.commit()
    finally:
        db.close()
    assert owner.put(f'/api/admin/users/{uid}/modules', json={'items': []}).status_code == 200
    user_client = new_client(); assert user_client.login('purchase-kept@example.com', created.json()['temporary_password']).status_code == 200
    user_client.post('/api/auth/change-password', json={
        'current_password': created.json()['temporary_password'], 'new_password': 'New-Password-8899'
    })
    assert user_client.get('/api/m/anki/decks').status_code == 200
    db = dbm.SessionLocal()
    try:
        assert db.query(Entitlement).filter_by(user_id=uid, source='purchase').count() == 1
        assert db.query(Entitlement).filter_by(user_id=uid, source='grant').count() == 0
    finally:
        db.close()


def test_expired_managed_grant_is_denied(owner, new_client):
    created = _create(owner, email='expired-managed@example.com')
    uid = created.json()['id']
    db = dbm.SessionLocal()
    try:
        grant = db.query(Entitlement).filter_by(user_id=uid, source='grant').one()
        grant.expires_at = utcnow() - timedelta(seconds=1)
        db.commit()
    finally:
        db.close()
    c = new_client(); assert c.login('expired-managed@example.com', created.json()['temporary_password']).status_code == 200
    c.post('/api/auth/change-password', json={
        'current_password': created.json()['temporary_password'], 'new_password': 'New-Password-8899'
    })
    assert c.get('/api/m/anki/decks').status_code == 403
    assert c.get('/api/modules').json() == []


def test_managed_user_management_api_is_owner_only(owner, user_a):
    payload = {'email': 'denied@example.com', 'name': 'No', 'generate_password': True}
    assert user_a.post('/api/admin/users', json=payload).status_code == 403
    uid = user_a.get('/api/auth/me').json()['user']['id']
    assert user_a.get(f'/api/admin/users/{uid}/modules').status_code == 403
    created = owner.get('/api/admin/users?page=1&page_size=10')
    assert created.status_code == 200 and 'items' in created.json() and 'total_pages' in created.json()


def test_copy_template_and_bulk_renew(owner):
    a = owner.post('/api/admin/users', json={
        'email': 'template-a@example.com', 'name': 'Template A', 'generate_password': True,
        'modules': [{'module_key': 'anki', 'days': 20}, {'module_key': 'mindtrack', 'days': None}]
    }).json()
    b = owner.post('/api/admin/users', json={
        'email': 'template-b@example.com', 'name': 'Template B', 'generate_password': True, 'modules': []
    }).json()
    rows = owner.get(f"/api/admin/users/{a['id']}/modules").json()['modules']
    items = [{'module_key': x['module_key'], 'days': 20 if x['module_key'] == 'anki' else None}
             for x in rows if x['assigned'] or x['grant_exists']]
    templ = owner.post('/api/admin/module-access-templates', json={'name': 'قالب پژوهشی', 'items': items})
    assert templ.status_code == 201, templ.text
    applied = owner.post(f"/api/admin/users/{b['id']}/apply-template/{templ.json()['id']}")
    assert applied.status_code == 200 and set(applied.json()['granted']) == {'anki', 'mindtrack'}

    copied = owner.post(f"/api/admin/users/{b['id']}/copy-modules", json={'source_user_id': a['id']})
    assert copied.status_code == 200
    renewed = owner.post('/api/admin/users/bulk-renew', json={
        'user_ids': [a['id'], b['id']], 'module_keys': ['anki'], 'days': 30, 'extend_existing': True
    })
    assert renewed.status_code == 200 and renewed.json()['users'] == 2
    assert owner.get(f"/api/admin/users/{b['id']}/history").status_code == 200


def test_reset_password_invalidates_sessions_and_forces_rotation(owner, new_client):
    created = _create(owner, email='reset-managed@example.com')
    uid = created.json()['id']
    c = new_client(); assert c.login('reset-managed@example.com', created.json()['temporary_password']).status_code == 200
    # Complete the initial required rotation.
    assert c.post('/api/auth/change-password', json={
        'current_password': created.json()['temporary_password'], 'new_password': 'First-New-Password-8899'
    }).status_code == 200
    assert c.get('/api/me/notes').status_code == 200

    reset = owner.post(f'/api/admin/users/{uid}/reset-password')
    assert reset.status_code == 200 and reset.json()['temporary_password']
    assert c.get('/api/auth/me').status_code == 401
    fresh = new_client(); assert fresh.login('reset-managed@example.com', reset.json()['temporary_password']).status_code == 200
    assert fresh.get('/api/me/notes').status_code == 403
    assert fresh.post('/api/auth/change-password', json={
        'current_password': reset.json()['temporary_password'], 'new_password': 'Second-New-Password-8899'
    }).status_code == 200
    assert fresh.get('/api/me/notes').status_code == 200


def test_force_logout_and_owner_target_protection(owner, user_a):
    uid = user_a.get('/api/auth/me').json()['user']['id']
    assert owner.post(f'/api/admin/users/{uid}/force-logout').status_code == 200
    assert user_a.get('/api/auth/me').status_code == 401
    owner_id = owner.get('/api/auth/me').json()['user']['id']
    assert owner.post(f'/api/admin/users/{owner_id}/reset-password').status_code == 403
    assert owner.get(f'/api/admin/users/{owner_id}/modules').status_code == 403


def test_user_creation_ignores_attempt_to_escalate_role(owner):
    created = owner.post('/api/admin/users', json={
        'email': 'not-owner@example.com', 'name': 'No owner', 'role': 'owner', 'generate_password': True
    })
    assert created.status_code == 201
    assert created.json()['role'] == 'user'
    db = dbm.SessionLocal()
    try:
        row = db.query(User).filter_by(email='not-owner@example.com').one()
        assert row.role == 'user'
    finally:
        db.close()


def test_duplicate_email_is_rejected_and_user_list_sort_fields_are_available(owner):
    first = _create(owner, email='duplicate-managed@example.com')
    assert first.status_code == 201
    second = owner.post('/api/admin/users', json={
        'email': 'duplicate-managed@example.com', 'name': 'Duplicate', 'generate_password': True
    })
    assert second.status_code == 409
    for sort in ('created_at', 'last_login_at', 'name', 'email'):
        response = owner.get(f'/api/admin/users?sort={sort}&direction=asc')
        assert response.status_code == 200, response.text
        if response.json()['items']:
            assert 'created_at' in response.json()['items'][0]


def test_inactive_module_grant_is_preserved_when_editing_other_modules(owner):
    created = owner.post('/api/admin/users', json={
        'email': 'inactive-module@example.com', 'name': 'Inactive Module', 'generate_password': True,
        'modules': [{'module_key': 'mindtrack', 'days': 30}, {'module_key': 'anki', 'days': 30}]
    })
    assert created.status_code == 201, created.text
    uid = created.json()['id']
    db = dbm.SessionLocal()
    try:
        module = db.query(Module).filter_by(key='mindtrack').one()
        module.is_active = False
        db.commit()
    finally:
        db.close()

    saved = owner.put(f'/api/admin/users/{uid}/modules', json={'items': []})
    assert saved.status_code == 200, saved.text
    db = dbm.SessionLocal()
    try:
        retained = db.query(Entitlement).join(Module, Module.id == Entitlement.module_id).filter(
            Entitlement.user_id == uid, Entitlement.source == 'grant', Module.key == 'mindtrack').one_or_none()
        assert retained is not None
        module = db.query(Module).filter_by(key='mindtrack').one()
        module.is_active = True
        db.commit()
    finally:
        db.close()
    detail = owner.get(f'/api/admin/users/{uid}/modules').json()
    mindtrack = next(x for x in detail['modules'] if x['module_key'] == 'mindtrack')
    assert mindtrack['assigned'] is True


def test_owner_can_edit_email_and_change_invalidates_old_session(owner, new_client):
    created = _create(owner, email='old-email@example.com')
    uid = created.json()['id']
    user_client = new_client()
    assert user_client.login('old-email@example.com', created.json()['temporary_password']).status_code == 200
    user_client.post('/api/auth/change-password', json={
        'current_password': created.json()['temporary_password'], 'new_password': 'First-New-Password-8899'
    })
    updated = owner.patch(f'/api/admin/users/{uid}', json={'email': 'new-email@example.com'})
    assert updated.status_code == 200, updated.text
    assert updated.json()['email'] == 'new-email@example.com'
    assert user_client.get('/api/auth/me').status_code == 401
    duplicate = owner.patch(f'/api/admin/users/{uid}', json={'email': 'owner@example.com'})
    assert duplicate.status_code == 409
    fresh = new_client()
    assert fresh.login('new-email@example.com', 'First-New-Password-8899').status_code == 200


def test_single_module_renewal_extends_from_existing_expiry(owner):
    created = _create(owner, email='single-renew@example.com')
    uid = created.json()['id']
    db = dbm.SessionLocal()
    try:
        grant = db.query(Entitlement).filter_by(user_id=uid, source='grant').one()
        original_expiry = utcnow() + timedelta(days=12)
        grant.expires_at = original_expiry
        db.commit()
    finally:
        db.close()
    response = owner.post(f'/api/admin/users/{uid}/modules/anki/renew?days=15')
    assert response.status_code == 200, response.text
    result_expiry = __import__('datetime').datetime.fromisoformat(response.json()['expires_at'])
    assert result_expiry >= original_expiry + timedelta(days=15)


def test_manual_password_requires_confirmation(owner, new_client):
    mismatch = owner.post('/api/admin/users', json={
        'email': 'manual-pass@example.com', 'name': 'Manual Password', 'generate_password': False,
        'password': 'Manual-Password-8899', 'password_confirm': 'Different-Password-8899'
    })
    assert mismatch.status_code == 422
    created = owner.post('/api/admin/users', json={
        'email': 'manual-pass@example.com', 'name': 'Manual Password', 'generate_password': False,
        'password': 'Manual-Password-8899', 'password_confirm': 'Manual-Password-8899',
        'require_password_change': True
    })
    assert created.status_code == 201, created.text
    client = new_client(); assert client.login('manual-pass@example.com', 'Manual-Password-8899').status_code == 200
    assert client.get('/api/me/notes').status_code == 403
