"""کلاینت کوچک Bot API برای بک‌آپ: آپلود، پین/آن‌پین، حذف، فوروارد و دانلود جریانی.

* توکن هرگز در پیام خطا/لاگ نمی‌آید (استثنای httpx حاوی URL است و عمداً حذف می‌شود).
* 429 (Too Many Requests) با احترام به retry_after دوباره تلاش می‌شود.
"""
from __future__ import annotations

import time
from urllib.parse import quote

import httpx


class BackupTelegramError(RuntimeError):
    def __init__(self, message: str, code: str = "telegram_error"):
        super().__init__(message)
        self.code = code


def _classify(description: str, status: int) -> str:
    d = (description or "").lower()
    if "not enough rights" in d or "administrator rights" in d or "can't pin" in d or "need administrator" in d:
        return "no_admin_rights"          # ربات در گروه ادمین نیست یا اجازهٔ Pin messages ندارد
    if "chat not found" in d:
        return "chat_not_found"
    if "unauthorized" in d or status == 401:
        return "bad_token"
    if "kicked" in d or "not a member" in d or "forbidden" in d or status == 403:
        return "forbidden"
    if "message to" in d and ("not found" in d or "can't be" in d):
        return "message_gone"
    if "too large" in d or status == 413:
        return "too_large"
    if status == 429:
        return "rate_limited"
    return f"http_{status}" if status else "telegram_error"


class BackupTelegram:
    def __init__(self, token: str, chat_id: str, base: str = "https://api.telegram.org", timeout: float = 120.0):
        self.token, self.chat_id = token, str(chat_id)
        self.base = base.rstrip("/")
        self.timeout = timeout
        self.api = f"{self.base}/bot{self.token}"

    # ───────────── پایه ─────────────
    def _call(self, method: str, data: dict | None = None, files: dict | None = None,
              timeout: float | None = None, retries: int = 2):
        last = BackupTelegramError(f"Telegram {method} failed", "telegram_error")
        for attempt in range(retries + 1):
            try:
                with httpx.Client(timeout=httpx.Timeout(timeout or self.timeout, connect=15.0)) as client:
                    r = client.post(f"{self.api}/{method}", data=data, files=files)
                try:
                    payload = r.json()
                except ValueError:
                    payload = {}
            except httpx.TimeoutException:
                last = BackupTelegramError(f"Telegram {method} timed out", "timeout")
            except httpx.HTTPError:
                last = BackupTelegramError(f"Telegram {method} network error", "network")   # بدون URL (توکن)
            else:
                if isinstance(payload, dict) and payload.get("ok"):
                    return payload.get("result")
                desc = str((payload or {}).get("description", "")) if isinstance(payload, dict) else ""
                desc = desc.replace(self.token, "[redacted]")[:300]
                wait = ((payload or {}).get("parameters") or {}).get("retry_after") if isinstance(payload, dict) else None
                if r.status_code == 429 and isinstance(wait, int) and wait <= 30 and attempt < retries:
                    time.sleep(wait + 1)
                    last = BackupTelegramError(f"Telegram {method} rate limited", "rate_limited")
                    if files:
                        raise last   # فایل باز مصرف شده؛ سطح بالاتر دوباره می‌سازد
                    continue
                raise BackupTelegramError(f"Telegram {method} failed: {desc or r.status_code}", _classify(desc, r.status_code))
            if files:
                break                # بدنهٔ آپلود قابل بازپخش نیست؛ تلاش مجدد را سطح بالاتر (چرخهٔ بعد) انجام می‌دهد
            time.sleep(2 * (attempt + 1))
        raise last

    # ───────────── عملیات ─────────────
    def get_me(self) -> dict:
        return self._call("getMe", timeout=20.0)

    def get_chat(self) -> dict:
        res = self._call("getChat", data={"chat_id": self.chat_id}, timeout=30.0)
        if not isinstance(res, dict):
            raise BackupTelegramError("Telegram getChat returned an unexpected result", "bad_response")
        return res

    def send_document(self, filename: str, data: bytes, caption: str) -> dict:
        res = self._call("sendDocument", data={"chat_id": self.chat_id, "caption": caption,
                                               "disable_content_type_detection": "true"},
                         files={"document": (filename, data, "application/zip")}, retries=0)
        doc = res.get("document") if isinstance(res, dict) else None
        if not isinstance(doc, dict) or not doc.get("file_id") or not res.get("message_id"):
            raise BackupTelegramError("Telegram upload response had no document", "bad_response")
        return {"message_id": int(res["message_id"]), "file_id": str(doc["file_id"]),
                "file_size": int(doc.get("file_size") or len(data))}

    def pin(self, message_id: int) -> None:
        self._call("pinChatMessage", data={"chat_id": self.chat_id, "message_id": message_id,
                                           "disable_notification": "true"}, timeout=30.0)

    def unpin(self, message_id: int) -> None:
        self._call("unpinChatMessage", data={"chat_id": self.chat_id, "message_id": message_id}, timeout=30.0)

    def delete(self, message_id: int) -> None:
        self._call("deleteMessage", data={"chat_id": self.chat_id, "message_id": message_id}, timeout=30.0)

    def forward(self, message_id: int) -> dict:
        """پیام را داخل همان گروه فوروارد می‌کند تا file_id بخش‌های قدیمی‌تر به‌دست بیاید (Bot API پیام را مستقیم نمی‌خواند)."""
        res = self._call("forwardMessage", data={"chat_id": self.chat_id, "from_chat_id": self.chat_id,
                                                 "message_id": message_id, "disable_notification": "true"}, timeout=30.0)
        doc = res.get("document") if isinstance(res, dict) else None
        if not isinstance(doc, dict) or not doc.get("file_id"):
            raise BackupTelegramError("Forwarded message has no document", "message_gone")
        return {"message_id": int(res["message_id"]), "file_id": str(doc["file_id"])}

    def download(self, file_id: str, fp, max_bytes: int = 20 * 1024 * 1024) -> int:
        info = self._call("getFile", data={"file_id": file_id}, timeout=30.0)
        path = info.get("file_path") if isinstance(info, dict) else None
        if not path or path.startswith("/") or ".." in path.split("/"):
            raise BackupTelegramError("Telegram returned an invalid file path", "bad_response")
        total = 0
        try:
            with httpx.Client(timeout=httpx.Timeout(self.timeout, connect=15.0), follow_redirects=False) as client:
                with client.stream("GET", f"{self.base}/file/bot{self.token}/{quote(path, safe='/')}") as r:
                    if r.status_code != 200:
                        raise BackupTelegramError(f"Telegram file download failed: {r.status_code}", f"http_{r.status_code}")
                    for chunk in r.iter_bytes(64 * 1024):
                        total += len(chunk)
                        if total > max_bytes + 1024:
                            raise BackupTelegramError("Backup part exceeds the Bot API download limit", "too_large")
                        fp.write(chunk)
        except httpx.HTTPError:
            raise BackupTelegramError("Telegram file download failed", "network") from None
        return total
