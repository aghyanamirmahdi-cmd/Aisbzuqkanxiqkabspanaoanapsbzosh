"""StudySpace S5: سلامت سامانه (بند ۱۷). چک‌ها خودِ تابع‌های endpoint را مستقیم و با کاربران ساختگی صدا می‌زنند
(همان مسیر کد واقعی، نه شبیه‌سازی). داده‌ی آزمایشی با is_test=True یا ایمیل `@health.studyspace.invalid` از داده‌ی واقعی
جداست؛ پاک‌سازی فقط همین ردیف‌ها (و بلاب‌های ذخیره‌سازی‌شان) را حذف می‌کند و هرگز داده‌ی واقعی را لمس نمی‌کند."""
import asyncio
import io
import secrets
import time
from datetime import timedelta
from types import SimpleNamespace as N

from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile
from pydantic import BaseModel
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.core.audit import audit
from app.core.db import get_db, utcnow
from app.core.deps import require_staff
from app.core.models import AuditLog
from app.files.storage import get_storage
from app.modules.models import Module
from app.users.models import User

from . import perms as P
from . import timer as TM
from .models import (M_ACTIVE, SSFile, SSInvite, SSMember, SSMessage, SSPersonalTimer, SSReport,
                     SSRoom, SSRoomFile, SSSavedRoom, SSStudyLog, SSTimer, SSTestResult, SSUserLimit)

router = APIRouter(prefix="/admin/health", tags=["study_space"])
EMAIL_DOMAIN = "health.studyspace.invalid"
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


def _health_users():
    return select(User.id).where(User.email.endswith("@" + EMAIL_DOMAIN))


def test_counts(db: Session) -> dict:
    c = lambda m, *w: int(db.scalar(select(func.count()).select_from(m).where(*w)) or 0)
    return {"rooms": c(SSRoom, SSRoom.is_test.is_(True)), "files": c(SSFile, SSFile.is_test.is_(True)),
            "users": c(User, User.email.endswith("@" + EMAIL_DOMAIN)),
            "logs": c(SSStudyLog, SSStudyLog.is_test.is_(True)), "results": c(SSTestResult, SSTestResult.is_test.is_(True))}


test_counts.__test__ = False       # نام test_* نباید توسط pytest به‌عنوان تست جمع شود


# ---------- پاک‌سازی (فقط داده‌ی آزمایشی) ----------
def purge(db: Session, uids: list[int] | None = None) -> dict:
    """uids=None: همه‌ی داده‌ی آزمایشی؛ در غیر این صورت فقط داده‌ی همین اجرا. قبل از commit دسته‌ای نیست."""
    from .rooms import purge_room
    allowed = set(db.scalars(_health_users()))
    hu = [u for u in (allowed if uids is None else uids) if u in allowed]      # هرگز غیر از کاربران سلامت
    out = {"rooms": 0, "files": 0, "users": 0, "logs": 0, "results": 0}
    room_q = select(SSRoom).where(SSRoom.is_test.is_(True))
    if uids is not None:
        room_q = room_q.where(SSRoom.owner_id.in_(hu or [0]))
    for room in db.scalars(room_q).all():
        purge_room(db, room); out["rooms"] += 1
    db.flush()
    file_q = select(SSFile).where((SSFile.is_test.is_(True)) | SSFile.owner_id.in_(hu or [0]))
    if uids is not None:
        file_q = select(SSFile).where(SSFile.owner_id.in_(hu or [0]))
    for f in db.scalars(file_q).all():
        try:
            get_storage().delete(f.storage_key)
        except Exception:
            pass
        db.execute(delete(SSRoomFile).where(SSRoomFile.file_id == f.id))
        db.delete(f); out["files"] += 1
    db.flush()
    ulog = SSStudyLog.user_id.in_(hu or [0])
    out["logs"] = db.execute(delete(SSStudyLog).where(ulog if uids is not None else (SSStudyLog.is_test.is_(True) | ulog))).rowcount or 0
    ures = SSTestResult.user_id.in_(hu or [0])
    out["results"] = db.execute(delete(SSTestResult).where(ures if uids is not None else (SSTestResult.is_test.is_(True) | ures))).rowcount or 0
    pt = SSPersonalTimer.user_id.in_(hu or [0])
    db.execute(delete(SSPersonalTimer).where(pt | SSPersonalTimer.is_test.is_(True) if uids is None else pt))
    if hu:
        for M, col in ((SSMember, SSMember.user_id), (SSSavedRoom, SSSavedRoom.user_id), (SSUserLimit, SSUserLimit.user_id),
                       (SSMessage, SSMessage.user_id), (SSReport, SSReport.reporter_id)):
            db.execute(delete(M).where(col.in_(hu)))
        db.execute(update(SSInvite).where(SSInvite.created_by.in_(hu)).values(created_by=None))
        db.execute(delete(AuditLog).where(AuditLog.actor_id.in_(hu)))      # ردپای ساختگی چک‌ها در گزارش فعالیت نماند
        out["users"] = db.execute(delete(User).where(User.id.in_(hu))).rowcount or 0
    db.commit()
    return out


