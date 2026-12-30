"""بررسی پیش از اجرا:   python -m swmc.doctor   (وقتی ربات خاموش است)

چیزی در گروه‌ها ارسال نمی‌کند و هیچ رازی چاپ نمی‌کند.
"""
import asyncio
import os
import sys
from importlib import metadata

from . import config, tg_user

NEEDED = {"pyTelegramBotAPI": (4, 31), "telethon": (1, 42), "python-dotenv": (1, 0),
          "pdfplumber": (0, 11), "pypdfium2": (4, 18), "Pillow": (10, 0)}


def packages(version=metadata.version) -> list:
    out = []
    for name, minimum in NEEDED.items():
        try:
            found = version(name)
        except metadata.PackageNotFoundError:
            out.append((False, f"{name} نصب نیست"))
            continue
        ok = tuple(int(x) for x in found.split(".")[:2]) >= minimum
        out.append((ok, f"{name} {found}" + ("" if ok else " (قدیمی است)")))
    return out


def files(cfg) -> list:
    out = []
    folder = os.path.dirname(os.path.abspath(cfg.db_path))
    os.makedirs(folder, exist_ok=True)
    out.append((os.access(folder, os.W_OK), "پوشهٔ دیتابیس قابل نوشتن است"))
    if os.name == "posix":
        for path in (".env", cfg.session_path):
            if os.path.exists(path):
                private = not os.stat(path).st_mode & 0o077
                out.append((private, f"دسترسی {path}" + ("" if private else f": اجرا کنید chmod 600 {path}")))
    return out


def bot_checks(bot, chats) -> list:
    try:
        me = bot.get_me()
    except Exception as error:  # متن خطا ممکن است توکن داشته باشد
        return [(False, f"توکن ربات: {type(error).__name__}")]
    out = [(True, f"ربات @{me.username}")]
    for key in ("ARCHIVE_PRIMARY_CHAT_ID", "ARCHIVE_BACKUP_CHAT_ID"):
        if not chats[key]:
            out.append((False, f"{key} تنظیم نشده"))
            continue
        try:
            status = bot.get_chat_member(chats[key], me.id).status
            out.append((status in ("administrator", "creator", "member"), f"ربات در {key}: {status}"))
        except Exception as error:
            out.append((False, f"ربات در {key}: {type(error).__name__}"))
    return out


def show(results) -> bool:
    for ok, text in results:
        print("✅" if ok else "❌", text)
    return all(ok for ok, _ in results)


def main() -> int:
    good = show([(sys.version_info >= (3, 10), f"Python {sys.version.split()[0]}")] + packages())
    if not good:
        print("اول: pip install -r requirements.txt")
        return 1
    import telebot
    from dotenv import load_dotenv

    load_dotenv()
    try:
        cfg = config.load()
    except config.ConfigError as error:
        show([(False, str(error))])
        return 1
    good = show(files(cfg) + bot_checks(telebot.TeleBot(cfg.bot_token), cfg.chats))
    if not cfg.api_id:
        return 0 if show([(False, "API_ID و API_HASH تنظیم نشده")]) else 1
    try:
        account = asyncio.run(tg_user.check_all(tg_user.make_client(cfg), cfg.chats))
    except Exception as error:
        account = {"account": type(error).__name__}
    good &= show([(value == "ok", f"اکانت آرشیو | {key}: {value}") for key, value in account.items()])
    print("آمادهٔ اجرا: python -m swmc.main" if good else "موارد ❌ را رفع کنید.")
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
