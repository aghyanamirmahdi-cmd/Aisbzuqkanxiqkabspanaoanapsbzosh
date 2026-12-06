from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.botlink import service
from app.core.config import get_settings
from app.core.deps import require_owner
from app.users.models import User

router = APIRouter(prefix="/api/bot-link", tags=["bot-link"])
admin_router = APIRouter(prefix="/api/admin/bot-link", tags=["bot-link"])


def _authenticate(request: Request) -> None:
    s = get_settings()
    if len(s.bot_link_secret) < 24:
        raise HTTPException(503, "BOT_LINK_SECRET روی سرور تنظیم نشده است (حداقل ۲۴ کاراکتر)")
    ok = service.verify(s.bot_link_secret, request.headers.get(service.HDR_TS, ""),
                        request.headers.get(service.HDR_SIG, ""), request.method, request.url.path)
    if not ok:
        raise HTTPException(401, "امضای ربات نامعتبر است")


class HeartbeatIn(BaseModel):
    name: str = Field("", max_length=60)
    version: str = Field("", max_length=30)


@router.get("/ping")
def ping(request: Request):
    """ربات با GET امضاشده صدا می‌زند؛ هم سایت را بیدار نگه می‌دارد و هم حضور ربات را ثبت می‌کند."""
    _authenticate(request)
    service.record_bot_seen()
    return {"ok": True, "time": datetime.now(timezone.utc).isoformat(timespec="seconds")}


@router.post("/heartbeat")
def heartbeat(request: Request, body: HeartbeatIn | None = None):
    _authenticate(request)
    b = body or HeartbeatIn()
    service.record_bot_seen(b.name, b.version)
    return {"ok": True, "interval": get_settings().bot_link_interval}


@admin_router.get("/status")
def status(owner: User = Depends(require_owner)):
    s = get_settings()
    st = service.load_state()
    now = datetime.now(timezone.utc)

    def age(key):
        v = st.get(key)
        if not v:
            return None
        try:
            return int((now - datetime.fromisoformat(v)).total_seconds())
        except ValueError:
            return None

    window = s.bot_link_interval * 3
    bot_age, site_age = age("bot_last_seen"), age("site_to_bot_ok_at")
    return {
        "enabled": s.bot_link_enabled, "secret_configured": len(s.bot_link_secret) >= 24,
        "bot_url_configured": bool(s.bot_public_url), "self_url_configured": bool(s.public_base_url),
        "interval_seconds": s.bot_link_interval,
        "bot_to_site": {"alive": bot_age is not None and bot_age <= window, "last_seen_seconds_ago": bot_age,
                        "bot_name": st.get("bot_name", ""), "bot_version": st.get("bot_version", ""),
                        "count": st.get("bot_seen_count", 0)},
        "site_to_bot": {"alive": site_age is not None and site_age <= window, "last_ok_seconds_ago": site_age,
                        "last": st.get("site_to_bot")},
        "self_ping": st.get("self_ping"), "telegram": st.get("telegram"),
    }


@admin_router.post("/test")
def test_now(owner: User = Depends(require_owner)):
    """یک دور کامل را همین حالا اجرا می‌کند (بدون تلاش مجدد، برای پاسخ سریع)."""
    return {"result": service.run_cycle(attempts=1, delay=0)}
