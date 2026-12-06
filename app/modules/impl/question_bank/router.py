from datetime import timedelta
import json
import csv
import io
import math
from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile, File
from sqlalchemy import select, func, update, or_
from sqlalchemy.orm import Session
from fastapi.responses import Response
import uuid
from app.core.db import get_db, utcnow
from app.core.deps import current_user, require_owner
from app.core.security import rate_limit
from app.users.models import OWNER, User
from .models import *
from .service import *
from app.files.storage import get_storage

router = APIRouter(prefix='/api/question-bank', tags=['question-bank'])

def _int_value(value, label, default=0, minimum=None, maximum=None):
    try: result=int(value if value is not None else default)
    except (TypeError,ValueError): raise HTTPException(422,f'{label} نامعتبر است')
    if minimum is not None and result<minimum:raise HTTPException(422,f'{label} کمتر از حد مجاز است')
    if maximum is not None and result>maximum:raise HTTPException(422,f'{label} بیشتر از حد مجاز است')
    return result

def _float_value(value,label,default=0.0,minimum=None,maximum=None):
    try:result=float(value if value is not None else default)
    except (TypeError,ValueError):raise HTTPException(422,f'{label} نامعتبر است')
    if not math.isfinite(result):raise HTTPException(422,f'{label} نامعتبر است')
    if minimum is not None and result<minimum:raise HTTPException(422,f'{label} کمتر از حد مجاز است')
    if maximum is not None and result>maximum:raise HTTPException(422,f'{label} بیشتر از حد مجاز است')
    return result

def _subject(db, sid):
    x=db.get(QBSubject,sid)
    if not x or not x.is_active: raise HTTPException(404,'درس یافت نشد')
    return x

def _category(db,cid,sid=None):
    x=db.get(QBCategory,cid)
    if not x or not x.is_active or (sid is not None and x.subject_id!=sid): raise HTTPException(404,'دسته‌بندی یافت نشد')
    return x

def _qout(q, include_key=False, db=None):
    opts=[]
    if db:
        opts=[{'id':o.id,'body':o.body,'image_id':o.image_id,'sort_order':o.sort_order} for o in db.scalars(select(QBQuestionOption).where(QBQuestionOption.question_id==q.id).order_by(QBQuestionOption.sort_order)).all()]
    d={'id':q.id,'subject_id':q.subject_id,'category_id':q.category_id,'difficulty_id':q.difficulty_id,'question_type':q.question_type,'text':q.text,'image_id':q.image_id,'explanation':q.explanation,'source':q.source,'status':q.status,'created_by':q.created_by,'options':opts,'created_at':q.created_at.isoformat()}
    if include_key: d['answer_key']=q.answer_key
    return d

def _attempt_question(vq):
    snap=vq.snapshot or {}
    return {'id':vq.id,'position':vq.position,'question_type':snap.get('question_type'),'text':snap.get('text',''),
            'image_id':snap.get('image_id',''),'options':snap.get('options',[])}

@router.get('/bootstrap')
def bootstrap_api(user:User=Depends(current_user),db:Session=Depends(get_db)):
    caps=capabilities(db,user)
    if user.role!=OWNER and not caps: return {'enabled':False,'capabilities':[],'subjects':[]}
    subs=db.scalars(select(QBSubject).where(QBSubject.is_active==True).order_by(QBSubject.title)).all() if 'view_bank' in caps else []
    visible=[]
    for sub in subs:
        cats=db.scalars(select(QBCategory).where(QBCategory.subject_id==sub.id,QBCategory.is_active==True)).all()
        allowed_cats=[c for c in cats if can_scope(db,user,sub.id,c.id)]
        if can_scope(db,user,sub.id,None) or allowed_cats:
            visible.append({'id':sub.id,'title':sub.title,'description':sub.description,'categories':len(cats) if can_scope(db,user,sub.id,None) else len(allowed_cats)})
    return {'enabled':True,'capabilities':sorted(caps),'subjects':visible}

