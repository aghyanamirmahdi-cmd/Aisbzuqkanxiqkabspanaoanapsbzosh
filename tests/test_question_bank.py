from app.core import db as dbm
from app.core.security import hash_password
from app.users.models import User, OWNER


def _owner_client(new_client):
    db = dbm.SessionLocal()
    try:
        u = db.query(User).filter(User.email == 'qb-owner@example.com').first()
        if not u:
            u = User(email='qb-owner@example.com', name='QB Owner', role=OWNER,
                     password_hash=hash_password('Qb-Owner-Strong-123'))
            db.add(u); db.commit()
    finally:
        db.close()
    c = new_client()
    assert c.login('qb-owner@example.com', 'Qb-Owner-Strong-123').status_code == 200
    return c


def test_question_bank_requires_explicit_module_access(app, new_client):
    c = new_client()
    assert c.register('qb-user@example.com').status_code == 201
    assert c.get('/api/question-bank/bootstrap').json()['enabled'] is False
    assert c.get('/api/question-bank/questions').status_code == 403


def test_owner_can_create_question_and_exam_snapshot(app, new_client):
    c = _owner_client(new_client)
    sid = c.post('/api/question-bank/subjects', json={'title': 'آزمون'}).json()['id']
    q = c.post('/api/question-bank/questions', json={
        'subject_id': sid, 'question_type': 'single_choice', 'text': 'کدام گزینه؟',
        'options': [{'body': 'الف'}, {'body': 'ب'}], 'answer_key': {'correct': [1]}
    })
    assert q.status_code == 200
    qid = q.json()['id']
    exam = c.post('/api/question-bank/exams', json={'title': 'آزمون نسخه‌دار', 'question_ids': [qid], 'visibility': 'module'})
    assert exam.status_code == 200
    eid = exam.json()['id']
    assert c.post(f'/api/question-bank/exams/{eid}/publish').status_code == 200
    attempt = c.post(f'/api/question-bank/exams/{eid}/attempts').json()
    resumed = c.post(f'/api/question-bank/exams/{eid}/attempts').json()
    assert resumed['attempt_id'] == attempt['attempt_id'] and resumed['resumed'] is True
    assert 'answer_key' not in attempt['questions'][0]
    assert 'explanation' not in attempt['questions'][0]
    vqid = attempt['questions'][0]['id']
    saved = c.put(f"/api/question-bank/attempts/{attempt['attempt_id']}/answers/{vqid}",
                  json={'answer': {'correct': [1]}, 'expected_revision': 0})
    assert saved.status_code == 200
    stale = c.put(f"/api/question-bank/attempts/{attempt['attempt_id']}/answers/{vqid}",
                  json={'answer': {'correct': [0]}, 'expected_revision': 0})
    assert stale.status_code == 409
    result = c.post(f"/api/question-bank/attempts/{attempt['attempt_id']}/submit").json()
    assert result['status'] == 'graded' and result['score'] == 1
    review = c.get(f"/api/question-bank/attempts/{attempt['attempt_id']}/review")
    assert review.status_code == 200 and review.json()['questions'][0]['answer_key'] == {'correct': [1]}


def test_random_exam_shortage_is_explicit(app, new_client):
    c = _owner_client(new_client)
    sid = c.post('/api/question-bank/subjects', json={'title': 'درس کم‌سؤال'}).json()['id']
    r = c.post('/api/question-bank/exams/build-random', json={'title': 'آزمون ناکافی', 'subject_id': sid, 'total_questions': 2})
    assert r.status_code == 409
    assert 'shortages' in r.json()['detail']


