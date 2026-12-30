"""لاگی که توکن ربات را چاپ نمی‌کند."""
import logging
import re

_TOKEN = re.compile(r"[0-9]{5,}:[A-Za-z0-9_-]{20,}")

_KEY = re.compile(r"sk-ant-[A-Za-z0-9_-]+")


_secrets = set()


def register(*values):
    """رازهایی که قالب ثابتی ندارند (API_HASH، Session) پس از خواندن تنظیمات ثبت می‌شوند."""
    _secrets.update(v for v in values if v and len(v) >= 8)


def redact(text) -> str:
    text = _KEY.sub("***", _TOKEN.sub("***", str(text)))
    for secret in _secrets:
        text = text.replace(secret, "***")
    return text


class SafeFormatter(logging.Formatter):
    def format(self, record):
        return redact(super().format(record))  # شامل traceback


def setup():
    handler = logging.StreamHandler()
    handler.setFormatter(SafeFormatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