@router.get('/dashboard')
def dashboard(user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_cap(db,user,'view_bank')
    if user.role==OWNER:
        return {'subjects':db.scalar(select(func.count(QBSubject.id)).where(QBSubject.is_active==True)) or 0,'questions':db.scalar(select(func.count(QBQuestion.id)).where(QBQuestion.is_deleted==False)) or 0,'pending':db.scalar(select(func.count(QBQuestion.id)).where(QBQuestion.status=='pending',QBQuestion.is_deleted==False)) or 0,'exams':db.scalar(select(func.count(QBExam.id))) or 0}
    subjects=db.scalars(select(QBSubject).where(QBSubject.is_active==True)).all()
    subject_ids=[s.id for s in subjects if can_scope(db,user,s.id) or any(can_scope(db,user,s.id,c.id) for c in db.scalars(select(QBCategory).where(QBCategory.subject_id==s.id)).all())]
    allowed_qids=[q.id for q in db.scalars(select(QBQuestion).where(QBQuestion.subject_id.in_(subject_ids),QBQuestion.is_deleted==False)).all() if can_scope(db,user,q.subject_id,q.category_id)]
    return {'subjects':len(subject_ids),'questions':len(allowed_qids),'pending':db.scalar(select(func.count(QBQuestion.id)).where(QBQuestion.id.in_(allowed_qids),QBQuestion.status=='pending')) or 0,'exams':db.scalar(select(func.count(QBExam.id)).where(QBExam.owner_id==user.id)) or 0}

@router.get('/subjects')
def subjects(user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_cap(db,user,'view_bank')
    rows=db.scalars(select(QBSubject).where(QBSubject.is_active==True).order_by(QBSubject.title)).all()
    visible=[]
    for sub in rows:
        if can_scope(db,user,sub.id,None) or any(can_scope(db,user,sub.id,c.id) for c in db.scalars(select(QBCategory).where(QBCategory.subject_id==sub.id,QBCategory.is_active==True)).all()):
            visible.append({'id':sub.id,'title':sub.title,'description':sub.description})
    return visible

@router.post('/subjects')
def create_subject(body:dict,request:Request,user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_cap(db,user,'manage_subjects')
    title=str(body.get('title','')).strip()
    if not title or len(title)>180: raise HTTPException(422,'عنوان درس الزامی است')
    x=QBSubject(title=title,description=str(body.get('description',''))[:4000],created_by=user.id); db.add(x); db.flush()
    if user.role!=OWNER:db.add(QBUserScope(user_id=user.id,subject_id=x.id,include_descendants=True))
    log(db,user,'subject.create','subject',x.id); db.commit(); return {'id':x.id,'title':x.title}

@router.patch('/subjects/{sid}')
def patch_subject(sid:int,body:dict,user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_cap(db,user,'manage_subjects'); x=db.get(QBSubject,sid)
    if not x: raise HTTPException(404,'درس یافت نشد')
    if user.role!=OWNER and not can_scope(db,user,sid,None):raise HTTPException(403,'برای مدیریت کامل درس دسترسی لازم را ندارید')
    if 'title' in body: x.title=str(body['title']).strip()[:180]
    if 'description' in body: x.description=str(body['description'])[:4000]
    if 'is_active' in body: x.is_active=bool(body['is_active'])
    db.commit(); return {'ok':True}

@router.get('/categories')
def categories(subject_id:int,user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_cap(db,user,'view_bank'); _subject(db,subject_id)
    rows=db.scalars(select(QBCategory).where(QBCategory.subject_id==subject_id,QBCategory.is_active==True).order_by(QBCategory.sort_order,QBCategory.title)).all()
    return [{'id':x.id,'subject_id':x.subject_id,'parent_id':x.parent_id,'title':x.title,'description':x.description,'sort_order':x.sort_order} for x in rows if can_scope(db,user,subject_id,x.id)]

@router.post('/categories')
def create_category(body:dict,user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_cap(db,user,'manage_categories'); sid=int(body.get('subject_id') or 0); _subject(db,sid)
    pid=body.get('parent_id')
    if pid:
        p=_category(db,int(pid),sid)
        # reject cycles is naturally satisfied for a new node
    if user.role!=OWNER and not can_scope(db,user,sid,int(pid) if pid else None): raise HTTPException(403,'خارج از محدوده مجاز')
    title=str(body.get('title','')).strip()
    if not title: raise HTTPException(422,'عنوان دسته‌بندی الزامی است')
    x=QBCategory(subject_id=sid,parent_id=int(pid) if pid else None,title=title[:180],description=str(body.get('description',''))[:4000],sort_order=int(body.get('sort_order',0))); db.add(x); db.flush()
    if user.role!=OWNER and not can_scope(db,user,sid,x.id):db.add(QBUserScope(user_id=user.id,subject_id=sid,category_id=x.id,include_descendants=True))
    db.commit(); return {'id':x.id}

@router.patch('/categories/{cid}')
def patch_category(cid:int,body:dict,user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_cap(db,user,'manage_categories'); x=_category(db,cid)
    if not can_scope(db,user,x.subject_id,cid): raise HTTPException(403,'خارج از محدوده مجاز')
    if 'title' in body: x.title=str(body['title']).strip()[:180]
    if 'description' in body: x.description=str(body['description'])[:4000]
    if 'is_active' in body: x.is_active=bool(body['is_active'])
    if 'sort_order' in body: x.sort_order=int(body['sort_order'])
    if 'parent_id' in body:
        pid=body['parent_id']; p=_category(db,int(pid),x.subject_id) if pid else None
        if p and not can_scope(db,user,x.subject_id,p.id):raise HTTPException(403,'دسته مقصد خارج از محدوده دسترسی است')
        cur=p
        while cur:
            if cur.id==cid: raise HTTPException(422,'انتقال باعث ایجاد چرخه می‌شود')
            cur=db.get(QBCategory,cur.parent_id) if cur.parent_id else None
        x.parent_id=p.id if p else None
    db.commit(); return {'ok':True}

@router.get('/questions')
def questions(subject_id:int|None=None,category_id:int|None=None,status:str|None=None,question_type:str|None=None,limit:int=50,offset:int=0,user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_cap(db,user,'view_bank'); limit=max(1,min(limit,100)); stmt=select(QBQuestion).where(QBQuestion.is_deleted==False)
    if subject_id: stmt=stmt.where(QBQuestion.subject_id==subject_id)
    if category_id: stmt=stmt.where(QBQuestion.category_id==category_id)
    if status and ('review_question' in capabilities(db,user) or user.role==OWNER): stmt=stmt.where(QBQuestion.status==status)
    else: stmt=stmt.where(QBQuestion.status=='approved')
    if question_type: stmt=stmt.where(QBQuestion.question_type==question_type)
    rows=db.scalars(stmt.order_by(QBQuestion.updated_at.desc()).offset(max(0,offset)).limit(limit)).all()
    rows=[q for q in rows if can_scope(db,user,q.subject_id,q.category_id) and (q.status=='approved' or q.created_by==user.id or 'review_question' in capabilities(db,user) or user.role==OWNER)]
    return [_qout(q,db=db) for q in rows]

@router.post('/questions')
def create_question(body:dict,user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_cap(db,user,'create_question');rate_limit(f'qb:question:{user.id}',100,3600); qtype,txt,opts=validate_question(body); sid=int(body.get('subject_id') or 0); _subject(db,sid); cid=body.get('category_id');
    if cid: _category(db,int(cid),sid)
    did=body.get('difficulty_id')
    if did and not db.scalar(select(QBDifficulty.id).where(QBDifficulty.id==int(did),QBDifficulty.is_active==True)): raise HTTPException(422,'سطح دشواری نامعتبر است')
    subject_allowed(db,user,sid,int(cid) if cid else None)
    fp=fingerprint(txt,qtype)
    if db.scalar(select(QBQuestion.id).where(QBQuestion.fingerprint==fp,QBQuestion.is_deleted==False)): raise HTTPException(409,'سؤال مشابه با همین متن قبلاً ثبت شده است')
    approved=user.role==OWNER or 'review_question' in capabilities(db,user)
    q=QBQuestion(subject_id=sid,category_id=int(cid) if cid else None,difficulty_id=body.get('difficulty_id'),question_type=qtype,text=txt,image_id='',explanation=str(body.get('explanation',''))[:20000],source=str(body.get('source',''))[:500],answer_key=body.get('answer_key') or {},status='approved' if approved else 'pending',created_by=user.id,approved_by=user.id if approved else None,approved_at=utcnow() if approved else None,fingerprint=fp)
    db.add(q); db.flush()
    for i,o in enumerate(opts): db.add(QBQuestionOption(question_id=q.id,body=str(o.get('body',''))[:5000],image_id='',sort_order=i))
    log(db,user,'question.create','question',q.id); db.commit(); return {'id':q.id,'status':q.status}

@router.get('/questions/{qid}')
def question_detail(qid:int,user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_cap(db,user,'view_bank'); q=db.get(QBQuestion,qid)
    if not q or q.is_deleted: raise HTTPException(404,'سؤال یافت نشد')
    if q.status!='approved' and q.created_by!=user.id and 'review_question' not in capabilities(db,user) and user.role!=OWNER: raise HTTPException(404,'سؤال یافت نشد')
    subject_allowed(db,user,q.subject_id,q.category_id)
    return _qout(q,include_key=(q.created_by==user.id or 'review_question' in capabilities(db,user) or user.role==OWNER),db=db)

@router.patch('/questions/{qid}')
def update_question(qid:int,body:dict,user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_cap(db,user,'edit_own_question'); q=db.get(QBQuestion,qid)
    if not q or q.is_deleted: raise HTTPException(404,'سؤال یافت نشد')
    if q.created_by!=user.id and user.role!=OWNER and 'manage_bank' not in capabilities(db,user): raise HTTPException(403,'فقط سؤال خود را می‌توانید ویرایش کنید')
    subject_allowed(db,user,q.subject_id,q.category_id)
    data={**_qout(q,True,db),'options':[{'body':o['body'],'image_id':o['image_id']} for o in _qout(q,db=db)['options']],**body}
    qtype,txt,opts=validate_question(data)
    new_fp=fingerprint(txt,qtype)
    if db.scalar(select(QBQuestion.id).where(QBQuestion.fingerprint==new_fp,QBQuestion.id!=q.id,QBQuestion.is_deleted==False)):raise HTTPException(409,'سؤال مشابه دیگری با همین متن وجود دارد')
    media_ids=[str(data.get('image_id',''))]+[str(o.get('image_id','')) for o in opts]
    for mid in filter(None,media_ids):
        media=db.get(QBQuestionMedia,int(mid)) if mid.isdigit() else None
        if not media or media.question_id!=q.id:raise HTTPException(422,'تصویر باید متعلق به همین سؤال باشد')
    new_sid=int(data.get('subject_id',q.subject_id));new_cid=data.get('category_id',q.category_id)
    _subject(db,new_sid)
    if new_cid:_category(db,int(new_cid),new_sid)
    subject_allowed(db,user,new_sid,int(new_cid) if new_cid else None)
    if data.get('difficulty_id') and not db.scalar(select(QBDifficulty.id).where(QBDifficulty.id==int(data['difficulty_id']),QBDifficulty.is_active==True)):raise HTTPException(422,'سطح دشواری نامعتبر است')
    if q.status=='approved':
        sub=QBQuestionSubmission(question_id=q.id,submitted_by=user.id,payload={**data,'question_type':qtype,'text':txt,'options':opts},status='pending'); db.add(sub);db.add(QBReviewEvent(question_id=q.id,actor_id=user.id,action='revision_submitted',note='')); db.commit(); return {'ok':True,'status':'revision_pending'}
    q.subject_id=new_sid;q.category_id=int(new_cid) if new_cid else None;q.difficulty_id=data.get('difficulty_id',q.difficulty_id)
    q.question_type=qtype;q.text=txt;q.image_id=str(data.get('image_id',q.image_id))[:120];q.explanation=str(data.get('explanation',''));q.source=str(data.get('source',''));q.answer_key=data.get('answer_key') or {};q.fingerprint=new_fp
    db.query(QBQuestionOption).filter_by(question_id=q.id).delete()
    for i,o in enumerate(opts): db.add(QBQuestionOption(question_id=q.id,body=str(o.get('body','')),image_id=str(o.get('image_id','')),sort_order=i))
    db.commit(); return {'ok':True,'status':q.status}

@router.delete('/questions/{qid}')
def delete_question(qid:int,user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_cap(db,user,'delete_own_question');q=db.get(QBQuestion,qid)
    if not q or q.is_deleted:raise HTTPException(404,'سؤال یافت نشد')
    if q.created_by!=user.id and user.role!=OWNER and 'manage_bank' not in capabilities(db,user):raise HTTPException(403,'فقط سؤال خود را می‌توانید حذف کنید')
    subject_allowed(db,user,q.subject_id,q.category_id);q.is_deleted=True;q.status='deleted';log(db,user,'question.delete','question',q.id);db.commit();return {'ok':True}

@router.post('/questions/{qid}/media')
async def upload_question_media(qid:int,file:UploadFile=File(...),user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_cap(db,user,'edit_own_question');rate_limit(f'qb:media:{user.id}',30,3600);q=db.get(QBQuestion,qid)
    if not q or q.is_deleted:raise HTTPException(404,'سؤال یافت نشد')
    if q.created_by!=user.id and user.role!=OWNER and 'manage_bank' not in capabilities(db,user):raise HTTPException(403,'مالک سؤال نیستید')
    subject_allowed(db,user,q.subject_id,q.category_id)
    data=await file.read(5*1024*1024+1)
    if len(data)>5*1024*1024:raise HTTPException(413,'حداکثر حجم تصویر ۵ مگابایت است')
    if data.startswith(b'\xff\xd8\xff'):mime='image/jpeg';ext='jpg'
    elif data.startswith(b'\x89PNG\r\n\x1a\n'):mime='image/png';ext='png'
    elif len(data)>12 and data[:4]==b'RIFF' and data[8:12]==b'WEBP':mime='image/webp';ext='webp'
    else:raise HTTPException(415,'فقط تصویر JPEG، PNG یا WebP مجاز است')
    key=f'question-bank/{user.id}/{uuid.uuid4().hex}.{ext}'
    storage=get_storage();storage.put(key,data)
    try:
        row=QBQuestionMedia(question_id=q.id,storage_key=key,mime_type=mime,size_bytes=len(data),owner_id=user.id);db.add(row);db.commit()
    except Exception:
        storage.delete(key);db.rollback();raise
    return {'id':row.id,'mime_type':mime,'size':len(data)}

@router.get('/media/{media_id}')
def get_question_media(media_id:int,user:User=Depends(current_user),db:Session=Depends(get_db)):
    media=db.get(QBQuestionMedia,media_id)
    if not media:raise HTTPException(404,'تصویر یافت نشد')
    q=db.get(QBQuestion,media.question_id)
    if not q:raise HTTPException(404,'تصویر یافت نشد')
    allowed=(not q.is_deleted and (q.status=='approved' or q.created_by==user.id or user.role==OWNER or 'review_question' in capabilities(db,user)) and can_scope(db,user,q.subject_id,q.category_id))
    if not allowed:
        attempts=db.scalars(select(QBAttempt).where(QBAttempt.user_id==user.id)).all()
        for attempt in attempts:
            items=db.scalars(select(QBExamVersionQuestion).where(QBExamVersionQuestion.version_id==attempt.version_id)).all()
            if any(item.question_id==media.question_id and (str(media.id)==str((item.snapshot or {}).get('image_id','')) or any(str(media.id)==str(o.get('image_id','')) for o in (item.snapshot or {}).get('options',[]) if isinstance(o,dict))) for item in items):
                allowed=True;break
    if not allowed:raise HTTPException(404,'تصویر یافت نشد')
    return Response(get_storage().get(media.storage_key),media_type=media.mime_type,headers={'X-Content-Type-Options':'nosniff','Cache-Control':'private, no-store'})

@router.get('/reviews')
def reviews(user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_cap(db,user,'review_question')
    qs=db.scalars(select(QBQuestion).where(QBQuestion.status=='pending',QBQuestion.is_deleted==False).order_by(QBQuestion.created_at)).all()
    return [_qout(q,True,db) for q in qs if can_scope(db,user,q.subject_id,q.category_id)]

@router.post('/reviews/{qid}/{action}')
def review(qid:int,action:str,body:dict,user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_cap(db,user,'review_question')
    if action not in {'approve','reject','revision'}: raise HTTPException(404,'عملیات نامعتبر')
    q=db.get(QBQuestion,qid)
    if not q or q.status!='pending' or not can_scope(db,user,q.subject_id,q.category_id): raise HTTPException(404,'درخواست در انتظار یافت نشد')
    if action=='approve': q.status='approved';q.approved_by=user.id;q.approved_at=utcnow()
    elif action=='reject': q.status='rejected'
    else: q.status='revision'
    db.add(QBReviewEvent(question_id=q.id,actor_id=user.id,action=action,note=str(body.get('note',''))[:2000])); log(db,user,'question.review','question',q.id,{'action':action});db.commit();return {'ok':True,'status':q.status}

@router.get('/questions/{qid}/history')
def question_history(qid:int,user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_cap(db,user,'view_bank');q=db.get(QBQuestion,qid)
    if not q or not can_scope(db,user,q.subject_id,q.category_id):raise HTTPException(404,'سؤال یافت نشد')
    rows=db.scalars(select(QBReviewEvent).where(QBReviewEvent.question_id==qid).order_by(QBReviewEvent.created_at.desc())).all()
    return [{'id':r.id,'actor_id':r.actor_id,'action':r.action,'note':r.note,'created_at':r.created_at.isoformat()} for r in rows]

@router.get('/difficulties')
def difficulties(user:User=Depends(current_user),db:Session=Depends(get_db)):
    caps=capabilities(db,user)
    if not ({'view_bank','create_exam','create_question'}&caps):raise HTTPException(403,'مجوز انجام این عملیات را ندارید')
    return [{'id':d.id,'title':d.title,'weight':d.weight} for d in db.scalars(select(QBDifficulty).where(QBDifficulty.is_active==True)).all()]

@router.post('/difficulties')
def create_difficulty(body:dict,user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_cap(db,user,'manage_bank'); title=str(body.get('title','')).strip()
    if not title: raise HTTPException(422,'عنوان سطح دشواری الزامی است')
    d=QBDifficulty(title=title[:80],weight=_int_value(body.get('weight',1),'وزن دشواری',1,1,100));db.add(d);db.commit();return {'id':d.id}

@router.patch('/difficulties/{difficulty_id}')
def patch_difficulty(difficulty_id:int,body:dict,user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_cap(db,user,'manage_bank');d=db.get(QBDifficulty,difficulty_id)
    if not d:raise HTTPException(404,'سطح دشواری یافت نشد')
    if 'title' in body:
        title=str(body['title']).strip()
        if not title:raise HTTPException(422,'عنوان سطح دشواری الزامی است')
        d.title=title[:80]
    if 'weight' in body:d.weight=_int_value(body['weight'],'وزن دشواری',1,1,100)
    if 'is_active' in body:d.is_active=bool(body['is_active'])
    db.commit();return {'ok':True}

@router.post('/exams')
def create_exam(body:dict,user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_cap(db,user,'create_exam'); title=str(body.get('title','')).strip(); ids=body.get('question_ids') or []; visibility=body.get('visibility','private')
    if visibility not in {'private','module','public'}: raise HTTPException(422,'سطح دسترسی آزمون نامعتبر است')
    if not title or not isinstance(ids,list) or not ids or len(ids)>300: raise HTTPException(422,'عنوان و حداقل یک سؤال لازم است')
    try:ids=[int(x) for x in ids]
    except (TypeError,ValueError):raise HTTPException(422,'شناسه سؤال نامعتبر است')
    if len(set(ids))!=len(ids):raise HTTPException(422,'سؤال تکراری در آزمون مجاز نیست')
    qs=[]
    for qid in ids:
        q=db.get(QBQuestion,int(qid))
        if not q or q.status!='approved' or q.is_deleted: raise HTTPException(422,'یکی از سؤال‌ها در دسترس نیست')
        subject_allowed(db,user,q.subject_id,q.category_id);qs.append(q)
    duration=_int_value(body.get('duration_seconds',0),'مدت آزمون',0,0,86400);penalty=_float_value(body.get('negative_marking',0),'نمره منفی',0,0,1)
    exam=QBExam(title=title[:220],description=str(body.get('description',''))[:4000],owner_id=user.id,visibility=visibility,status='draft');db.add(exam);db.flush();log(db,user,'exam.create','exam',exam.id)
    ver=QBExamVersion(exam_id=exam.id,version=1,config={'duration_seconds':duration,'negative_marking':penalty});db.add(ver);db.flush()
    for i,q in enumerate(qs):
        options=[{'body':o.body,'image_id':o.image_id} for o in db.scalars(select(QBQuestionOption).where(QBQuestionOption.question_id==q.id).order_by(QBQuestionOption.sort_order)).all()]
        db.add(QBExamVersionQuestion(version_id=ver.id,question_id=q.id,position=i,snapshot={'question_type':q.question_type,'text':q.text,'image_id':q.image_id,'options':options,'explanation':q.explanation,'source':q.source,'subject_id':q.subject_id,'category_id':q.category_id},answer_key=q.answer_key,points=1.0))
    db.commit();return {'id':exam.id,'title':exam.title,'version':1,'status':exam.status}

@router.post('/exams/build-random')
def build_random_exam(body:dict,user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_cap(db,user,'create_exam')
    total=_int_value(body.get('total_questions',0),'تعداد سؤال',0,1,300);sid=_int_value(body.get('subject_id'), 'درس',0,1)
    title=str(body.get('title','')).strip()
    visibility=body.get('visibility','private')
    if visibility not in {'private','module','public'}:raise HTTPException(422,'سطح دسترسی آزمون نامعتبر است')
    if not title:raise HTTPException(422,'عنوان آزمون الزامی است')
    _subject(db,sid)
    cid=body.get('category_id')
    if cid:_category(db,int(cid),sid)
    subject_allowed(db,user,sid,int(cid) if cid else None)
    base=select(QBQuestion).where(QBQuestion.subject_id==sid,QBQuestion.status=='approved',QBQuestion.is_deleted==False)
    avoid_previous=bool(body.get('avoid_previous',True))
    if avoid_previous:
        seen=set(db.scalars(select(QBExamVersionQuestion.question_id).join(QBAttempt,QBAttempt.version_id==QBExamVersionQuestion.version_id).where(QBAttempt.user_id==user.id,QBExamVersionQuestion.question_id.is_not(None))).all())
        if seen:base=base.where(QBQuestion.id.not_in(seen))
    if cid:
        allowed={int(cid)};changed=True
        while changed:
            changed=False
            for child in db.scalars(select(QBCategory).where(QBCategory.subject_id==sid,QBCategory.parent_id.in_(allowed))).all():
                if child.id not in allowed:allowed.add(child.id);changed=True
        base=base.where(QBQuestion.category_id.in_(allowed))
    if user.role!=OWNER and not can_scope(db,user,sid,None):
        accessible={c.id for c in db.scalars(select(QBCategory).where(QBCategory.subject_id==sid)).all() if can_scope(db,user,sid,c.id)}
        if cid:accessible &= allowed
        base=base.where(QBQuestion.category_id.in_(accessible) if accessible else QBQuestion.id==-1)
    mix=body.get('difficulty_mix') or {}
    if not isinstance(mix,dict):raise HTTPException(422,'ترکیب دشواری نامعتبر است')
    chosen=[];shortages=[]
    if mix:
        try:parsed={_int_value(k,'شناسه دشواری',0,1):_float_value(v,'درصد دشواری',0,0,100) for k,v in mix.items()}
        except (TypeError,ValueError):raise HTTPException(422,'ترکیب دشواری نامعتبر است')
        if abs(sum(parsed.values())-100)>0.01:raise HTTPException(422,'مجموع درصد دشواری باید دقیقاً ۱۰۰ باشد')
        exact={k:total*v/100 for k,v in parsed.items()};alloc={k:int(v) for k,v in exact.items()};left=total-sum(alloc.values())
        for k in sorted(exact,key=lambda x:exact[x]-alloc[x],reverse=True)[:left]:alloc[k]+=1
        for did,count in alloc.items():
            if not count:continue
            stmt=base.where(QBQuestion.difficulty_id==did).order_by(func.random()).limit(count)
            rows=db.scalars(stmt).all()
            if len(rows)<count:shortages.append({'difficulty_id':did,'required':count,'available':len(rows)})
            chosen.extend(rows)
    else:
        chosen=db.scalars(base.order_by(func.random()).limit(total)).all()
        if len(chosen)<total:shortages=[{'required':total,'available':len(chosen)}]
    if shortages:raise HTTPException(409,detail={'message':'تعداد سؤال کافی برای ترکیب درخواستی وجود ندارد؛ ترکیب تغییر داده نشد','shortages':shortages})
    # دفاع در برابر scope ناقص در سطح تک‌تک سؤال‌ها
    if any(not can_scope(db,user,q.subject_id,q.category_id) for q in chosen):raise HTTPException(403,'سؤال خارج از محدوده دسترسی انتخاب شد')
    exam=QBExam(title=title[:220],description=str(body.get('description',''))[:4000],owner_id=user.id,visibility=visibility,status='draft');db.add(exam);db.flush();log(db,user,'exam.create_random','exam',exam.id,{'question_count':len(chosen)})
    config={'duration_seconds':_int_value(body.get('duration_seconds',0),'مدت آزمون',0,0,86400),'negative_marking':_float_value(body.get('negative_marking',0),'نمره منفی',0,0,1),'selection':'random','difficulty_mix':mix,'avoid_previous':avoid_previous}
    ver=QBExamVersion(exam_id=exam.id,version=1,config=config);db.add(ver);db.flush()
    for i,q in enumerate(chosen):
        opts=[{'body':o.body,'image_id':o.image_id} for o in db.scalars(select(QBQuestionOption).where(QBQuestionOption.question_id==q.id).order_by(QBQuestionOption.sort_order)).all()]
        db.add(QBExamVersionQuestion(version_id=ver.id,question_id=q.id,position=i,snapshot={'question_type':q.question_type,'text':q.text,'image_id':q.image_id,'options':opts,'explanation':q.explanation,'source':q.source,'subject_id':q.subject_id,'category_id':q.category_id},answer_key=q.answer_key,points=1.0))
    db.commit();return {'id':exam.id,'title':exam.title,'version':1,'question_count':len(chosen),'status':'draft','difficulty_mix':mix}

@router.get('/exams')
def exams(user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_cap(db,user,'take_exam'); rows=db.scalars(select(QBExam).where(QBExam.status=='published',QBExam.visibility!='private').order_by(QBExam.created_at.desc())).all()
    rows += db.scalars(select(QBExam).where(QBExam.owner_id==user.id)).all()
    if user.role==OWNER: rows += db.scalars(select(QBExam).where(QBExam.status=='published')).all()
    else: rows += db.scalars(select(QBExam).join(QBExamAccess,QBExamAccess.exam_id==QBExam.id).where(QBExam.status=='published',QBExamAccess.user_id==user.id)).all()
    rows=list({e.id:e for e in rows}.values())
    return [{'id':e.id,'title':e.title,'description':e.description,'status':e.status,'visibility':e.visibility,'current_version':e.current_version,'owner_id':e.owner_id,'can_manage':e.owner_id==user.id or user.role==OWNER} for e in rows]

@router.get('/exam-users')
def exam_users(user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_cap(db,user,'manage_exams')
    rows=db.scalars(select(User).join(QBUserAccess,QBUserAccess.user_id==User.id).where(QBUserAccess.enabled==True,User.is_active==True).order_by(User.name,User.id)).all()
    access={x.user_id:x for x in db.scalars(select(QBUserAccess).where(QBUserAccess.enabled==True)).all()}
    return [{'id':u.id,'name':u.name,'email':u.email,'role':access[u.id].role} for u in rows]

@router.get('/exams/{eid}/access')
def get_exam_access(eid:int,user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_cap(db,user,'manage_exams'); exam=db.get(QBExam,eid)
    if not exam or (exam.owner_id!=user.id and user.role!=OWNER):raise HTTPException(404,'آزمون یافت نشد')
    ids=db.scalars(select(QBExamAccess.user_id).where(QBExamAccess.exam_id==eid)).all()
    return {'visibility':exam.visibility,'user_ids':ids}

@router.post('/exams/{eid}/unpublish')
def unpublish_exam(eid:int,user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_cap(db,user,'manage_exams'); exam=db.get(QBExam,eid)
    if not exam or (exam.owner_id!=user.id and user.role!=OWNER):raise HTTPException(404,'آزمون یافت نشد')
    if db.scalar(select(QBAttempt.id).where(QBAttempt.exam_id==eid,QBAttempt.status=='in_progress')):
        raise HTTPException(409,'تا پایان آزمون‌های در حال اجرا امکان لغو انتشار وجود ندارد')
    exam.status='draft';log(db,user,'exam.unpublish','exam',eid,{'version':exam.current_version});db.commit();return {'ok':True,'status':'draft'}

@router.post('/exams/{eid}/versions')
def create_exam_version(eid:int,body:dict,user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_cap(db,user,'manage_exams');exam=db.get(QBExam,eid)
    if not exam or (exam.owner_id!=user.id and user.role!=OWNER):raise HTTPException(404,'آزمون یافت نشد')
    ids=body.get('question_ids') or []
    if not isinstance(ids,list) or not ids or len(ids)>300 or len(set(ids))!=len(ids):raise HTTPException(422,'فهرست سؤال‌ها نامعتبر است')
    qs=[]
    for qid in ids:
        q=db.get(QBQuestion,int(qid))
        if not q or q.status!='approved' or q.is_deleted:raise HTTPException(422,'یکی از سؤال‌ها در دسترس نیست')
        subject_allowed(db,user,q.subject_id,q.category_id);qs.append(q)
    ver_no=exam.current_version+1
    old=db.scalar(select(QBExamVersion).where(QBExamVersion.exam_id==eid,QBExamVersion.version==exam.current_version))
    config=dict(old.config or {}) if old else {}
    config.update({k:v for k,v in body.items() if k in {'duration_seconds','negative_marking'}})
    config['duration_seconds']=_int_value(config.get('duration_seconds',0),'مدت آزمون',0,0,86400);config['negative_marking']=_float_value(config.get('negative_marking',0),'نمره منفی',0,0,1)
    ver=QBExamVersion(exam_id=eid,version=ver_no,config=config);db.add(ver);db.flush()
    for i,q in enumerate(qs):
        opts=[{'body':o.body,'image_id':o.image_id} for o in db.scalars(select(QBQuestionOption).where(QBQuestionOption.question_id==q.id).order_by(QBQuestionOption.sort_order)).all()]
        db.add(QBExamVersionQuestion(version_id=ver.id,question_id=q.id,position=i,snapshot={'question_type':q.question_type,'text':q.text,'image_id':q.image_id,'options':opts,'explanation':q.explanation,'source':q.source,'subject_id':q.subject_id,'category_id':q.category_id},answer_key=q.answer_key,points=1.0))
    exam.current_version=ver_no;exam.status='draft';log(db,user,'exam.new_version','exam',exam.id,{'version':ver_no});db.commit();return {'ok':True,'version':ver_no,'status':'draft'}

@router.put('/exams/{eid}/access')
def set_exam_access(eid:int,body:dict,user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_cap(db,user,'manage_exams');exam=db.get(QBExam,eid)
    if not exam or (exam.owner_id!=user.id and user.role!=OWNER):raise HTTPException(404,'آزمون یافت نشد')
    ids=body.get('user_ids') or []
    if not isinstance(ids,list) or len(ids)>1000:raise HTTPException(422,'فهرست کاربران نامعتبر است')
    try:normalized_ids=[int(x) for x in ids]
    except (TypeError,ValueError):raise HTTPException(422,'شناسه کاربر نامعتبر است')
    valid=set(db.scalars(select(User.id).join(QBUserAccess,QBUserAccess.user_id==User.id).where(
        User.id.in_(normalized_ids),User.is_active==True,QBUserAccess.enabled==True)).all()) if normalized_ids else set()
    if len(valid)!=len(set(normalized_ids)):raise HTTPException(422,'فقط کاربران فعال دارای دسترسی بانک سؤال را می‌توان به آزمون خصوصی افزود')
    db.query(QBExamAccess).filter_by(exam_id=eid).delete()
    for uid in valid:db.add(QBExamAccess(exam_id=eid,user_id=uid))
    exam.visibility='private';log(db,user,'exam.access_update','exam',eid,{'assigned':len(valid)});db.commit();return {'ok':True,'assigned':len(valid)}

@router.get('/exams/{eid}/attempts')
def exam_attempts(eid:int,user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_cap(db,user,'view_all_results')
    exam=db.get(QBExam,eid)
    if not exam:raise HTTPException(404,'آزمون یافت نشد')
    rows=db.scalars(select(QBAttempt).where(QBAttempt.exam_id==eid).order_by(QBAttempt.started_at.desc())).all()
    return [{'id':a.id,'user_id':a.user_id,'status':a.status,'score':a.score,'max_score':a.max_score,'started_at':a.started_at.isoformat()} for a in rows]

@router.post('/exams/{eid}/publish')
def publish_exam(eid:int,user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_cap(db,user,'publish_exam');e=db.get(QBExam,eid)
    if not e:raise HTTPException(404,'آزمون یافت نشد')
    if e.owner_id!=user.id and user.role!=OWNER and 'manage_exams' not in capabilities(db,user):raise HTTPException(403,'دسترسی ندارید')
    ver=db.scalar(select(QBExamVersion).where(QBExamVersion.exam_id==e.id,QBExamVersion.version==e.current_version))
    if ver:
        for item in db.scalars(select(QBExamVersionQuestion).where(QBExamVersionQuestion.version_id==ver.id)).all():
            snap=item.snapshot or {}
            if snap.get('subject_id') and not can_scope(db,user,snap['subject_id'],snap.get('category_id')):raise HTTPException(403,'آزمون شامل سؤالی خارج از محدوده مجاز است')
    e.status='published';log(db,user,'exam.publish','exam',e.id,{'version':e.current_version});db.commit();return {'ok':True}

@router.post('/exams/{eid}/attempts')
def start_attempt(eid:int,user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_cap(db,user,'take_exam');rate_limit(f'qb:attempt:{user.id}',30,3600);e=db.get(QBExam,eid)
    if not e or e.status!='published':raise HTTPException(404,'آزمون منتشرشده یافت نشد')
    if e.visibility=='private' and e.owner_id!=user.id and not db.scalar(select(QBExamAccess.id).where(QBExamAccess.exam_id==eid,QBExamAccess.user_id==user.id)):raise HTTPException(403,'به این آزمون دسترسی ندارید')
    existing=db.scalar(select(QBAttempt).where(QBAttempt.exam_id==eid,QBAttempt.user_id==user.id,QBAttempt.status=='in_progress').order_by(QBAttempt.started_at.desc()))
    if existing:
        qs=db.scalars(select(QBExamVersionQuestion).where(QBExamVersionQuestion.version_id==existing.version_id).order_by(QBExamVersionQuestion.position)).all()
        saved=db.scalars(select(QBAttemptAnswer).where(QBAttemptAnswer.attempt_id==existing.id)).all();amap={x.version_question_id:x.answer for x in saved}
        return {'attempt_id':existing.id,'revision':existing.revision,'deadline_at':existing.deadline_at.isoformat() if existing.deadline_at else None,'questions':[{**_attempt_question(x),'answer':amap.get(x.id,{})} for x in qs],'resumed':True}
    ver=db.scalar(select(QBExamVersion).where(QBExamVersion.exam_id==eid,QBExamVersion.version==e.current_version))
    if not ver:raise HTTPException(409,'نسخه آزمون ناقص است')
    dur=int((ver.config or {}).get('duration_seconds',0)); now=utcnow(); a=QBAttempt(exam_id=eid,version_id=ver.id,user_id=user.id,started_at=now,deadline_at=now+timedelta(seconds=dur) if dur else None);db.add(a);db.flush();log(db,user,'attempt.start','attempt',a.id,{'exam_id':eid,'version_id':ver.id});db.commit()
    qs=db.scalars(select(QBExamVersionQuestion).where(QBExamVersionQuestion.version_id==ver.id).order_by(QBExamVersionQuestion.position)).all()
    return {'attempt_id':a.id,'revision':a.revision,'deadline_at':a.deadline_at.isoformat() if a.deadline_at else None,'questions':[{**_attempt_question(x),'answer':{}} for x in qs],'resumed':False}

@router.get('/attempts/{aid}')
def get_attempt(aid:int,user:User=Depends(current_user),db:Session=Depends(get_db)):
    a=db.get(QBAttempt,aid)
    if not a or (a.user_id!=user.id and user.role!=OWNER):raise HTTPException(404,'آزمون یافت نشد')
    qs=db.scalars(select(QBExamVersionQuestion).where(QBExamVersionQuestion.version_id==a.version_id).order_by(QBExamVersionQuestion.position)).all()
    ans=db.scalars(select(QBAttemptAnswer).where(QBAttemptAnswer.attempt_id==aid)).all(); amap={x.version_question_id:x.answer for x in ans}
    return {'id':a.id,'status':a.status,'revision':a.revision,'deadline_at':a.deadline_at.isoformat() if a.deadline_at else None,'questions':[{**_attempt_question(x),'answer':amap.get(x.id,{})} for x in qs]}

@router.put('/attempts/{aid}/answers/{vqid}')
def save_answer(aid:int,vqid:int,body:dict,user:User=Depends(current_user),db:Session=Depends(get_db)):
    a=db.get(QBAttempt,aid)
    if not a or a.user_id!=user.id:raise HTTPException(404,'آزمون یافت نشد')
    if a.status!='in_progress':raise HTTPException(409,'آزمون بسته شده است')
    now=utcnow()
    if a.deadline_at and now>=a.deadline_at:raise HTTPException(409,'زمان آزمون به پایان رسیده است؛ آزمون را ثبت نهایی کنید')
    expected=body.get('expected_revision')
    if expected is None:raise HTTPException(422,'نسخه پاسخ الزامی است')
    try:expected=int(expected)
    except (TypeError,ValueError):raise HTTPException(422,'نسخه پاسخ نامعتبر است')
    vq=db.get(QBExamVersionQuestion,vqid)
    if not vq or vq.version_id!=a.version_id:raise HTTPException(404,'سؤال آزمون یافت نشد')
    row=db.scalar(select(QBAttemptAnswer).where(QBAttemptAnswer.attempt_id==aid,QBAttemptAnswer.version_question_id==vqid))
    if not row:row=QBAttemptAnswer(attempt_id=aid,version_question_id=vqid);db.add(row)
    answer=body.get('answer') or {}
    if not isinstance(answer,dict) or len(json.dumps(answer,ensure_ascii=False))>12000:raise HTTPException(413,'پاسخ نامعتبر یا بیش از حد طولانی است')
    typ=vq.snapshot.get('question_type')
    if typ=='essay' and len(str(answer.get('text','')))>10000:raise HTTPException(422,'پاسخ تشریحی بیش از حد طولانی است')
    if typ in {'single_choice','multiple_choice'}:
        indices=answer.get('correct',[])
        if not isinstance(indices,list) or any(not isinstance(i,int) or i<0 or i>=len(vq.snapshot.get('options',[])) for i in indices):raise HTTPException(422,'گزینه انتخاب‌شده نامعتبر است')
        if typ=='single_choice' and len(indices)>1:raise HTTPException(422,'فقط یک گزینه انتخاب کنید')
    if typ=='true_false' and answer.get('value') not in (True,False,None):raise HTTPException(422,'پاسخ درست/نادرست نامعتبر است')
    cas=db.execute(update(QBAttempt).where(QBAttempt.id==aid,QBAttempt.user_id==user.id,QBAttempt.status=='in_progress',QBAttempt.revision==expected).values(revision=QBAttempt.revision+1).execution_options(synchronize_session=False))
    if cas.rowcount!=1:db.rollback();raise HTTPException(409,'پاسخ جدیدتری ثبت شده یا آزمون بسته شده است؛ وضعیت را تازه‌سازی کنید')
    row.answer=answer;row.flagged=bool(body.get('flagged',False));db.commit();return {'ok':True,'revision':expected+1}

@router.post('/attempts/{aid}/submit')
def submit_attempt(aid:int,user:User=Depends(current_user),db:Session=Depends(get_db)):
    a=db.get(QBAttempt,aid)
    if not a or a.user_id!=user.id:raise HTTPException(404,'آزمون یافت نشد')
    if a.status in {'submitted','graded','expired','grading'}:return {'ok':True,'status':a.status,'score':a.score}
    now=utcnow();expired=bool(a.deadline_at and now>=a.deadline_at);new_status='expired' if expired else 'submitted'
    cas=db.execute(update(QBAttempt).where(QBAttempt.id==aid,QBAttempt.user_id==user.id,QBAttempt.status=='in_progress').values(status=new_status,submitted_at=now).execution_options(synchronize_session=False))
    if cas.rowcount!=1:
        db.rollback();db.refresh(a)
        return {'ok':True,'status':a.status,'score':a.score}
    db.flush();db.expire(a);a=db.get(QBAttempt,aid)
    qs=db.scalars(select(QBExamVersionQuestion).where(QBExamVersionQuestion.version_id==a.version_id)).all(); ans=db.scalars(select(QBAttemptAnswer).where(QBAttemptAnswer.attempt_id==aid)).all(); amap={x.version_question_id:x.answer for x in ans}
    total=0.0;score=0.0;manual=False
    ver=db.get(QBExamVersion,a.version_id); penalty=float((ver.config or {}).get('negative_marking',0) or 0)
    penalty=max(0.0,min(penalty,1.0))
    for q in qs:
        total+=q.points; typ=q.snapshot.get('question_type'); answer=amap.get(q.id,{})
        if typ=='essay':
            if str(answer.get('text','')).strip(): manual=True
            continue
        key=q.answer_key or {}; val=answer.get('value')
        if typ in {'single_choice','multiple_choice'}:
            correct=set(key.get('correct',[])); given=set(answer.get('correct',[])); answered=bool(given);ok=answered and given==correct
        else:
            answered=val in (True,False);ok=answered and val is key.get('value')
        if ok:score+=q.points
        elif answered:score-=q.points*penalty
    a.max_score=total;a.score=max(0.0,score) if not manual else None;a.status='grading' if manual else ('expired' if expired else 'graded');a.submitted_at=now;log(db,user,'attempt.submit','attempt',a.id,{'status':a.status,'score':a.score});db.commit()
    return {'ok':True,'status':a.status,'score':a.score,'max_score':a.max_score,'manual_grading':manual}

@router.post('/attempts/{aid}/grade-essay')
def grade_essay(aid:int,body:dict,user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_cap(db,user,'view_all_results')
    if user.role!=OWNER:raise HTTPException(403,'نمره‌دهی نهایی فقط در اختیار مدیر کل است')
    attempt=db.get(QBAttempt,aid)
    if not attempt or attempt.status not in {'grading','graded'}:raise HTTPException(404,'آزمون در انتظار نمره‌دهی یافت نشد')
    vqid=int(body.get('version_question_id') or 0);vq=db.get(QBExamVersionQuestion,vqid)
    if not vq or vq.version_id!=attempt.version_id or vq.snapshot.get('question_type')!='essay':raise HTTPException(422,'سؤال تشریحی نامعتبر است')
    if vq.snapshot.get('subject_id') and not can_scope(db,user,vq.snapshot['subject_id'],vq.snapshot.get('category_id')):raise HTTPException(404,'سؤال تشریحی یافت نشد')
    score=_float_value(body.get('score',-1),'نمره',-1,0,vq.points)
    grade=db.scalar(select(QBAttemptGrade).where(QBAttemptGrade.attempt_id==aid,QBAttemptGrade.version_question_id==vqid))
    if not grade:grade=QBAttemptGrade(attempt_id=aid,version_question_id=vqid,grader_id=user.id);db.add(grade)
    grade.score=score;grade.feedback=str(body.get('feedback',''))[:4000]
    db.flush()
    essays=db.scalars(select(QBExamVersionQuestion).where(QBExamVersionQuestion.version_id==attempt.version_id)).all()
    essay_ids=[x.id for x in essays if x.snapshot.get('question_type')=='essay']
    grades=db.scalars(select(QBAttemptGrade).where(QBAttemptGrade.attempt_id==aid)).all();grade_map={g.version_question_id:g.score for g in grades}
    if all(x in grade_map for x in essay_ids):
        answers=db.scalars(select(QBAttemptAnswer).where(QBAttemptAnswer.attempt_id==aid)).all();amap={x.version_question_id:x.answer for x in answers};total=sum(x.points for x in essays);score_sum=0.0
        ver=db.get(QBExamVersion,attempt.version_id);penalty=max(0.0,min(float((ver.config or {}).get('negative_marking',0) or 0),1.0))
        for x in essays:
            if x.snapshot.get('question_type')=='essay':score_sum+=grade_map.get(x.id,0)
            else:
                ans=amap.get(x.id,{});key=x.answer_key or {};typ=x.snapshot.get('question_type')
                if typ in {'single_choice','multiple_choice'}:
                    given=set(ans.get('correct',[]));answered=bool(given);ok=answered and given==set(key.get('correct',[]))
                else:
                    val=ans.get('value');answered=val in (True,False);ok=answered and val is key.get('value')
                if ok:score_sum+=x.points
                elif answered:score_sum-=x.points*penalty
        attempt.score=max(0.0,score_sum);attempt.max_score=total;attempt.status='graded'
    log(db,user,'attempt.grade_essay','attempt',attempt.id,{'question_id':vq.question_id,'score':score});db.commit();return {'ok':True,'status':attempt.status,'score':attempt.score,'max_score':attempt.max_score}

@router.get('/attempts/{aid}/review')
def attempt_review(aid:int,user:User=Depends(current_user),db:Session=Depends(get_db)):
    attempt=db.get(QBAttempt,aid)
    if not attempt or (attempt.user_id!=user.id and user.role!=OWNER):raise HTTPException(404,'نتیجه آزمون یافت نشد')
    if attempt.status not in {'graded','expired'} or attempt.score is None:raise HTTPException(403,'پاسخ‌نامه پس از نمره‌دهی نهایی در دسترس است')
    qs=db.scalars(select(QBExamVersionQuestion).where(QBExamVersionQuestion.version_id==attempt.version_id).order_by(QBExamVersionQuestion.position)).all()
    answers=db.scalars(select(QBAttemptAnswer).where(QBAttemptAnswer.attempt_id==aid)).all();amap={x.version_question_id:x.answer for x in answers}
    grades=db.scalars(select(QBAttemptGrade).where(QBAttemptGrade.attempt_id==aid)).all();gmap={x.version_question_id:x for x in grades}
    return {'id':attempt.id,'score':attempt.score,'max_score':attempt.max_score,'questions':[{'id':q.id,'position':q.position,**(q.snapshot or {}),'answer':amap.get(q.id,{}),'answer_key':q.answer_key,'manual_grade':({'score':gmap[q.id].score,'feedback':gmap[q.id].feedback} if q.id in gmap else None)} for q in qs]}

@router.get('/results')
def results(user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_cap(db,user,'view_own_results')
    rows=db.scalars(select(QBAttempt).where(QBAttempt.user_id==user.id).order_by(QBAttempt.started_at.desc()).limit(100)).all()
    return [{'id':a.id,'exam_id':a.exam_id,'status':a.status,'score':a.score,'max_score':a.max_score,'started_at':a.started_at.isoformat()} for a in rows]

@router.get('/admin/users')
def access_users(user:User=Depends(require_owner),db:Session=Depends(get_db)):
    rows=db.scalars(select(User).order_by(User.id.desc()).limit(500)).all(); acc={x.user_id:x for x in db.scalars(select(QBUserAccess)).all()}
    return [{'id':u.id,'name':u.name,'email':u.email,'role':u.role,'access':({'enabled':acc[u.id].enabled,'role':acc[u.id].role,'capabilities':acc[u.id].capabilities} if u.id in acc else None)} for u in rows]

@router.put('/admin/users/{uid}/access')
def set_access(uid:int,body:dict,user:User=Depends(require_owner),db:Session=Depends(get_db)):
    target=db.get(User,uid)
    if not target:raise HTTPException(404,'کاربر یافت نشد')
    role=body.get('role','participant'); caps=body.get('capabilities',list(ROLE_CAPS.get(role,[])))
    if role not in ROLE_CAPS:raise HTTPException(422,'نقش نامعتبر است')
    if not isinstance(caps,list) or any(c not in CAPS for c in caps):raise HTTPException(422,'مجوز نامعتبر است')
    row=db.scalar(select(QBUserAccess).where(QBUserAccess.user_id==uid))
    if not row:row=QBUserAccess(user_id=uid);db.add(row)
    row.enabled=bool(body.get('enabled',True));row.role=role;row.capabilities=caps;row.updated_by=user.id
    scope_rows=body.get('scopes',[])
    if not isinstance(scope_rows,list) or len(scope_rows)>500:raise HTTPException(422,'محدوده‌های دسترسی نامعتبر است')
    for scope in scope_rows:
        sid=int(scope.get('subject_id') or 0);cid=int(scope['category_id']) if scope.get('category_id') else None
        if not db.get(QBSubject,sid) or (cid and (not db.get(QBCategory,cid) or db.get(QBCategory,cid).subject_id!=sid)):raise HTTPException(422,'درس یا دسته‌بندی محدوده دسترسی نامعتبر است')
    db.query(QBUserScope).filter_by(user_id=uid).delete()
    for s in scope_rows:
        if s.get('subject_id'):
            db.add(QBUserScope(user_id=uid,subject_id=int(s['subject_id']),category_id=int(s['category_id']) if s.get('category_id') else None,include_descendants=bool(s.get('include_descendants',True))))
    log(db,user,'user_access.update','user',uid,{'enabled':row.enabled,'role':role,'scopes':len(scope_rows)})
    db.commit();return {'ok':True}

class _ImportLookup:
    """تبدیل عنوان درس/مبحث/سطح به شناسه برای ورود گروهی (بدون حساسیت به فاصله و حروف)."""
    def __init__(self, db):
        self.db=db;self._subjects=None;self._difficulties=None;self._cats={}
    @staticmethod
    def _norm(x):return ' '.join(str(x or '').replace('\u200c',' ').casefold().split())
    def subject_id(self,title):
        if self._subjects is None:
            self._subjects={}
            for x in self.db.scalars(select(QBSubject).where(QBSubject.is_active==True)).all():self._subjects.setdefault(self._norm(x.title),[]).append(x.id)
        ids=self._subjects.get(self._norm(title),[])
        if not ids:raise ValueError(f'درس «{title}» پیدا نشد؛ عنوان دقیق درس یا subject_id را بنویسید')
        if len(ids)>1:raise ValueError(f'چند درس با عنوان «{title}» وجود دارد؛ از subject_id استفاده کنید')
        return ids[0]
    def category_id(self,subject_id,path):
        cats=self._cats.get(subject_id)
        if cats is None:
            cats=self._cats[subject_id]=self.db.scalars(select(QBCategory).where(QBCategory.subject_id==subject_id,QBCategory.is_active==True)).all()
        parts=[self._norm(p) for p in str(path).replace('/','>').split('>') if p.strip()]
        if not parts:return None
        parent=None
        for i,part in enumerate(parts):
            found=[c for c in cats if self._norm(c.title)==part and ((parent is None and (len(parts)==1 or c.parent_id is None)) or (parent is not None and c.parent_id==parent))]
            if not found and i==0 and len(parts)>1:found=[c for c in cats if self._norm(c.title)==part]
            if not found:raise ValueError(f'مبحث «{path}» در این درس پیدا نشد')
            if len(found)>1:raise ValueError(f'چند مبحث با عنوان «{path}» وجود دارد؛ از category_id یا مسیر «والد > فرزند» استفاده کنید')
            parent=found[0].id
        return parent
    def difficulty_id(self,title):
        if self._difficulties is None:
            self._difficulties={self._norm(x.title):x.id for x in self.db.scalars(select(QBDifficulty).where(QBDifficulty.is_active==True)).all()}
        did=self._difficulties.get(self._norm(title))
        if did is None:raise ValueError(f'سطح دشواری «{title}» تعریف نشده است')
        return did

def _read_csv_rows(data:bytes):
    text=data.decode('utf-8-sig')
    sample=text[:4096].splitlines()[0] if text.strip() else ''
    delimiter=max([',',';','\t'],key=sample.count) if sample else ','
    reader=csv.DictReader(io.StringIO(text),delimiter=delimiter)
    if not reader.fieldnames:raise ValueError('فایل CSV سطر عنوان (header) ندارد')
    rows=[]
    for raw in reader:
        item={k.strip():v for k,v in raw.items() if isinstance(k,str) and k.strip()}   # ستون‌های اضافه (کلید None) نادیده گرفته می‌شود
        if any(str(v or '').strip() for v in item.values()):rows.append(item)
    return rows

@router.get('/imports/guide')
def import_guide(user:User=Depends(current_user),db:Session=Depends(get_db)):
    """راهنمای قالب ورودی + فهرست درس‌ها/مبحث‌ها/سطوح که کاربر می‌تواند در فایل به‌کار ببرد."""
    require_cap(db,user,'create_question')
    from .importer import EXAMPLE_ROWS,FIELD_GUIDE
    subs=[]
    for s in db.scalars(select(QBSubject).where(QBSubject.is_active==True).order_by(QBSubject.title)).all():
        cats=db.scalars(select(QBCategory).where(QBCategory.subject_id==s.id,QBCategory.is_active==True).order_by(QBCategory.sort_order,QBCategory.id)).all()
        if not (can_scope(db,user,s.id,None) or any(can_scope(db,user,s.id,c.id) for c in cats)):continue
        subs.append({'id':s.id,'title':s.title,'categories':[{'id':c.id,'title':c.title,'parent_id':c.parent_id} for c in cats if can_scope(db,user,s.id,c.id)]})
    diffs=[{'id':d.id,'title':d.title} for d in db.scalars(select(QBDifficulty).where(QBDifficulty.is_active==True)).all()]
    example=[dict(r) for r in EXAMPLE_ROWS]
    if subs:   # نمونه با نام درس واقعی کاربر ساخته شود تا مستقیماً قابل استفاده باشد
        for r in example:r['subject']=subs[0]['title']
        cat=subs[0]['categories'][0]['title'] if subs[0]['categories'] else None
        for r in example:
            if cat:r['category']=cat
            else:r.pop('category',None)
        if diffs:example[0]['difficulty']=diffs[0]['title']
        else:example[0].pop('difficulty',None)
    else:
        for r in example:r.pop('category',None);r.pop('difficulty',None)
    return {'fields':FIELD_GUIDE,'example':example,'subjects':subs,'difficulties':diffs,'limits':{'max_rows':400,'max_bytes':5*1024*1024}}

@router.post('/imports/file')
async def import_file(file:UploadFile=File(...),user:User=Depends(current_user),db:Session=Depends(get_db)):
    from .importer import extract_rows
    require_cap(db,user,'create_question');rate_limit(f'qb:import:{user.id}',30,3600);name=(file.filename or '').lower();data=await file.read(5*1024*1024+1)
    if len(data)>5*1024*1024:raise HTTPException(413,'حداکثر حجم فایل واردسازی ۵ مگابایت است')
    try:
        if name.endswith('.json'):
            rows=extract_rows(json.loads(data.decode('utf-8-sig')));fmt='json'
        elif name.endswith('.csv'):
            rows=_read_csv_rows(data);fmt='csv'
        else:raise HTTPException(415,'فقط فایل CSV یا JSON مجاز است')
    except HTTPException:raise
    except UnicodeDecodeError:raise HTTPException(422,'فایل با کدگذاری UTF-8 ذخیره نشده است؛ آن را با UTF-8 ذخیره کنید (در Excel: CSV UTF-8)')
    except json.JSONDecodeError as exc:raise HTTPException(422,f'JSON معتبر نیست: {exc.msg} (خط {exc.lineno}، ستون {exc.colno})')
    except ValueError as exc:raise HTTPException(422,str(exc))
    except Exception:raise HTTPException(422,'ساختار فایل قابل‌خواندن نیست؛ ستون‌های CSV و JSON را بررسی کنید')
    return import_preview({'format':fmt,'rows':rows},user,db)

@router.post('/imports/preview')
def import_preview(body:dict,user:User=Depends(current_user),db:Session=Depends(get_db)):
    from .importer import normalize_row,extract_rows
    require_cap(db,user,'create_question');rate_limit(f'qb:import:{user.id}',30,3600)
    fmt=body.get('format','json'); rows=body.get('rows')
    if isinstance(rows,dict):
        try:rows=extract_rows(rows)
        except ValueError as exc:raise HTTPException(422,str(exc))
    if fmt not in {'json','csv'} or not isinstance(rows,list) or not rows or len(rows)>400:
        raise HTTPException(422,'فایل باید شامل ۱ تا ۴۰۰ ردیف JSON/CSV معتبر باشد')
    lookup=_ImportLookup(db);report=[]; valid=[]; seen_fingerprints=set()
    for i,row in enumerate(rows):
        try:
            norm=normalize_row(row,lookup)
            qtype,txt,opts=validate_question(norm);sid=norm['subject_id'];_subject(db,sid);cid=norm['category_id']
            if cid:_category(db,cid,sid)
            if norm['difficulty_id'] and not db.scalar(select(QBDifficulty.id).where(QBDifficulty.id==norm['difficulty_id'],QBDifficulty.is_active==True)):raise ValueError('سطح دشواری نامعتبر است')
            subject_allowed(db,user,sid,cid)
            fp=fingerprint(txt,qtype); duplicate=bool(db.scalar(select(QBQuestion.id).where(QBQuestion.fingerprint==fp,QBQuestion.is_deleted==False))) or fp in seen_fingerprints
            if duplicate: raise ValueError('سؤال تکراری است (متن مشابه در بانک یا در همین فایل وجود دارد)')
            seen_fingerprints.add(fp)
            valid.append({**norm,'question_type':qtype,'text':txt,'options':opts,'fingerprint':fp})
            report.append({'row':i+1,'valid':True,'duplicate':False,'type':qtype,'text':txt[:80]})
        except Exception as exc:
            db.rollback() if not isinstance(exc,(HTTPException,ValueError)) else None
            message=exc.detail if isinstance(exc,HTTPException) else (str(exc) if isinstance(exc,ValueError) else 'خطای غیرمنتظره در بررسی این ردیف')
            report.append({'row':i+1,'valid':False,'duplicate':'تکراری' in str(message),'error':str(message)[:300],'text':str((row.get('text') or row.get('question') or '') if isinstance(row,dict) else '')[:80]})
    batch=QBImportBatch(user_id=user.id,format=fmt,status='preview' if len(valid)==len(rows) else 'invalid',rows=valid);db.add(batch);db.commit()
    return {'batch_id':batch.id,'valid_count':len(valid),'error_count':len(rows)-len(valid),'rows':report,'can_commit':len(valid)==len(rows)}

@router.post('/imports/{batch_id}/commit')
def import_commit(batch_id:int,user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_cap(db,user,'create_question');batch=db.get(QBImportBatch,batch_id)
    if not batch or batch.user_id!=user.id or batch.status!='preview':raise HTTPException(404,'پیش‌نمایش واردسازی یافت نشد')
    if not batch.rows:raise HTTPException(422,'ردیف معتبری برای ثبت وجود ندارد')
    # all-or-nothing: revalidate every row before writing any records
    seen_fingerprints=set()
    for row in batch.rows:
        qtype,txt,opts=validate_question(row);subject_allowed(db,user,int(row['subject_id']),int(row['category_id']) if row.get('category_id') else None)
        if row.get('difficulty_id') and not db.scalar(select(QBDifficulty.id).where(QBDifficulty.id==int(row['difficulty_id']),QBDifficulty.is_active==True)):raise HTTPException(422,'سطح دشواری نامعتبر است')
        fp=fingerprint(txt,qtype)
        if fp in seen_fingerprints or db.scalar(select(QBQuestion.id).where(QBQuestion.fingerprint==fp,QBQuestion.is_deleted==False)):
            raise HTTPException(409,'پس از پیش‌نمایش، سؤال تکراری ایجاد شده؛ واردسازی لغو شد')
        seen_fingerprints.add(fp)
    created=[]
    for row in batch.rows:
        qtype,txt,opts=validate_question(row);approved=user.role==OWNER or 'review_question' in capabilities(db,user)
        q=QBQuestion(subject_id=int(row['subject_id']),category_id=int(row['category_id']) if row.get('category_id') else None,difficulty_id=row.get('difficulty_id'),question_type=qtype,text=txt,explanation=str(row.get('explanation',''))[:20000],source=str(row.get('source',''))[:500],answer_key=row.get('answer_key') or {},status='approved' if approved else 'pending',created_by=user.id,approved_by=user.id if approved else None,approved_at=utcnow() if approved else None,fingerprint=fingerprint(txt,qtype));db.add(q);db.flush();created.append(q.id)
        for i,o in enumerate(opts):db.add(QBQuestionOption(question_id=q.id,body=str(o.get('body',''))[:5000],image_id='',sort_order=i))
    batch.status='committed';log(db,user,'import.commit','import',batch.id,{'count':len(created)});db.commit();return {'ok':True,'created':len(created),'question_ids':created}

@router.get('/reviews/submissions')
def revision_submissions(user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_cap(db,user,'review_question')
    rows=db.scalars(select(QBQuestionSubmission).where(QBQuestionSubmission.status=='pending').order_by(QBQuestionSubmission.created_at)).all()
    return [{'id':r.id,'question_id':r.question_id,'payload':r.payload,'submitted_by':r.submitted_by} for r in rows if (db.get(QBQuestion,r.question_id) and can_scope(db,user,db.get(QBQuestion,r.question_id).subject_id,db.get(QBQuestion,r.question_id).category_id))]

@router.post('/reviews/submissions/{sid}/{action}')
def review_submission(sid:int,action:str,body:dict,user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_cap(db,user,'review_question')
    if action not in {'approve','reject','revision'}:raise HTTPException(404,'عملیات نامعتبر')
    sub=db.get(QBQuestionSubmission,sid)
    if not sub or sub.status!='pending':raise HTTPException(404,'درخواست یافت نشد')
    q=db.get(QBQuestion,sub.question_id)
    if not q or not can_scope(db,user,q.subject_id,q.category_id):raise HTTPException(404,'سؤال اصلی یافت نشد')
    if action=='approve':
        p=sub.payload;qtype,txt,opts=validate_question(p)
        new_fp=fingerprint(txt,qtype)
        if db.scalar(select(QBQuestion.id).where(QBQuestion.fingerprint==new_fp,QBQuestion.id!=q.id,QBQuestion.is_deleted==False)):raise HTTPException(409,'سؤال مشابه دیگری با همین متن وجود دارد')
        media_ids=[str(p.get('image_id',''))]+[str(o.get('image_id','')) for o in opts]
        for mid in filter(None,media_ids):
            media=db.get(QBQuestionMedia,int(mid)) if mid.isdigit() else None
            if not media or media.question_id!=q.id:raise HTTPException(422,'تصویر باید متعلق به همین سؤال باشد')
        sid=int(p.get('subject_id',q.subject_id));cid=p.get('category_id',q.category_id);_subject(db,sid)
        if cid:_category(db,int(cid),sid)
        subject_allowed(db,user,sid,int(cid) if cid else None)
        if p.get('difficulty_id') and not db.scalar(select(QBDifficulty.id).where(QBDifficulty.id==int(p['difficulty_id']),QBDifficulty.is_active==True)):raise HTTPException(422,'سطح دشواری نامعتبر است')
        q.subject_id=sid;q.category_id=int(cid) if cid else None;q.difficulty_id=p.get('difficulty_id',q.difficulty_id)
        q.question_type=qtype;q.text=txt;q.image_id=str(p.get('image_id',q.image_id))[:120];q.explanation=str(p.get('explanation',''))[:20000];q.source=str(p.get('source',''))[:500];q.answer_key=p.get('answer_key') or {};q.fingerprint=new_fp
        db.query(QBQuestionOption).filter_by(question_id=q.id).delete()
        for i,o in enumerate(opts):db.add(QBQuestionOption(question_id=q.id,body=str(o.get('body',''))[:5000],image_id=str(o.get('image_id',''))[:120],sort_order=i))
        q.approved_by=user.id;q.approved_at=utcnow();sub.status='approved'
    else:sub.status='rejected' if action=='reject' else 'revision'
    db.add(QBReviewEvent(question_id=q.id,actor_id=user.id,action='revision_'+action,note=str(body.get('note',''))[:2000]));db.commit();return {'ok':True,'status':sub.status}

@router.get('/results/all')
def all_results(user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_cap(db,user,'view_all_results')
    if user.role!=OWNER:raise HTTPException(403,'مشاهده همه نتایج فقط در اختیار مدیر کل است')
    rows=db.scalars(select(QBAttempt).order_by(QBAttempt.started_at.desc()).limit(1000)).all()
    return [{'id':a.id,'exam_id':a.exam_id,'user_id':a.user_id,'status':a.status,'score':a.score,'max_score':a.max_score,'started_at':a.started_at.isoformat()} for a in rows]

@router.get('/admin/health')
def question_bank_health(user:User=Depends(require_owner),db:Session=Depends(get_db)):
    checks={
        'subjects':db.scalar(select(func.count(QBSubject.id))) or 0,
        'categories':db.scalar(select(func.count(QBCategory.id))) or 0,
        'questions':db.scalar(select(func.count(QBQuestion.id)).where(QBQuestion.is_deleted==False)) or 0,
        'pending_reviews':db.scalar(select(func.count(QBQuestion.id)).where(QBQuestion.status=='pending',QBQuestion.is_deleted==False)) or 0,
        'exams':db.scalar(select(func.count(QBExam.id))) or 0,
        'attempts':db.scalar(select(func.count(QBAttempt.id))) or 0,
        'imports_pending':db.scalar(select(func.count(QBImportBatch.id)).where(QBImportBatch.status=='preview')) or 0,
    }
    recent=db.scalars(select(QBActivityLog).order_by(QBActivityLog.created_at.desc()).limit(10)).all()
    return {'status':'ok','database':db.get_bind().dialect.name,'counts':checks,'recent_activity':[{'action':x.action,'actor_id':x.actor_id,'target_type':x.target_type,'target_id':x.target_id,'created_at':x.created_at.isoformat()} for x in recent]}

@router.post('/admin/demo/create')
def create_demo(user:User=Depends(require_owner),db:Session=Depends(get_db)):
    batch=QBDemoBatch(label='نمونه آزمایشی بانک سؤال',created_by=user.id);db.add(batch);db.flush()
    subject=QBSubject(title='درس نمونه (آزمایشی)',description='داده نمایشی؛ برای آموزش و بررسی رابط کاربری',created_by=user.id,demo_batch_id=batch.id);db.add(subject);db.flush()
    category=QBCategory(subject_id=subject.id,title='مبحث نمونه',description='دسته‌بندی نمایشی',demo_batch_id=batch.id);db.add(category);db.flush()
    examples=[('single_choice','کدام گزینه یک نمونه داده نمایشی است؟',[{'body':'گزینه الف'},{'body':'گزینه ب'}],{'correct':[0]}),('true_false','این سؤال صرفاً برای نمایش محیط آزمون ساخته شده است.',[],{'value':True})]
    qs=[]
    for typ,txt,opts,key in examples:
        q=QBQuestion(subject_id=subject.id,category_id=category.id,question_type=typ,text=txt,explanation='این توضیح نیز بخشی از داده آزمایشی است.',answer_key=key,status='approved',created_by=user.id,approved_by=user.id,approved_at=utcnow(),fingerprint=fingerprint(txt,typ),demo_batch_id=batch.id);db.add(q);db.flush();qs.append(q)
        for i,o in enumerate(opts):db.add(QBQuestionOption(question_id=q.id,body=o['body'],sort_order=i))
    exam=QBExam(title='آزمون نمونه (آزمایشی)',description='این آزمون فقط برای نمایش روند ساخت و شرکت در آزمون است.',owner_id=user.id,visibility='private',status='draft',demo_batch_id=batch.id);db.add(exam);db.flush()
    ver=QBExamVersion(exam_id=exam.id,version=1,config={'duration_seconds':300,'negative_marking':0});db.add(ver);db.flush()
    for i,q in enumerate(qs):
        opts=[{'body':o.body,'image_id':o.image_id} for o in db.scalars(select(QBQuestionOption).where(QBQuestionOption.question_id==q.id).order_by(QBQuestionOption.sort_order)).all()]
        db.add(QBExamVersionQuestion(version_id=ver.id,question_id=q.id,position=i,snapshot={'question_type':q.question_type,'text':q.text,'options':opts,'explanation':q.explanation,'source':'','subject_id':subject.id,'category_id':category.id},answer_key=q.answer_key,points=1))
    db.add(QBActivityLog(actor_id=user.id,action='demo.create',target_type='demo_batch',target_id=batch.id,details={}))
    db.commit();return {'batch_id':batch.id,'subject_id':subject.id,'question_count':len(qs),'exam_id':exam.id}

@router.get('/admin/demo')
def list_demos(user:User=Depends(require_owner),db:Session=Depends(get_db)):
    rows=db.scalars(select(QBDemoBatch).order_by(QBDemoBatch.created_at.desc())).all()
    return [{'id':b.id,'label':b.label,'created_at':b.created_at.isoformat()} for b in rows]

@router.delete('/admin/demo/{batch_id}')
def cleanup_demo(batch_id:int,user:User=Depends(require_owner),db:Session=Depends(get_db)):
    batch=db.get(QBDemoBatch,batch_id)
    if not batch:raise HTTPException(404,'بسته آزمایشی یافت نشد')
    subjects=db.scalars(select(QBSubject).where(QBSubject.demo_batch_id==batch_id)).all();sids=[x.id for x in subjects]
    categories=db.scalars(select(QBCategory).where(QBCategory.demo_batch_id==batch_id)).all();cids=[x.id for x in categories]
    questions=db.scalars(select(QBQuestion).where(QBQuestion.demo_batch_id==batch_id)).all();qids=[x.id for x in questions]
    exams=db.scalars(select(QBExam).where(QBExam.demo_batch_id==batch_id)).all();eids=[x.id for x in exams]
    if sids and db.scalar(select(QBCategory.id).where(QBCategory.subject_id.in_(sids),or_(QBCategory.demo_batch_id.is_(None),QBCategory.demo_batch_id!=batch_id)).limit(1)):
        raise HTTPException(409,'داده واقعی به یکی از درس‌های نمونه متصل شده؛ پاکسازی متوقف شد')
    if sids and db.scalar(select(QBQuestion.id).where(QBQuestion.subject_id.in_(sids),or_(QBQuestion.demo_batch_id.is_(None),QBQuestion.demo_batch_id!=batch_id)).limit(1)):
        raise HTTPException(409,'سؤال واقعی به یکی از درس‌های نمونه متصل شده؛ پاکسازی متوقف شد')
    if cids and db.scalar(select(QBQuestion.id).where(QBQuestion.category_id.in_(cids),or_(QBQuestion.demo_batch_id.is_(None),QBQuestion.demo_batch_id!=batch_id)).limit(1)):
        raise HTTPException(409,'سؤال واقعی به دسته‌بندی نمونه متصل شده؛ پاکسازی متوقف شد')
    if qids and db.scalar(select(QBExamVersionQuestion.id).join(QBExamVersion,QBExamVersion.id==QBExamVersionQuestion.version_id).join(QBExam,QBExam.id==QBExamVersion.exam_id).where(QBExamVersionQuestion.question_id.in_(qids),or_(QBExam.demo_batch_id.is_(None),QBExam.demo_batch_id!=batch_id)).limit(1)):
        raise HTTPException(409,'آزمون واقعی از سؤال نمونه استفاده می‌کند؛ پاکسازی متوقف شد')
    if qids and db.scalar(select(QBQuestion.id).where(QBQuestion.id.in_(qids),or_(QBQuestion.subject_id.not_in(sids) if sids else True,QBQuestion.category_id.not_in(cids) if cids else QBQuestion.category_id.is_not(None))).limit(1)):
        raise HTTPException(409,'سؤال نمونه به ساختار واقعی منتقل شده؛ پاکسازی متوقف شد')
    if eids and db.scalar(select(QBExamVersionQuestion.id).join(QBExamVersion,QBExamVersion.id==QBExamVersionQuestion.version_id).where(QBExamVersion.exam_id.in_(eids),QBExamVersionQuestion.question_id.is_not(None),QBExamVersionQuestion.question_id.not_in(qids) if qids else True).limit(1)):
        raise HTTPException(409,'آزمون نمونه شامل سؤال واقعی است؛ پاکسازی متوقف شد')
    if eids and db.scalar(select(QBAttempt.id).where(QBAttempt.exam_id.in_(eids)).limit(1)):
        raise HTTPException(409,'برای آزمون نمونه تلاش ثبت شده؛ ابتدا نتایج را بررسی کنید')
    media_keys=[]
    if qids:
        media_keys=[m.storage_key for m in db.scalars(select(QBQuestionMedia).where(QBQuestionMedia.question_id.in_(qids))).all()]
        db.query(QBQuestionMedia).filter(QBQuestionMedia.question_id.in_(qids)).delete(synchronize_session=False)
        db.query(QBQuestionOption).filter(QBQuestionOption.question_id.in_(qids)).delete(synchronize_session=False)
        db.query(QBQuestionSubmission).filter(QBQuestionSubmission.question_id.in_(qids)).delete(synchronize_session=False)
        db.query(QBReviewEvent).filter(QBReviewEvent.question_id.in_(qids)).delete(synchronize_session=False)
    if eids:
        vids=[v.id for v in db.scalars(select(QBExamVersion).where(QBExamVersion.exam_id.in_(eids))).all()]
        if vids:db.query(QBExamVersionQuestion).filter(QBExamVersionQuestion.version_id.in_(vids)).delete(synchronize_session=False)
        db.query(QBExamVersion).filter(QBExamVersion.exam_id.in_(eids)).delete(synchronize_session=False)
        db.query(QBExamAccess).filter(QBExamAccess.exam_id.in_(eids)).delete(synchronize_session=False)
        db.query(QBExam).filter(QBExam.id.in_(eids)).delete(synchronize_session=False)
    if qids:db.query(QBQuestion).filter(QBQuestion.id.in_(qids)).delete(synchronize_session=False)
    # دسته‌های عمیق‌تر ابتدا حذف می‌شوند
    def depth(c):
        n=0;p=db.get(QBCategory,c.parent_id) if c.parent_id else None
        while p:n+=1;p=db.get(QBCategory,p.parent_id) if p.parent_id else None
        return n
    for c in sorted(categories,key=depth,reverse=True):db.delete(c)
    if sids or cids:db.query(QBUserScope).filter((QBUserScope.subject_id.in_(sids) if sids else False) | (QBUserScope.category_id.in_(cids) if cids else False)).delete(synchronize_session=False)
    for sub in subjects:db.delete(sub)
    db.delete(batch);db.add(QBActivityLog(actor_id=user.id,action='demo.cleanup',target_type='demo_batch',target_id=batch_id,details={'questions':len(qids),'exams':len(eids)}));db.commit()
    for key in media_keys:
        try:get_storage().delete(key)
        except Exception:pass
    return {'ok':True,'deleted_questions':len(qids),'deleted_exams':len(eids)}

@router.get('/analytics/subjects')
def analytics_subjects(user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_cap(db,user,'view_analytics')
    if user.role!=OWNER:raise HTTPException(403,'گزارش جامع فقط در اختیار مدیر کل است')
    rows=db.execute(select(QBSubject.id,QBSubject.title,func.count(QBQuestion.id)).outerjoin(QBQuestion,QBQuestion.subject_id==QBSubject.id).where(QBSubject.is_active==True).group_by(QBSubject.id,QBSubject.title)).all()
    return [{'id':r[0],'title':r[1],'questions':r[2]} for r in rows]

@router.get('/analytics/categories')
def analytics_categories(user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_cap(db,user,'view_analytics')
    if user.role!=OWNER:raise HTTPException(403,'گزارش جامع فقط در اختیار مدیر کل است')
    rows=db.execute(select(QBCategory.id,QBCategory.title,QBCategory.subject_id,func.count(QBQuestion.id)).outerjoin(QBQuestion,QBQuestion.category_id==QBCategory.id).group_by(QBCategory.id,QBCategory.title,QBCategory.subject_id)).all()
    return [{'id':r[0],'title':r[1],'subject_id':r[2],'questions':r[3]} for r in rows]

@router.get('/analytics/difficulties')
def analytics_difficulties(user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_cap(db,user,'view_analytics')
    if user.role!=OWNER:raise HTTPException(403,'گزارش جامع فقط در اختیار مدیر کل است')
    rows=db.execute(select(QBDifficulty.id,QBDifficulty.title,func.count(QBQuestion.id)).outerjoin(QBQuestion,QBQuestion.difficulty_id==QBDifficulty.id).group_by(QBDifficulty.id,QBDifficulty.title)).all()
    return [{'id':r[0],'title':r[1],'questions':r[2]} for r in rows]

@router.get('/analytics/question-types')
def analytics_question_types(user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_cap(db,user,'view_analytics')
    if user.role!=OWNER:raise HTTPException(403,'گزارش جامع فقط در اختیار مدیر کل است')
    rows=db.execute(select(QBQuestion.question_type,func.count(QBQuestion.id)).where(QBQuestion.is_deleted==False).group_by(QBQuestion.question_type)).all()
    return [{'type':r[0],'questions':r[1]} for r in rows]

@router.get('/analytics/history')
def analytics_history(user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_cap(db,user,'view_analytics')
    if user.role!=OWNER:raise HTTPException(403,'گزارش جامع فقط در اختیار مدیر کل است')
    rows=db.scalars(select(QBAttempt).order_by(QBAttempt.started_at.desc()).limit(100)).all()
    return [{'id':x.id,'exam_id':x.exam_id,'user_id':x.user_id,'status':x.status,'score':x.score,'max_score':x.max_score,'started_at':x.started_at.isoformat()} for x in rows]

@router.get('/analytics/overview')
def analytics(user:User=Depends(current_user),db:Session=Depends(get_db)):
    require_cap(db,user,'view_analytics')
    if user.role!=OWNER:raise HTTPException(403,'گزارش جامع فقط در اختیار مدیر کل است')
    return {'attempts':db.scalar(select(func.count(QBAttempt.id)).where(QBAttempt.status=='graded')) or 0,'average_score':db.scalar(select(func.avg(QBAttempt.score))) or 0,'questions':db.scalar(select(func.count(QBQuestion.id)).where(QBQuestion.status=='approved',QBQuestion.is_deleted==False)) or 0}