def test_scoped_author_can_submit_but_cannot_read_other_subject(app, new_client):
    owner = _owner_client(new_client)
    sid1 = owner.post('/api/question-bank/subjects', json={'title': 'دسترسی اول'}).json()['id']
    sid2 = owner.post('/api/question-bank/subjects', json={'title': 'دسترسی دوم'}).json()['id']
    author = new_client()
    assert author.register('qb-author@example.com').status_code == 201
    users = owner.get('/api/question-bank/admin/users').json()
    uid = next(x['id'] for x in users if x['email'] == 'qb-author@example.com')
    grant = owner.put(f'/api/question-bank/admin/users/{uid}/access', json={
        'enabled': True, 'role': 'author', 'scopes': [{'subject_id': sid1, 'include_descendants': True}]
    })
    assert grant.status_code == 200
    assert len(author.get('/api/question-bank/subjects').json()) == 1
    denied = author.post('/api/question-bank/questions', json={
        'subject_id': sid2, 'question_type': 'essay', 'text': 'خارج از محدوده', 'answer_key': {}
    })
    assert denied.status_code == 403
    submitted = author.post('/api/question-bank/questions', json={
        'subject_id': sid1, 'question_type': 'essay', 'text': 'سؤال در محدوده', 'answer_key': {}
    })
    assert submitted.status_code == 200 and submitted.json()['status'] == 'pending'


def test_import_preview_blocks_partial_commit(app, new_client):
    owner = _owner_client(new_client)
    sid = owner.post('/api/question-bank/subjects', json={'title': 'واردسازی'}).json()['id']
    preview = owner.post('/api/question-bank/imports/preview', json={'format': 'json', 'rows': [
        {'subject_id': sid, 'question_type': 'essay', 'text': 'سؤال معتبر', 'answer_key': {}},
        {'subject_id': sid, 'question_type': 'single_choice', 'text': '', 'options': [], 'answer_key': {}}
    ]})
    assert preview.status_code == 200 and preview.json()['can_commit'] is False
    commit = owner.post(f"/api/question-bank/imports/{preview.json()['batch_id']}/commit")
    assert commit.status_code == 404


def test_demo_batch_cleanup_is_scoped(app, new_client):
    owner = _owner_client(new_client)
    created = owner.post('/api/question-bank/admin/demo/create').json()
    listed = owner.get('/api/question-bank/admin/demo').json()
    assert any(x['id'] == created['batch_id'] for x in listed)
    deleted = owner.delete(f"/api/question-bank/admin/demo/{created['batch_id']}")
    assert deleted.status_code == 200 and deleted.json()['deleted_questions'] == 2
    assert not any(x['id'] == created['batch_id'] for x in owner.get('/api/question-bank/admin/demo').json())


def test_question_media_checks_real_file_signature(app, new_client):
    owner = _owner_client(new_client)
    sid = owner.post('/api/question-bank/subjects', json={'title': 'رسانه'}).json()['id']
    qid = owner.post('/api/question-bank/questions', json={
        'subject_id': sid, 'question_type': 'essay', 'text': 'سؤال دارای تصویر', 'answer_key': {}
    }).json()['id']
    good = owner.post(f'/api/question-bank/questions/{qid}/media', files={'file': ('tiny.png', b'\x89PNG\r\n\x1a\n' + b'not-a-real-image-but-valid-signature', 'image/png')})
    assert good.status_code == 200
    media_id = good.json()['id']
    assert owner.get(f'/api/question-bank/media/{media_id}').status_code == 200
    bad = owner.post(f'/api/question-bank/questions/{qid}/media', files={'file': ('bad.svg', b'<svg></svg>', 'image/svg+xml')})
    assert bad.status_code == 415


def test_deadline_is_enforced_by_server_and_submission_is_idempotent(app, new_client):
    from datetime import timedelta
    from app.core.db import utcnow
    from app.modules.impl.question_bank.models import QBAttempt
    owner = _owner_client(new_client)
    sid = owner.post('/api/question-bank/subjects', json={'title': 'زمان آزمون'}).json()['id']
    qid = owner.post('/api/question-bank/questions', json={
        'subject_id': sid, 'question_type': 'essay', 'text': 'پاسخ تشریحی', 'answer_key': {}
    }).json()['id']
    eid = owner.post('/api/question-bank/exams', json={
        'title': 'آزمون زمان‌دار', 'question_ids': [qid], 'visibility': 'module', 'duration_seconds': 60
    }).json()['id']
    owner.post(f'/api/question-bank/exams/{eid}/publish')
    attempt = owner.post(f'/api/question-bank/exams/{eid}/attempts').json()
    db = dbm.SessionLocal()
    try:
        row = db.get(QBAttempt, attempt['attempt_id']); row.deadline_at = utcnow() - timedelta(seconds=1); db.commit()
    finally:
        db.close()
    submitted = owner.post(f"/api/question-bank/attempts/{attempt['attempt_id']}/submit")
    assert submitted.status_code == 200 and submitted.json()['status'] == 'expired'
    again = owner.post(f"/api/question-bank/attempts/{attempt['attempt_id']}/submit")
    assert again.status_code == 200 and again.json()['status'] == 'expired'


