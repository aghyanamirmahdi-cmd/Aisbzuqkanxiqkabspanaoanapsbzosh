"""اکانت آرشیو (MTProto با Telethon).

    python -m swmc.tg_user login    ورود تعاملی، فقط در ترمینال سرور
    python -m swmc.tg_user check    بررسی دسترسی به سه گروه
"""
import asyncio
import os
import sys

from dotenv import load_dotenv

from . import config


def make_client(cfg):
    from telethon import TelegramClient  # وابستگی فقط همین‌جا لازم است

    if not cfg.api_id:
        raise config.ConfigError("API_ID و API_HASH تنظیم نشده‌اند")
    if cfg.session_string:  # سرور بدون دیسک: Session از متغیر محیطی
        from telethon.sessions import StringSession

        return TelegramClient(StringSession(cfg.session_string), cfg.api_id, cfg.api_hash, flood_sleep_threshold=0)
    os.umask(0o077)  # فایل Session فقط برای مالک
    os.makedirs(os.path.dirname(os.path.abspath(cfg.session_path)), exist_ok=True)
    return TelegramClient(cfg.session_path, cfg.api_id, cfg.api_hash, flood_sleep_threshold=0)


async def with_flood_wait(call, retries=3, max_wait=300, sleep=asyncio.sleep):
    """فقط FloodWait تکرار می‌شود؛ انتظار طولانی به فراخواننده برمی‌گردد."""
    for attempt in range(retries + 1):
        try:
            return await call()
        except Exception as error:
            seconds = getattr(error, "seconds", None)
            if type(error).__name__ != "FloodWaitError" or seconds is None \
                    or seconds > max_wait or attempt == retries:
                raise
            await sleep(seconds + 1)


async def check_chat(client, chat_id) -> str:
    """'ok' یا دلیل مشکل. چیزی در گروه ارسال نمی‌کند."""
    try:
        chat = await with_flood_wait(lambda: client.get_entity(chat_id))
        channel = getattr(chat, "broadcast", False)
        if not channel and not getattr(chat, "megagroup", False):
            return "سوپرگروه یا کانال نیست"
        if getattr(chat, "username", None):
            return "عمومی است؛ باید خصوصی باشد"
        rights = await with_flood_wait(lambda: client.get_permissions(chat, "me"))
        if rights.is_banned or rights.has_left:
            return "اکانت عضو فعال نیست"
        if channel and not rights.post_messages:
            return "اجازهٔ ارسال در کانال ندارد"
        banned = getattr(chat, "default_banned_rights", None)
        if not channel and not rights.is_admin and banned and (banned.send_messages or banned.send_media):
            return "ارسال پیام یا فایل برای اعضا بسته است"
        return "ok"
    except Exception as error:
        return f"خطا: {type(error).__name__}"


async def check_all(client, chats) -> dict:
    await client.connect()
    try:
        if not await client.is_user_authorized():
            return {"account": "وارد نشده؛ دستور login را اجرا کنید"}
        if (await client.get_me()).bot:
            return {"account": "Session متعلق به ربات است، نه اکانت کاربری"}
        await with_flood_wait(client.get_dialogs)  # برای شناختن گروه‌ها از روی آیدی
        result = {"account": "ok"}
        for key, chat_id in chats.items():
            result[key] = await check_chat(client, chat_id) if chat_id else "تنظیم نشده"
        return result
    finally:
        await client.disconnect()


async def _main(command):
    cfg = config.load()
    client = make_client(cfg)
    if command == "login":
        await client.start()  # شماره، کد و رمز دومرحله‌ای را در ترمینال می‌پرسد
        await client.disconnect()
        os.chmod(cfg.session_path, 0o600)
        print("ورود انجام شد.")
        return 0
    result = await check_all(client, cfg.chats)
    for key, value in result.items():
        print(f"{key}: {value}")
    return 0 if all(v == "ok" for v in result.values()) else 1


if __name__ == "__main__":
    if sys.argv[1:] not in (["login"], ["check"]):
        sys.exit("usage: python -m swmc.tg_user login|check")
    load_dotenv()
    sys.exit(asyncio.run(_main(sys.argv[1])))