# ---------- ابزار چک‌ها ----------
def expect(code: int, fn, *a, **k):
    try:
        fn(*a, **k)
    except HTTPException as e:
        if e.status_code != code:
            raise AssertionError(f"انتظار {code} ولی {e.status_code} ({e.detail})")
        return
    raise AssertionError(f"انتظار خطای {code} بود ولی عملیات موفق شد")


def ok(cond, msg: str):
    if not cond:
        raise AssertionError(msg)


def run_async(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


class Ctx:
    def __init__(self, db: Session):
        self.db, self.uids = db, []
        # IP یکتا برای هر اجرا: محدودساز IP دعوت‌ها با کاربران واقعی/اجراهای دیگر مشترک نشود
        self.req = N(headers={"x-forwarded-for": "hc-" + secrets.token_hex(6)}, client=None)

    def user(self, tag="u") -> User:
        u = User(email=f"hc-{secrets.token_hex(6)}@{EMAIL_DOMAIN}", name=f"تست سلامت {tag}",
                 password_hash="!" + secrets.token_hex(24), role="user")
        self.db.add(u); self.db.commit()
        self.uids.append(u.id)
        return u

    def room(self, host: User, **kw) -> SSRoom:
        from .rooms import RoomIn, create_room
        r = create_room(RoomIn(title=f"hc-{secrets.token_hex(3)}", **kw), self.req, host, self.db)
        room = self.db.get(SSRoom, r["id"])
        room.is_test = True
        self.db.commit()
        return room

    def invite(self, room, host, **kw) -> dict:
        from .rooms import InviteIn, create_invite
        return create_invite(room.id, InviteIn(**kw), self.req, host, self.db)

    def invite_join(self, token, user, password=None):
        from .rooms import TokenIn, invite_join
        return invite_join(TokenIn(token=token, password=password), self.req, user, self.db)

    def member(self, room, host, tag="m") -> User:
        """کاربر تازه که با دعوت عضو اتاق می‌شود."""
        u = self.user(tag)
        self.invite_join(self.invite(room, host)["token"], u)
        return u

    def public_ok(self) -> bool:
        from .common import cfg
        return bool(cfg(self.db)["public_rooms_enabled"])


# ---------- چک‌ها ----------
def c_create_room(c: Ctx):
    from .rooms import list_rooms, room_detail
    host = c.user("host"); room = c.room(host, visibility="private")
    ok(room.status == "active" and room.visibility == "private", "اتاق فعال/خصوصی ساخته نشد")
    m = c.db.scalar(select(SSMember).where(SSMember.room_id == room.id, SSMember.user_id == host.id))
    ok(m and m.role == "owner" and m.status == M_ACTIVE, "میزبان به‌عنوان مالک ثبت نشد")
    ok(c.db.get(SSTimer, room.id) is not None, "تایمر اتاق ساخته نشد")
    d = room_detail(room.id, host, c.db)
    ok(d["member"] and d["room"]["can"]["room.edit"], "جزئیات اتاق برای مالک ناقص است")
    mine = list_rooms(q=room.title, mine=True, user=host, db=c.db)["rooms"]
    ok(any(r["id"] == room.id for r in mine), "اتاق در فهرست من نیست")
    return "اتاق ساخته شد، مالک و تایمر ثبت شدند"


def c_join_public(c: Ctx):
    from .rooms import JoinIn, approve, join_public
    if not c.public_ok():
        return "رد شد: اتاق عمومی در تنظیمات غیرفعال است"
    host = c.user("host"); u1, u2, u3 = c.user("1"), c.user("2"), c.user("3")
    room = c.room(host, visibility="public", join_policy="open", max_members=2)
    ok(join_public(room.id, JoinIn(), u1, c.db)["status"] == "active", "ورود مستقیم به اتاق عمومی ناموفق")
    ok(join_public(room.id, JoinIn(), u1, c.db)["status"] == "active", "ورود تکراری باید idempotent باشد")
    expect(409, join_public, room.id, JoinIn(), u2, c.db)       # ظرفیت ۲ تکمیل است
    r2 = c.room(c.user("host2"), visibility="public", join_policy="request")
    ok(join_public(r2.id, JoinIn(), u3, c.db)["status"] == "pending", "اتاق درخواستی باید pending بدهد")
    owner = c.db.get(User, r2.owner_id)
    approve(r2.id, u3.id, c.req, owner, c.db)
    mm = c.db.scalar(select(SSMember).where(SSMember.room_id == r2.id, SSMember.user_id == u3.id))
    ok(mm.status == M_ACTIVE, "تأیید درخواست عضویت اثر نکرد")
    return "ورود مستقیم، ظرفیت و درخواست عضویت درست است"


def c_join_private(c: Ctx):
    from .rooms import JoinIn, join_public
    host, out, pw = c.user("host"), c.user("out"), "hc-pass-1234"
    room = c.room(host, visibility="private", password=pw)
    expect(404, join_public, room.id, JoinIn(password=pw), out, c.db)         # خصوصی: فقط با دعوت
    tok = c.invite(room, host)["token"]
    expect(403, c.invite_join, tok, out, "wrong-pass")
    ok(c.invite_join(tok, out, pw)["status"] == "active", "ورود با دعوت و رمز درست ناموفق")
    ok(c.db.scalar(select(SSMember.role).where(SSMember.room_id == room.id, SSMember.user_id == out.id)) == "member", "نقش دعوت باید عضو باشد")
    return "اتاق خصوصی فقط با دعوت و رمز درست باز می‌شود"


def c_invite_valid(c: Ctx):
    from .rooms import TokenIn, invite_peek
    host = c.user("host"); room = c.room(host, visibility="unlisted")
    inv = c.invite(room, host, max_uses=1)
    ok(invite_peek(TokenIn(token=inv["token"]), c.req, host, c.db)["room_id"] == room.id, "پیش‌نمایش دعوت نادرست")
    row = c.db.scalar(select(SSInvite).where(SSInvite.id == inv["id"]))
    ok(row.token_hash != inv["token"] and len(row.token_hash) == 64, "توکن خام نباید ذخیره شود")
    expect(404, invite_peek, TokenIn(token="x" * 32), c.req, host, c.db)
    c.invite_join(inv["token"], c.user("a"))
    expect(404, c.invite_join, inv["token"], c.user("b"))                 # سقف استفاده
    old = c.invite(room, host)
    c.db.get(SSInvite, old["id"]).expires_at = utcnow() - timedelta(minutes=1); c.db.commit()
    expect(404, c.invite_join, old["token"], c.user("c"))                 # منقضی
    return "توکن هش‌شده، سقف استفاده و انقضا درست کار می‌کند"


def c_invite_revoke(c: Ctx):
    from .rooms import InviteIn, create_invite, regenerate_invites, revoke_invite
    host = c.user("host"); room = c.room(host)
    inv = c.invite(room, host)
    revoke_invite(room.id, inv["id"], c.req, host, c.db)
    expect(404, c.invite_join, inv["token"], c.user("a"))
    i2, i3 = c.invite(room, host), None
    i3 = regenerate_invites(room.id, InviteIn(), c.req, host, c.db)
    expect(404, c.invite_join, i2["token"], c.user("b"))
    ok(c.invite_join(i3["token"], c.user("c"))["status"] == "active", "لینک جدید باید کار کند")
    m = c.member(room, host)
    expect(403, create_invite, room.id, InviteIn(), c.req, m, c.db)       # allow_invite خاموش است
    return "لغو و صدور مجدد لینک اعمال می‌شود"


def c_member_access(c: Ctx):
    from .chat import get_messages
    from .library import room_files
    from .live import poll
    from .rooms import list_rooms, members, room_detail
    from .timer_api import group_timer
    host, out = c.user("host"), c.user("out")
    for vis in ("private", "unlisted"):
        room = c.room(host, visibility=vis)
        expect(404, room_detail, room.id, out, c.db)
        for fn in (members, room_files, group_timer):
            expect(404, fn, room.id, out, c.db)
        expect(404, get_messages, room.id, 0, 50, out, c.db)
        expect(404, poll, room.id, None, 0, out, c.db)
        ok(not any(r["id"] == room.id for r in list_rooms(q=room.title, user=out, db=c.db)["rooms"]), f"اتاق {vis} در جست‌وجوی غریبه فاش شد")
    return "غیرعضو برای اتاق خصوصی/فهرست‌نشده همیشه ۴۰۴ می‌گیرد"


def c_send_message(c: Ctx):
    from .chat import MsgIn, ReportIn, delete_message, get_messages, report_message, send_message
    host = c.user("host"); room = c.room(host); m1, m2 = c.member(room, host, "1"), c.member(room, host, "2")
    msg = send_message(room.id, MsgIn(body="سلام ‮ سلامت"), m1, c.db)
    ok("‮" not in msg["body"], "کاراکتر کنترل جهت باید پاک شود")
    ok(any(x["id"] == msg["id"] for x in get_messages(room.id, 0, 50, m2, c.db)["messages"]), "پیام در دسترس اعضا نیست")
    reply = send_message(room.id, MsgIn(body="پاسخ", reply_to=msg["id"]), m2, c.db)
    expect(403, delete_message, room.id, msg["id"], c.req, m2, c.db)
    report_message(room.id, msg["id"], ReportIn(reason="health"), c.req, m2, c.db)
    delete_message(room.id, msg["id"], c.req, host, c.db)                 # میزبان مدیریت می‌کند
    delete_message(room.id, reply["id"], c.req, m2, c.db)                 # فرستنده حذف می‌کند
    other = c.room(c.user("host2")); om = send_message(other.id, MsgIn(body="دیگری"), c.db.get(User, other.owner_id), c.db)
    expect(422, send_message, room.id, MsgIn(body="x", reply_to=om["id"]), m1, c.db)    # IDOR پاسخ به پیام اتاق دیگر
    room.allow_chat = False; c.db.commit()
    expect(403, send_message, room.id, MsgIn(body="بسته"), m1, c.db)
    return "ارسال، پاسخ، حذف، گزارش و غیرفعال‌سازی چت درست است"


def c_study_state(c: Ctx):
    from .live import PresenceIn, PrefsIn, presence, set_prefs
    from .rooms import members
    host = c.user("host"); room = c.room(host); u = c.member(room, host, "1")
    presence(room.id, PresenceIn(state="reading", page=3), u, c.db)
    mem = c.db.scalar(select(SSMember).where(SSMember.room_id == room.id, SSMember.user_id == u.id))
    ok(mem.session_started_at is not None, "جلسه‌ی مطالعه باز نشد")
    mem.session_started_at = utcnow() - timedelta(minutes=3); mem.last_seen = utcnow(); c.db.commit()
    presence(room.id, PresenceIn(state="break"), u, c.db)
    log = c.db.scalar(select(SSStudyLog).where(SSStudyLog.user_id == u.id, SSStudyLog.room_id == room.id))
    ok(log is not None and 2 <= log.minutes <= 4 and log.is_test, "دقیقه‌ی مطالعه با ساعت سرور ثبت نشد")
    page_of = lambda viewer: next(x for x in members(room.id, viewer, c.db)["members"] if x["user_id"] == u.id)["page"]
    ok(page_of(host) is None, "صفحه‌ی عضو بدون رضایت نباید دیده شود")
    set_prefs(room.id, PrefsIn(share_page=True), u, c.db)
    ok(page_of(host) == 3, "پس از رضایت باید صفحه دیده شود")
    return "حضور، دقیقه‌ی سروری و رضایت اشتراک صفحه درست است"


def c_timer(c: Ctx):
    from .timer_api import TimerIn, group_timer_control, personal_control, personal_get
    # ماشین‌حالت خالص
    t = N(phase="idle", phase_started_at=None, phase_seconds=0, paused_left=None, focus_s=300, short_s=60, long_s=300, cycles=2, cycle_no=1)
    t0 = utcnow()
    TM.apply(t, "start", t0, {"focus_s": 300, "short_s": 60, "long_s": 300, "cycles": 2})
    ok(TM.view(t, t0)["phase"] == "focus", "شروع تایمر")
    ok(TM.view(t, t0 + timedelta(seconds=300))["phase"] == "short", "گذار به استراحت")
    ok(TM.view(t, t0 + timedelta(seconds=361))["phase"] == "focus", "گذار به دور دوم")
    ok(TM.view(t, t0 + timedelta(seconds=700))["phase"] == "done", "پایان بدون استراحت پس از دور آخر")
    # API گروهی
    host = c.user("host"); room = c.room(host); m = c.member(room, host)
    go = lambda a, u=host, **k: group_timer_control(room.id, TimerIn(action=a, **k), u, c.db)["timer"]
    ok(go("start", focus_s=300, short_s=60, long_s=300, cycles=2)["phase"] == "focus", "شروع تایمر گروهی")
    ok(go("pause")["paused"], "توقف")
    ok(not go("resume")["paused"], "ادامه")
    expect(403, go, "reset", m)
    ok(go("reset")["phase"] == "idle", "ریست")
    # شخصی
    p = personal_control(TimerIn(action="start", focus_s=300, short_s=60, long_s=300, cycles=1), m, c.db)["timer"]
    ok(p["phase"] == "focus", "تایمر شخصی")
    row = c.db.get(SSPersonalTimer, m.id); row.is_test = True; c.db.commit()
    ok(personal_get(m, c.db)["timer"]["left"] > 0, "زمان باقی‌مانده از ساعت سرور")
    personal_control(TimerIn(action="reset"), m, c.db)
    return "ماشین‌حالت، تایمر گروهی (مجوز میزبان) و تایمر شخصی درست است"


def _upload(c: Ctx, user: User, name: str, data: bytes, access="private") -> dict:
    from .library import upload
    return run_async(upload(c.req, UploadFile(file=io.BytesIO(data), filename=name), "health", access, user, c.db))


def _mark_file(c: Ctx, fid: int):
    c.db.get(SSFile, fid).is_test = True; c.db.commit()


def c_upload_file(c: Ctx):
    u = c.user("up")
    f = _upload(c, u, "hc.pdf", PDF)
    _mark_file(c, f["id"])
    ok(f["kind"] == "pdf" and f["access"] == "private" and f["status"] == "active", "آپلود PDF")
    expect(415, _upload, c, u, "evil.pdf", b"MZ\x90\x00 not a pdf")      # فایل اجرایی با پسوند جعلی
    expect(415, _upload, c, u, "run.exe", PDF)
    expect(422, _upload, c, u, "empty.pdf", b"")
    c.db.add(SSUserLimit(user_id=u.id, can_create=True, can_upload=True, banned=False, upload_quota_mb=0, reason="health"))
    c.db.commit()
    expect(413, _upload, c, u, "q.pdf", PDF)                              # سهمیه
    return "اعتبارسنجی محتوا/پسوند و سهمیه درست است"


def c_library_acl(c: Ctx):
    from .library import FileRef, blob, delete_file, file_meta, share_to_room, signed_url, unshare
    owner, out = c.user("own"), c.user("out")
    room = c.room(owner, allow_upload=True); mem = c.member(room, owner)
    f = _upload(c, owner, "acl.pdf", PDF); _mark_file(c, f["id"]); fid = f["id"]
    expect(404, file_meta, fid, out, c.db); expect(404, signed_url, fid, out, c.db)
    tok = signed_url(fid, owner, c.db)["url"].rsplit("/", 1)[-1]
    r = blob(tok, False, False, owner, c.db)
    ok(r.status_code == 200 and r.media_type == "application/pdf", "سرو فایل برای مالک")
    expect(404, blob, tok, False, False, out, c.db)                      # لینک به کاربر گره خورده است
    expect(404, file_meta, fid, mem, c.db)                               # هنوز خصوصی
    share_to_room(room.id, FileRef(file_id=fid), c.req, owner, c.db)
    ok(file_meta(fid, mem, c.db)["id"] == fid, "پس از اشتراک عضو اتاق باید ببیند")
    expect(404, file_meta, fid, out, c.db)
    unshare(room.id, fid, owner, c.db)
    expect(404, file_meta, fid, mem, c.db)
    delete_file(fid, c.req, owner, c.db)
    expect(404, file_meta, fid, owner, c.db)
    return "فایل خصوصی، اشتراک با اتاق، لینک امضاشده و حذف درست است"


def c_admin_role(c: Ctx):
    from .rooms import RoleIn, RoomPatch, edit_room, kick, set_role
    host = c.user("host"); room = c.room(host); a = c.member(room, host, "adm")
    expect(422, set_role, room.id, a.id, RoleIn(role="admin", perms={"room.delete": True}), c.req, host, c.db)
    set_role(room.id, a.id, RoleIn(role="admin", perms={"chat.toggle": True}), c.req, host, c.db)
    am = c.db.scalar(select(SSMember).where(SSMember.room_id == room.id, SSMember.user_id == a.id))
    ok(P.can(action="chat.toggle", room=room, member=am) and not P.can(action="room.edit", room=room, member=am), "مجوز مدیر فقط آنچه مالک داده")
    expect(403, edit_room, room.id, RoomPatch(title="x"), c.req, a, c.db)
    expect(403, set_role, room.id, host.id, RoleIn(role="member"), c.req, a, c.db)
    set_role(room.id, a.id, RoleIn(role="admin", perms={"room.edit": True, "members.kick": True}), c.req, host, c.db)
    ok(edit_room(room.id, RoomPatch(title="hc-edited"), c.req, a, c.db)["title"] == "hc-edited", "ویرایش با مجوز")
    expect(403, kick, room.id, host.id, c.req, a, c.db)                  # مدیر مالک را اخراج نمی‌کند
    return "مجوزهای مدیر محدود به اعطای مالک است"


def c_kick_member(c: Ctx):
    from .chat import MsgIn, send_message
    from .live import PresenceIn, poll, presence
    from .rooms import kick
    host = c.user("host"); room = c.room(host); u = c.member(room, host)
    presence(room.id, PresenceIn(state="reading", page=1), u, c.db)
    kick(room.id, u.id, c.req, host, c.db)
    expect(404, poll, room.id, None, 0, u, c.db)
    expect(404, send_message, room.id, MsgIn(body="x"), u, c.db)
    expect(404, presence, room.id, PresenceIn(state="reading", page=1), u, c.db)
    expect(404, c.invite_join, c.invite(room, host)["token"], u)
    return "اخراج‌شده از API و دعوت دیگر وارد نمی‌شود"


def c_ban_member(c: Ctx):
    from .common import ss_user
    from .live import poll
    from .rooms import JoinIn, ban, join_public
    if c.public_ok():
        host = c.user("host"); room = c.room(host, visibility="public", join_policy="open")
        u = c.user("b"); join_public(room.id, JoinIn(), u, c.db)
        ban(room.id, u.id, c.req, host, c.db)
        expect(404, poll, room.id, None, 0, u, c.db)
        expect(403, join_public, room.id, JoinIn(), u, c.db)
        expect(404, c.invite_join, c.invite(room, host)["token"], u)
    z = c.user("z")
    c.db.add(SSUserLimit(user_id=z.id, can_create=True, can_upload=True, banned=True, reason="health")); c.db.commit()
    expect(403, ss_user, z, c.db)                                       # مسدود از ماژول
    return "مسدودی اتاق و مسدودی ماژول جلوی ورود مجدد را می‌گیرد"


def c_api(c: Ctx):
    """پوشش احراز هویت: هر route باید وابستگی ورود/ماژول/staff داشته باشد؛ و پاسخ‌های کلیدی شکل درست دارند."""
    from . import router as R
    from .router import me
    names = {"ss_user", "dep", "require_staff", "require_owner", "current_user"}

    def walk(dep):
        yield getattr(dep.call, "__name__", "")
        for d in dep.dependencies:
            yield from walk(d)
    bare = [r.path for r in R.router.routes if hasattr(r, "dependant") and not (set(walk(r.dependant)) & names)]
    ok(not bare, "مسیر بدون احراز هویت: " + "، ".join(bare[:5]))
    u = c.user("api")
    r = me(u, c.db)
    ok({"settings", "can_create", "can_upload", "banned"} <= set(r), "شکل پاسخ /me")
    return f"{len(R.router.routes)} مسیر، همه پشت احراز هویت؛ /me درست"


def c_live(c: Ctx):
    from .chat import MsgIn, send_message
    from .live import HostPageIn, poll, set_host_page
    host = c.user("host"); room = c.room(host, join_policy="request"); u = c.member(room, host)
    p0 = poll(room.id, None, 0, host, c.db)
    ok("state" in p0 and p0["events"] == [] and len(p0["presence"]) == 2, "poll اولیه")
    send_message(room.id, MsgIn(body="live"), u, c.db)
    p1 = poll(room.id, p0["cursor"], p0["state"]["v"], host, c.db)
    ok(any(e["kind"] == "chat" for e in p1["events"]) and not p1["resync"], "رویداد chat")
    ok(poll(room.id, p1["cursor"] + 999, 0, host, c.db)["resync"], "cursor نامعتبر باید resync بدهد")
    ok(all(set(e) == {"id", "kind", "payload", "at"} for e in p1["events"]), "ساختار رویداد")
    expect(409, set_host_page, room.id, HostPageIn(page=2), host, c.db)     # بدون کتاب
    return "poll با cursor/resync و رویدادها درست است"


CHECKS = [("create_room", "ساخت اتاق", c_create_room), ("join_public", "ورود به اتاق عمومی", c_join_public),
          ("join_private", "ورود به اتاق خصوصی", c_join_private), ("invite_valid", "اعتبار لینک دعوت", c_invite_valid),
          ("invite_revoke", "لغو لینک دعوت", c_invite_revoke), ("member_access", "دسترسی اعضا", c_member_access),
          ("send_message", "ارسال پیام", c_send_message), ("study_state", "ذخیره‌ی وضعیت مطالعه", c_study_state),
          ("timer", "تایمر", c_timer), ("upload_file", "آپلود فایل", c_upload_file),
          ("library_acl", "کنترل دسترسی کتابخانه", c_library_acl), ("admin_role", "نقش مدیر", c_admin_role),
          ("kick_member", "اخراج عضو", c_kick_member), ("ban_member", "مسدودسازی", c_ban_member),
          ("api", "API", c_api), ("live", "ارتباط زنده", c_live)]


def _module(db: Session) -> Module | None:
    return db.scalar(select(Module).where(Module.key == "study_space"))


@router.get("")
def status(user: User = Depends(require_staff), db: Session = Depends(get_db)):
    m = _module(db)
    return {"checks": [{"key": k, "title": t} for k, t, _ in CHECKS],
            "last": (m.settings or {}).get("health") if m else None, "test_data": test_counts(db)}


class RunIn(BaseModel):
    keep: bool = False


@router.post("/run")
def run(request: Request, body: RunIn | None = None, user: User = Depends(require_staff), db: Session = Depends(get_db)):
    keep = bool(body and body.keep)
    c = Ctx(db)
    results, t_all = [], time.monotonic()
    try:
        for key, title, fn in CHECKS:
            t = time.monotonic()
            try:
                detail, good = fn(c) or "", True
            except AssertionError as e:
                db.rollback(); detail, good = str(e) or "ناموفق", False
            except HTTPException as e:
                db.rollback(); detail, good = f"خطای غیرمنتظره {e.status_code}: {e.detail}", False
            except Exception as e:      # یک چک خراب نباید بقیه را متوقف کند
                db.rollback(); detail, good = f"{type(e).__name__}: {e}"[:300], False
            results.append({"key": key, "title": title, "ok": good, "detail": detail[:300],
                            "ms": int((time.monotonic() - t) * 1000)})
    finally:
        db.rollback()
        cleaned = {} if keep else purge(db, c.uids)
    dur = int((time.monotonic() - t_all) * 1000)
    allok = all(r["ok"] for r in results)
    m = _module(db)
    if m:
        s = dict(m.settings or {})
        s["health"] = {"ran_at": utcnow().isoformat() + "Z", "ok": allok, "results": results, "duration_ms": dur}
        m.settings = s
        flag_modified(m, "settings")
    audit(db, user, "study_space.health.run", "module:study_space", {"ok": allok, "keep": keep}, request)
    db.commit()
    return {"ok": allok, "results": results, "duration_ms": dur, "cleaned": cleaned}


@router.post("/cleanup")
def cleanup(request: Request, user: User = Depends(require_staff), db: Session = Depends(get_db)):
    out = purge(db, None)
    audit(db, user, "study_space.health.cleanup", "module:study_space", out, request)
    db.commit()
    return {"deleted": out}