def test_participant_cannot_browse_bank_catalog(app, new_client):
    owner = _owner_client(new_client)
    owner.post('/api/question-bank/subjects', json={'title': 'درس محرمانه بانک'})
    participant = new_client(); assert participant.register('qb-participant@example.com').status_code == 201
    users = owner.get('/api/question-bank/admin/users').json()
    uid = next(x['id'] for x in users if x['email'] == 'qb-participant@example.com')
    assert owner.put(f'/api/question-bank/admin/users/{uid}/access', json={'enabled': True, 'role': 'participant'}).status_code == 200
    boot = participant.get('/api/question-bank/bootstrap').json()
    assert boot['enabled'] is True and boot['subjects'] == []
    assert 'view_bank' not in boot['capabilities']


def test_private_exam_requires_explicit_assignment(app, new_client):
    owner = _owner_client(new_client)
    sid = owner.post('/api/question-bank/subjects', json={'title': 'آزمون خصوصی'}).json()['id']
    qid = owner.post('/api/question-bank/questions', json={
        'subject_id': sid, 'question_type': 'essay', 'text': 'پرسش خصوصی', 'answer_key': {}
    }).json()['id']
    eid = owner.post('/api/question-bank/exams', json={'title': 'خصوصی', 'question_ids': [qid]}).json()['id']
    owner.post(f'/api/question-bank/exams/{eid}/publish')
    participant = new_client(); assert participant.register('qb-private@example.com').status_code == 201
    users = owner.get('/api/question-bank/admin/users').json()
    uid = next(x['id'] for x in users if x['email'] == 'qb-private@example.com')
    owner.put(f'/api/question-bank/admin/users/{uid}/access', json={'enabled': True, 'role': 'participant'})
    assert all(x['id'] != eid for x in participant.get('/api/question-bank/exams').json())
    assert participant.post(f'/api/question-bank/exams/{eid}/attempts').status_code == 403
    assert owner.put(f'/api/question-bank/exams/{eid}/access', json={'user_ids': [uid]}).status_code == 200
    assert any(x['id'] == eid for x in participant.get('/api/question-bank/exams').json())
    assert participant.post(f'/api/question-bank/exams/{eid}/attempts').status_code == 200


def test_essay_requires_human_grade_before_review(app, new_client):
    owner = _owner_client(new_client)
    sid = owner.post('/api/question-bank/subjects', json={'title': 'پاسخ تشریحی'}).json()['id']
    qid = owner.post('/api/question-bank/questions', json={
        'subject_id': sid, 'question_type': 'essay', 'text': 'توضیح دهید.', 'answer_key': {}
    }).json()['id']
    eid = owner.post('/api/question-bank/exams', json={'title': 'تشریحی', 'question_ids': [qid], 'visibility': 'module'}).json()['id']
    owner.post(f'/api/question-bank/exams/{eid}/publish')
    attempt = owner.post(f'/api/question-bank/exams/{eid}/attempts').json()
    vqid = attempt['questions'][0]['id']
    assert owner.put(f"/api/question-bank/attempts/{attempt['attempt_id']}/answers/{vqid}",
                     json={'answer': {'text': 'پاسخ دانشجو'}, 'expected_revision': 0}).status_code == 200
    submitted = owner.post(f"/api/question-bank/attempts/{attempt['attempt_id']}/submit").json()
    assert submitted['status'] == 'grading' and submitted['score'] is None
    assert owner.get(f"/api/question-bank/attempts/{attempt['attempt_id']}/review").status_code == 403
    graded = owner.post(f"/api/question-bank/attempts/{attempt['attempt_id']}/grade-essay", json={
        'version_question_id': vqid, 'score': 0.8, 'feedback': 'پاسخ قابل قبول'
    }).json()
    assert graded['status'] == 'graded' and graded['score'] == 0.8
    review = owner.get(f"/api/question-bank/attempts/{attempt['attempt_id']}/review").json()
    assert review['questions'][0]['manual_grade']['feedback'] == 'پاسخ قابل قبول'


