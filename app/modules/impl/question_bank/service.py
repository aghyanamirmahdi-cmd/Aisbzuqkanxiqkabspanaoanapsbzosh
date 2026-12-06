import hashlib, json
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.users.models import OWNER, User
from .models import QBUserAccess, QBUserScope, QBCategory, QBSubject

CAPS = {'view_bank','create_question','edit_own_question','delete_own_question','review_question','manage_bank','manage_subjects','manage_categories','manage_permissions','create_exam','publish_exam','manage_exams','take_exam','view_own_results','view_all_results','view_analytics'}
ROLE_CAPS = {
 'manager': CAPS - {'manage_permissions','view_all_results','view_analytics'},
 'author': {'view_bank','create_question','edit_own_question','delete_own_question','create_exam','take_exam','view_own_results'},
 'participant': {'take_exam','view_own_results'},
}
def capabilities(db: Session, user: User) -> set[str]:
    if user.role == OWNER: return set(CAPS)
    # مجوزهای داخلی بانک تست فقط پس از عبور از دروازهٔ ماژول معتبرند.
    from app.modules.access import check_access
    from app.modules.models import Module
    module = db.scalar(select(Module).where(Module.key == "question_bank"))
    if not module:
        return set()
    allowed, _ = check_access(db, user, module)
    if not allowed:
        return set()
    row = db.scalar(select(QBUserAccess).where(QBUserAccess.user_id == user.id))
    if not row or not row.enabled: return set()
    result=set(row.capabilities or ROLE_CAPS.get(row.role, set())) & CAPS
    result.discard('manage_permissions');result.discard('view_all_results');result.discard('view_analytics')
    return result

def require_cap(db: Session, user: User, cap: str):
    if cap not in capabilities(db,user): raise HTTPException(403, 'مجوز انجام این عملیات را ندارید')

def can_scope(db: Session, user: User, subject_id: int, category_id: int | None = None) -> bool:
    if user.role == OWNER: return True
    rows = db.scalars(select(QBUserScope).where(QBUserScope.user_id == user.id)).all()
    if not rows: return False
    if any(r.subject_id == subject_id and r.category_id is None for r in rows): return True
    if category_id is None: return False
    ancestors = set(); cur = db.get(QBCategory, category_id)
    while cur and cur.id not in ancestors:
        ancestors.add(cur.id); cur = db.get(QBCategory, cur.parent_id) if cur.parent_id else None
    for r in rows:
        if r.subject_id == subject_id and r.category_id in ancestors:
            if r.category_id == category_id or r.include_descendants: return True
    return False

def fingerprint(text: str, qtype: str) -> str:
    normalized = ' '.join((text or '').casefold().split())
    return hashlib.sha256((qtype+'|'+normalized).encode()).hexdigest()

def _is_index(i):
    return isinstance(i,int) and not isinstance(i,bool)

def validate_question(data: dict):
    if not isinstance(data,dict): raise HTTPException(422,'ساختار سؤال نامعتبر است؛ هر ردیف باید یک شیء باشد')
    qtype = data.get('question_type') or 'single_choice'
    if qtype not in {'single_choice','multiple_choice','true_false','essay'}: raise HTTPException(422,'نوع سؤال نامعتبر است؛ مقدارهای مجاز: single_choice، multiple_choice، true_false، essay')
    text = str(data.get('text','') or '').strip()
    if not text or len(text)>20000: raise HTTPException(422,'متن سؤال الزامی است و باید کمتر از ۲۰۰۰۰ نویسه باشد')
    opts = data.get('options') or []
    if qtype in {'single_choice','multiple_choice'}:
        if not isinstance(opts,list) or len(opts)<2 or len(opts)>12: raise HTTPException(422,'تعداد گزینه‌ها باید بین ۲ تا ۱۲ باشد')
        if any(not isinstance(x,dict) or not str(x.get('body','')).strip() for x in opts): raise HTTPException(422,'متن همه گزینه‌ها الزامی است')
        key = data.get('answer_key') or {}
        if not isinstance(key,dict): raise HTTPException(422,'کلید پاسخ معتبر نیست')
        ids = key.get('correct', [])
        if not isinstance(ids,list) or not ids or any(not _is_index(i) or i<0 or i>=len(opts) for i in ids): raise HTTPException(422,'کلید پاسخ معتبر نیست؛ اندیس گزینهٔ صحیح باید از ۰ تا %d باشد'%(len(opts)-1))
        if len(set(ids))!=len(ids): raise HTTPException(422,'گزینهٔ صحیح تکراری است')
        if qtype == 'single_choice' and len(ids)!=1: raise HTTPException(422,'سؤال تک‌گزینه‌ای باید دقیقاً یک پاسخ صحیح داشته باشد')
    elif qtype == 'true_false':
        # توجه: 1 و 0 در پایتون با True/False برابرند؛ فقط bool واقعی پذیرفته می‌شود تا نمره‌دهی (is) درست کار کند.
        ak=data.get('answer_key') or {}
        if not isinstance(ak,dict) or not isinstance(ak.get('value'),bool): raise HTTPException(422,'پاسخ درست/نادرست الزامی است')
    return qtype,text,opts

def subject_allowed(db,user,subject_id,category_id=None):
    if not can_scope(db,user,subject_id,category_id): raise HTTPException(403,'به این درس یا مبحث دسترسی ندارید')

def log(db,user,action,target_type='',target_id=None,details=None):
    from .models import QBActivityLog
    db.add(QBActivityLog(actor_id=user.id,action=action,target_type=target_type,target_id=target_id,details=details or {}))
