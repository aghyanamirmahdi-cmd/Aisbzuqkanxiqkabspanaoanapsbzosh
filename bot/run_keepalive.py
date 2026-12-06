# -*- coding: utf-8 -*-
"""اجرای مستقل: فقط اتصال و keep-alive بین ربات و سایت (اگر ربات اصلی‌ات جای دیگری اجرا می‌شود)."""
import logging
import time

from bot_link import start_from_env

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

if __name__ == "__main__":
    link = start_from_env()
    if link is None:
        raise SystemExit("SITE_URL و BOT_LINK_SECRET را تنظیم کنید.")
    while True:
        time.sleep(3600)
