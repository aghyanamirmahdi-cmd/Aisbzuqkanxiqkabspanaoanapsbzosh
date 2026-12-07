"""درگاه‌های پرداخت فروشگاه.

- ``none``          : پرداخت غیرفعال (پیش‌فرض؛ checkout با 503 بسته می‌ماند).
- ``zarinpal``      : زرین‌پال API نسخهٔ ۴ (request / StartPay / verify).
- ``sandbox_test``  : فقط برای توسعه و تست؛ در APP_ENV=production هرگز فعال نمی‌شود.

هیچ پرداختی بدون تأیید سرور-به-سرور «موفق» حساب نمی‌شود. کلیدها فقط از Environment خوانده می‌شوند.
مبلغ تأییدشده همیشه مبلغ ذخیره‌شده در دیتابیس است، نه چیزی که از مرورگر آمده.
"""
import os
import secrets
from dataclasses import dataclass


class GatewayUnavailable(Exception):
    """درگاه پیکربندی نشده یا در دسترس نیست."""


class GatewayRejected(Exception):
    """درگاه درخواست را رد کرد."""


@dataclass
class StartResult:
    provider_ref: str
    redirect_url: str


@dataclass
class VerifyResult:
    paid: bool
    txn_ref: str = ""
    code: str = ""


def provider_name() -> str:
    name = (os.environ.get("MARKETPLACE_PAYMENT_PROVIDER") or os.environ.get("PAYMENT_PROVIDER") or "none").strip().lower()
    return name if name in ("zarinpal", "sandbox_test") else "none"


def _is_prod() -> bool:
    return os.environ.get("APP_ENV", "development") == "production"


class Gateway:
    name = "none"
    label = "غیرفعال"

    def start(self, *, amount_minor: int, currency: str, callback_url: str, description: str, mobile: str = "") -> StartResult:
        raise GatewayUnavailable()

    def verify(self, *, provider_ref: str, amount_minor: int, params: dict) -> VerifyResult:
        raise GatewayUnavailable()


class ZarinpalGateway(Gateway):
    name = "zarinpal"
    label = "زرین‌پال"

    def __init__(self):
        self.merchant_id = (os.environ.get("ZARINPAL_MERCHANT_ID") or "").strip()
        self.sandbox = (os.environ.get("ZARINPAL_SANDBOX") or "").strip().lower() in ("1", "true", "yes")
        if not self.merchant_id:
            raise GatewayUnavailable()
        self.api = "https://sandbox.zarinpal.com" if self.sandbox else "https://payment.zarinpal.com"
        self.pay = "https://sandbox.zarinpal.com" if self.sandbox else "https://payment.zarinpal.com"

    def _post(self, path: str, body: dict) -> dict:
        import httpx
        try:
            r = httpx.post(self.api + path, json=body, headers={"accept": "application/json"}, timeout=15.0)
        except httpx.HTTPError as exc:  # noqa: BLE001
            raise GatewayUnavailable() from exc
        try:
            return r.json()
        except ValueError as exc:
            raise GatewayUnavailable() from exc

    def start(self, *, amount_minor, currency, callback_url, description, mobile=""):
        if currency != "IRR":
            raise GatewayRejected("زرین‌پال فقط ریال (IRR) را پشتیبانی می‌کند")
        body = {"merchant_id": self.merchant_id, "amount": int(amount_minor), "callback_url": callback_url,
                "description": description[:500]}
        if mobile:
            body["metadata"] = {"mobile": mobile}
        data = self._post("/pg/v4/payment/request.json", body)
        d = data.get("data") or {}
        if isinstance(d, dict) and d.get("code") == 100 and d.get("authority"):
            return StartResult(provider_ref=str(d["authority"]), redirect_url=f"{self.pay}/pg/StartPay/{d['authority']}")
        raise GatewayRejected("درگاه درخواست پرداخت را نپذیرفت")

    def verify(self, *, provider_ref, amount_minor, params):
        # فقط وقتی بانک Status=OK برگردانده verify صدا زده می‌شود؛ تصمیم نهایی همیشه با خود verify است.
        if str(params.get("Status", "")).upper() != "OK":
            return VerifyResult(paid=False, code="NOK")
        data = self._post("/pg/v4/payment/verify.json",
                          {"merchant_id": self.merchant_id, "amount": int(amount_minor), "authority": provider_ref})
        d = data.get("data") or {}
        code = d.get("code") if isinstance(d, dict) else None
        if code in (100, 101):  # 101 = قبلاً verify شده
            return VerifyResult(paid=True, txn_ref=str(d.get("ref_id", "")), code=str(code))
        return VerifyResult(paid=False, code=str(code))


class SandboxGateway(Gateway):
    """درگاه آزمایشی: کاربر بلافاصله به callback برمی‌گردد و Status=OK موفق حساب می‌شود.
    فقط برای توسعه؛ در production فعال نمی‌شود."""
    name = "sandbox_test"
    label = "درگاه آزمایشی (فقط توسعه)"

    def __init__(self):
        if _is_prod():
            raise GatewayUnavailable()

    def start(self, *, amount_minor, currency, callback_url, description, mobile=""):
        ref = "SBX" + secrets.token_hex(12)
        sep = "&" if "?" in callback_url else "?"
        return StartResult(provider_ref=ref, redirect_url=f"{callback_url}{sep}Authority={ref}&Status=OK")

    def verify(self, *, provider_ref, amount_minor, params):
        if str(params.get("Status", "")).upper() != "OK" or not provider_ref.startswith("SBX"):
            return VerifyResult(paid=False, code="NOK")
        return VerifyResult(paid=True, txn_ref="SBXTXN" + provider_ref[3:11], code="100")


def get_gateway() -> Gateway:
    name = provider_name()
    if name == "zarinpal":
        return ZarinpalGateway()
    if name == "sandbox_test":
        return SandboxGateway()
    raise GatewayUnavailable()


def payment_status() -> dict:
    """وضعیت برای UI/مدیریت؛ بدون افشای کلید."""
    name = provider_name()
    try:
        g = get_gateway()
        return {"enabled": True, "provider": g.name, "label": g.label, "reason": ""}
    except GatewayUnavailable:
        reason = "درگاه پرداخت پیکربندی نشده است"
        if name == "zarinpal":
            reason = "ZARINPAL_MERCHANT_ID تنظیم نشده است"
        elif name == "sandbox_test":
            reason = "درگاه آزمایشی در production غیرفعال است"
        return {"enabled": False, "provider": name, "label": "غیرفعال", "reason": reason}