def test_csv_upload_runs_preview_validation(app, new_client):
    owner = _owner_client(new_client)
    sid = owner.post('/api/question-bank/subjects', json={'title': 'CSV'}).json()['id']
    import csv, io, json
    out = io.StringIO(); writer = csv.DictWriter(out, fieldnames=['subject_id','question_type','text','options','answer_key'])
    writer.writeheader(); writer.writerow({'subject_id': sid, 'question_type': 'essay', 'text': 'سؤال CSV', 'options': '[]', 'answer_key': '{}'})
    r = owner.post('/api/question-bank/imports/file', files={'file': ('questions.csv', out.getvalue().encode(), 'text/csv')})
    assert r.status_code == 200 and r.json()['can_commit'] is True


def test_random_builder_can_exclude_questions_seen_in_previous_attempts(app, new_client):
    owner = _owner_client(new_client)
    sid = owner.post('/api/question-bank/subjects', json={'title': 'عدم تکرار'}).json()['id']
    qid = owner.post('/api/question-bank/questions', json={
        'subject_id': sid, 'question_type': 'true_false', 'text': 'سؤال قبلی', 'answer_key': {'value': True}
    }).json()['id']
    eid = owner.post('/api/question-bank/exams', json={'title': 'آزمون قبلی', 'question_ids': [qid], 'visibility': 'module'}).json()['id']
    owner.post(f'/api/question-bank/exams/{eid}/publish')
    attempt = owner.post(f'/api/question-bank/exams/{eid}/attempts').json()
    vqid = attempt['questions'][0]['id']
    owner.put(f"/api/question-bank/attempts/{attempt['attempt_id']}/answers/{vqid}", json={'answer': {'value': True}, 'expected_revision': 0})
    owner.post(f"/api/question-bank/attempts/{attempt['attempt_id']}/submit")
    blocked = owner.post('/api/question-bank/exams/build-random', json={'title': 'بدون تکرار', 'subject_id': sid, 'total_questions': 1})
    assert blocked.status_code == 409
    allowed = owner.post('/api/question-bank/exams/build-random', json={'title': 'با تکرار مجاز', 'subject_id': sid, 'total_questions': 1, 'avoid_previous': False})
    assert allowed.status_code == 200


def test_demo_cleanup_refuses_to_delete_real_data_linked_to_demo(app, new_client):
    owner = _owner_client(new_client)
    demo = owner.post('/api/question-bank/admin/demo/create').json()
    real = owner.post('/api/question-bank/questions', json={
        'subject_id': demo['subject_id'], 'question_type': 'essay', 'text': 'سؤال واقعی در درس نمونه', 'answer_key': {}
    })
    assert real.status_code == 200
    cleanup = owner.delete(f"/api/question-bank/admin/demo/{demo['batch_id']}")
    assert cleanup.status_code == 409
    assert owner.get('/api/question-bank/admin/demo').status_code == 200


