"""اکانت اصلی: Session جدا از آرشیو، رشته و loop جدا، اتصال فقط هنگام نیاز."""
import asyncio
import logging
import threading
import time
from types import SimpleNamespace

from .identity import SendRefused

TIMEOUT = 30
log = logging.getLogger("swmc.assistant")


def as_message(event, sender):
    """رویداد Telethon به همان شکلی که دستگیره‌های ربات می‌خوانند."""
    forwarded = getattr(event.message, "fwd_from", None)
    return SimpleNamespace(
        text=event.raw_text, message_id=event.id, reply_to_message=None, account_mention=True,
        chat=SimpleNamespace(id=event.chat_id, type="supergroup"),
        from_user=SimpleNamespace(id=event.sender_id or 0, is_bot=bool(getattr(sender, "bot", False))),
        forward_date=1 if forwarded else None,
        sender_chat=None if getattr(sender, "first_name", None) is not None else True)


def make_client(cfg, session):
    from telethon import TelegramClient
    from telethon.sessions import StringSession

    return TelegramClient(StringSession(session), cfg.api_id, cfg.api_hash,
                          flood_sleep_threshold=0, receive_updates=True)


class Account:
    def __init__(self, cfg, session, factory=make_client):
        self.cfg, self.session, self.factory = cfg, session, factory
        self.client, self.loop, self.blocked_until = None, None, 0.0
        self.lock = threading.Lock()

    async def _ready(self):
        if self.client is None:
            self.client = self.factory(self.cfg, self.session)
        if not self.client.is_connected():
            await self.client.connect()
            if not await self.client.is_user_authorized():
                raise SendRefused("unauthorized:user_account")
            await self.client.get_dialogs()  # شناخت گروه‌ها در Session رشته‌ای

    def _start(self):
        with self.lock:
            if self.loop is None:
                self.loop = asyncio.new_event_loop()
                threading.Thread(target=self.loop.run_forever, daemon=True).start()

    def listen(self, handle, events=None):
        """mention یا reply به اکانت اصلی در سوپرگروه (فقط آنجا شمارهٔ پیام با ربات یکی است)."""
        async def on_message(event):
            if not event.mentioned or not str(event.chat_id).startswith("-100") or not event.raw_text:
                return
            sender = await event.get_sender()
            message = as_message(event, sender)
            await self.loop.run_in_executor(None, handle, message)  # پاسخ‌سازی loop را نگه ندارد

        async def start():
            await self._ready()
            builder = events
            if builder is None:
                from telethon import events as telethon_events
                builder = telethon_events.NewMessage(incoming=True)
            self.client.add_event_handler(on_message, builder)

        def done(future):
            if future.exception():
                log.warning("account listen: %s", type(future.exception()).__name__)

        self._start()
        asyncio.run_coroutine_threadsafe(start(), self.loop).add_done_callback(done)
        return on_message

    def check(self) -> bool:
        """اتصال و ورود اکانت، بدون ارسال پیام."""
        async def probe():
            await self._ready()
            return await self.client.is_user_authorized()

        self._start()
        return asyncio.run_coroutine_threadsafe(probe(), self.loop).result(TIMEOUT)

    async def _send(self, chat_id, text, reply_to):
        await self._ready()
        # شمارهٔ پیام فقط در سوپرگروه بین ربات و اکانت یکی است
        reply = reply_to if str(chat_id).startswith("-100") else None
        return (await self.client.send_message(chat_id, text, reply_to=reply)).id

    def send(self, chat_id, text, reply_to):
        with self.lock:
            if time.monotonic() < self.blocked_until:
                raise SendRefused("flood_wait")
        self._start()
        future = asyncio.run_coroutine_threadsafe(self._send(chat_id, text, reply_to), self.loop)
        try:
            return future.result(TIMEOUT)
        except SendRefused:
            raise
        except Exception as error:
            future.cancel()
            seconds = getattr(error, "seconds", None)  # FloodWait و SlowMode: بدون تکرار
            if seconds:
                self.blocked_until = time.monotonic() + seconds
                raise SendRefused("flood_wait") from None
            raise SendRefused(f"error:{type(error).__name__}") from None
