"""منطق مرکزی مجوزها. تنها نقطه‌ی تصمیم‌گیری؛ هر endpoint باید can() را صدا بزند (نه شرط پراکنده).
توابع خالص‌اند (بدون DB) تا کامل تست‌پذیر باشند."""
from .models import (M_ACTIVE, PRIVATE, PUBLIC, R_ADMIN, R_MEMBER, R_MOD, R_OWNER, UNLISTED)

# عمل‌ها و کمینه‌ی نقش لازم برای هر کدام
ROLE_RANK = {R_MEMBER: 0, R_MOD: 1, R_ADMIN: 2, R_OWNER: 3}
MIN_ROLE = {
    "read": R_MEMBER, "chat.read": R_MEMBER, "timer.join": R_MEMBER, "members.view": R_MEMBER,
    "chat.delete_any": R_MOD, "members.approve": R_MOD, "members.kick": R_MOD,
    "room.edit": R_ADMIN, "invite.manage": R_ADMIN, "book.set": R_ADMIN, "timer.control": R_ADMIN,
    "group.offer": R_ADMIN, "chat.toggle": R_ADMIN, "members.ban": R_ADMIN,
    "room.transfer": R_OWNER, "room.delete": R_OWNER, "room.close": R_OWNER, "members.set_role": R_OWNER,
}
# مدیر فقط مواردی را دارد که مالک به او داده؛ برای نقش‌های دیگر ثابت است
ADMIN_GRANTABLE = {"room.edit", "invite.manage", "book.set", "timer.control", "group.offer",
                   "chat.toggle", "members.ban", "members.kick", "members.approve", "chat.delete_any"}


def effective_role(member) -> str | None:
    if member is None or member.status != M_ACTIVE:
        return None
    return member.role


def can(*, action: str, room, member, user_banned: bool = False, room_status_ok: bool = True) -> bool:
    """room/member: اشیای مدل (یا هر شیء هم‌شکل). member=None یعنی عضو نیست."""
    if user_banned or room is None or room.status != "active" or not room_status_ok:
        return False
    role = effective_role(member)
    if role is None or action not in MIN_ROLE:
        return False
    need = MIN_ROLE[action]
    if ROLE_RANK[role] >= ROLE_RANK[need]:
        if role == R_ADMIN and action in ADMIN_GRANTABLE:
            return bool((member.perms or {}).get(action, False))
        return True
    if role == R_ADMIN and action in ADMIN_GRANTABLE:
        return bool((member.perms or {}).get(action, False))
    if role == R_MOD and action in ("chat.delete_any", "members.kick", "members.approve"):
        return True
    return False


def can_chat_send(room, member, user_banned=False, chat_globally_enabled=True) -> bool:
    return bool(chat_globally_enabled and room is not None and room.allow_chat and room.status == "active"
                and not user_banned and effective_role(member) is not None)


def can_discover(room, member, viewer_is_staff: bool) -> bool:
    """آیا اتاق در فهرست/جست‌وجوی این بیننده ظاهر شود؟ خصوصی/فهرست‌نشده هرگز برای غیرعضو."""
    if room.status != "active":
        return viewer_is_staff
    if viewer_is_staff:
        return True
    if effective_role(member) is not None:
        return True
    return room.visibility == PUBLIC


def can_join_directly(room, member_status: str | None, *, public_enabled: bool) -> str:
    """نتیجه: 'join' | 'request' | 'deny'. خصوصی/فهرست‌نشده فقط با دعوت معتبر (جداگانه بررسی می‌شود)."""
    if member_status in ("banned", "kicked"):
        return "deny"
    if room.status != "active":
        return "deny"
    if room.visibility != PUBLIC or not public_enabled:
        return "deny"
    return "join" if room.join_policy == "open" else "request"


def clamp_role_from_invite(inv_role: str) -> str:
    """لینک دعوت هرگز نقش مالک/مدیر نمی‌دهد (جلوگیری از دستکاری نقش)."""
    return inv_role if inv_role in (R_MEMBER, R_MOD) else R_MEMBER


def file_visible(f, *, viewer_id: int, is_staff: bool, viewer_room_ids: set[int], file_room_ids: set[int]) -> bool:
    if f.status != "active":
        return is_staff or f.owner_id == viewer_id and f.status == "pending"
    if is_staff or f.owner_id == viewer_id:
        return True
    if f.access == "public":
        return True
    if f.access == "room":
        return bool(viewer_room_ids & file_room_ids)
    return False