def test_category_scope_inheritance_is_consistent(app, new_client):
    owner = _owner_client(new_client)
    sid = owner.post('/api/question-bank/subjects', json={'title': 'محدوده دسته'}).json()['id']
    parent = owner.post('/api/question-bank/categories', json={'subject_id': sid, 'title': 'والد'}).json()['id']
    child = owner.post('/api/question-bank/categories', json={'subject_id': sid, 'parent_id': parent, 'title': 'فرزند'}).json()['id']
    author = new_client(); assert author.register('qb-scope@example.com').status_code == 201
    users = owner.get('/api/question-bank/admin/users').json(); uid = next(x['id'] for x in users if x['email']=='qb-scope@example.com')
    owner.put(f'/api/question-bank/admin/users/{uid}/access', json={'enabled':True,'role':'author','scopes':[{'subject_id':sid,'category_id':parent,'include_descendants':False}]})
    assert [x['id'] for x in author.get(f'/api/question-bank/categories?subject_id={sid}').json()] == [parent]
    denied = author.post('/api/question-bank/questions', json={'subject_id':sid,'category_id':child,'question_type':'essay','text':'خارج از محدوده','answer_key':{}})
    assert denied.status_code == 403
    owner.put(f'/api/question-bank/admin/users/{uid}/access', json={'enabled':True,'role':'author','scopes':[{'subject_id':sid,'category_id':parent,'include_descendants':True}]})
    allowed = author.post('/api/question-bank/questions', json={'subject_id':sid,'category_id':child,'question_type':'essay','text':'داخل محدوده','answer_key':{}})
    assert allowed.status_code == 200


def test_exam_management_lists_only_enabled_module_users_and_can_revoke_publish(app, new_client):
    owner = _owner_client(new_client)
    sid = owner.post('/api/question-bank/subjects', json={'title': 'مدیریت آزمون خصوصی'}).json()['id']
    qid = owner.post('/api/question-bank/questions', json={
        'subject_id': sid, 'question_type': 'essay', 'text': 'پرسش نسخه‌دار', 'answer_key': {}
    }).json()['id']
    eid = owner.post('/api/question-bank/exams', json={
        'title': 'آزمون خصوصی مدیریتی', 'question_ids': [qid], 'visibility': 'private'
    }).json()['id']
    participant = new_client(); assert participant.register('qb-assigned@example.com').status_code == 201
    outsider = new_client(); assert outsider.register('qb-outsider@example.com').status_code == 201
    users = owner.get('/api/question-bank/admin/users').json()
    pid = next(x['id'] for x in users if x['email'] == 'qb-assigned@example.com')
    oid = next(x['id'] for x in users if x['email'] == 'qb-outsider@example.com')
    assert owner.put(f'/api/question-bank/admin/users/{pid}/access', json={'enabled': True, 'role': 'participant'}).status_code == 200
    eligible = owner.get('/api/question-bank/exam-users')
    assert eligible.status_code == 200 and any(x['id'] == pid for x in eligible.json())
    assert all(x['id'] != oid for x in eligible.json())
    assert owner.put(f'/api/question-bank/exams/{eid}/access', json={'user_ids': [oid]}).status_code == 422
    assert owner.put(f'/api/question-bank/exams/{eid}/access', json={'user_ids': [pid]}).status_code == 200
    assert owner.get(f'/api/question-bank/exams/{eid}/access').json()['user_ids'] == [pid]
    assert owner.post(f'/api/question-bank/exams/{eid}/publish').status_code == 200
    # An in-progress attempt blocks unpublishing so an active participant is not interrupted.
    assert participant.post(f'/api/question-bank/exams/{eid}/attempts').status_code == 200
    blocked = owner.post(f'/api/question-bank/exams/{eid}/unpublish')
    assert blocked.status_code == 409


def test_exam_can_be_unpublished_when_no_attempt_is_in_progress(app, new_client):
    owner = _owner_client(new_client)
    sid = owner.post('/api/question-bank/subjects', json={'title': 'لغو انتشار'}).json()['id']
    qid = owner.post('/api/question-bank/questions', json={
        'subject_id': sid, 'question_type': 'essay', 'text': 'پرسش لغو انتشار', 'answer_key': {}
    }).json()['id']
    eid = owner.post('/api/question-bank/exams', json={'title': 'آزمون لغو انتشار', 'question_ids': [qid]}).json()['id']
    assert owner.post(f'/api/question-bank/exams/{eid}/publish').status_code == 200
    result = owner.post(f'/api/question-bank/exams/{eid}/unpublish')
    assert result.status_code == 200 and result.json()['status'] == 'draft'
    assert all(x['id'] != eid for x in owner.get('/api/question-bank/exams').json()) is False  # owner retains draft
