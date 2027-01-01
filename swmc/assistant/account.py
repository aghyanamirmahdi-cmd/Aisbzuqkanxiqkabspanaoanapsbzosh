"""اکانت اصلی: Session جدا از آرشیو، رشته و loop جدا، اتصال فقط هنگام نیاز."""
import asyncio
import logging
import threading
import time
from collections import deque
from concurrent.futures import TimeoutError as Timeout
from types import SimpleNamespace

from .account_ops import SERVICE_IDS, Ops, secret
from .identity import SendRefused

TIMEOUT = 30
log = logging.getLogger("swmc.assistant")


def as_message(event, sender):
    """رویداد Telethon به همان شکلی که دستگیره‌های ربات می‌خوانند."""
    forwarded = getattr(event.message, "fwd_from", None)
    return SimpleNamespace(
        text=event.raw_text or "", message_id=event.id, reply_to_message=None, account_mention=True,
        sticker=getattr(event.message, "sticker", None) and SimpleNamespace(
            emoji=getattr(getattr(event.message, "file", None), "emoji", "")),
        chat=SimpleNamespace(id=event.chat_id, type="supergroup"),
        from_user=SimpleNamespace(id=event.sender_id or 0, is_bot=bool(getattr(sender, "bot", False)),
                                  first_name=getattr(sender, "first_name", None),
                                  last_name=getattr(sender, "last_name", None)),
        forward_date=1 if forwarded else None,
        sender_chat=None if getattr(sender, "first_name", None) is not None else True)


def make_client(cfg, session):
    from telethon import TelegramClient
    from telethon.sessions import StringSession

    return TelegramClient(StringSession(session), cfg.api_id, cfg.api_hash,
                          flood_sleep_threshold=0, receive_updates=True)


class Account(Ops):
    def __init__(self, cfg, session, factory=make_client):
        self.cfg, self.session, self.factory = cfg, session, factory
        self.client, self.loop, self.blocked_until = None, None, 0.0
        self.lock = threading.Lock()
        self.recent = deque(maxlen=50)  # متن‌هایی که خود دستیار فرستاده تا به خودش جواب ندهد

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

    def listen(self, handle, events=None, learner=None, watcher=None):
        """mention، reply یا صدا زدن اسم دستیار در سوپرگروه (فقط آنجا شمارهٔ پیام با ربات یکی است).

        handle.calls(text): آیا اسم دستیار صدا زده شده؛ در این حالت پیام خود مالک هم پاسخ داده می‌شود.

        learner: همهٔ پیام‌های گروه‌هایی که wants(chat_id) بگوید، با پیام‌های خود اکانت، به take داده می‌شود.
        """
        async def alert(event, private):
            """هشدارهای مالک؛ خطای آن پاسخ‌دهی را متوقف نمی‌کند."""
            try:
                if event.chat_id in SERVICE_IDS or secret(getattr(event, "message", event)):
                    return
                hits = await self.loop.run_in_executor(None, watcher.match, event.chat_id, event.sender_id,
                                                       event.raw_text)
                if not hits:
                    return
                sender = await event.get_sender()
                # پیام خصوصی ربات‌ها (از جمله خود هشدار) دوباره هشدار نمی‌سازد
                if private and (getattr(sender, "bot", False) or getattr(sender, "is_self", False)):
                    return
                chat = await event.get_chat()
                name = getattr(sender, "first_name", None) or getattr(sender, "title", None) or "?"
                title = getattr(chat, "title", None) or getattr(chat, "first_name", None)
                await self.loop.run_in_executor(None, watcher.alert, hits, event.chat_id, title, name, event.raw_text)
            except Exception as error:
                log.warning("watch: %s", type(error).__name__)

        async def on_message(event):
            private = getattr(event, "is_private", False)
            if watcher and not getattr(event, "out", False):
                await alert(event, private)
            if learner and not private and str(event.chat_id).startswith("-100") \
                    and await self.loop.run_in_executor(None, learner.wants, event.chat_id):
                message = as_message(event, await event.get_sender())
                if await self.loop.run_in_executor(None, learner.take, message):
                    return  # فرمان عضو بود
            text, out = event.raw_text, getattr(event, "out", False)
            if not text or (out and (private or text.strip() in self.recent)):
                return
            if not private:
                if not str(event.chat_id).startswith("-100"):
                    return
                calls = getattr(handle, "calls", None)
                named = bool(calls) and await self.loop.run_in_executor(None, calls, text)
                if not (named or (event.mentioned and not out)):
                    return
            # کدهای ورود و پیام‌های رسمی تلگرام هرگز پردازش نمی‌شوند
            if private and event.chat_id in SERVICE_IDS:
                return
            sender = await event.get_sender()
            if private and (getattr(sender, "bot", False) or getattr(sender, "is_self", False)
                            or getattr(sender, "support", False)):
                return
            message = as_message(event, sender)
            if getattr(event, "is_reply", False):  # تا «۱» یا «همون» معنی داشته باشد
                above = await event.get_reply_message()
                if above is not None and above.raw_text:
                    message.reply_to_message = SimpleNamespace(text=above.raw_text, message_id=above.id,
                                                               from_user=None)
            if private:
                message.chat.type, message.account_dm = "private", True
            await self.loop.run_in_executor(None, handle, message)  # پاسخ‌سازی loop را نگه ندارد

        async def start():
            await self._ready()
            builder = events
            if builder is None:
                from telethon import events as telethon_events
                builder = telethon_events.NewMessage()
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

    def _call(self, coroutine):
        self._start()
        return asyncio.run_coroutine_threadsafe(coroutine, self.loop).result(TIMEOUT)

    async def _visible_dialogs(self):
        await self._ready()
        return [d for d in await self.client.get_dialogs() if d.id not in SERVICE_IDS]

    def dialogs(self, limit=25) -> list:
        async def run():
            return [d.name for d in (await self._visible_dialogs())[:limit] if d.name]

        return self._call(run())

    def groups(self) -> list:
        """[(شناسه، نام)] سوپرگروه‌های اکانت."""
        async def run():
            return [(d.id, d.name) for d in await self._visible_dialogs()
                    if d.name and getattr(d, "is_group", False) and str(d.id).startswith("-100")]

        return self._call(run())

    def search(self, query, limit=10):
        """([(چت، تاریخ، متن، لینک)]، [(عنوان، یوزرنیم) عمومی])."""
        async def run():
            await self._ready()
            found = []
            for message in await self.client.get_messages(None, search=query, limit=limit):
                if secret(message) or not message.raw_text:  # کدهای ورود هرگز
                    continue
                chat = await message.get_chat()
                title = getattr(chat, "title", None) or getattr(chat, "first_name", None) or "?"
                username, number = getattr(chat, "username", None), str(message.chat_id)
                link = (f"https://t.me/{username}/{message.id}" if username else
                        f"https://t.me/c/{number[4:]}/{message.id}" if number.startswith("-100") else "")
                found.append((title, f"{message.date:%Y-%m-%d}", " ".join(message.raw_text.split())[:150], link))
            try:
                public = await self._public(query, limit)
            except Exception as error:
                log.warning("public search: %s", type(error).__name__)
                public = []
            return found, public

        return self._call(run())

    async def _public(self, query, limit):
        from telethon.tl.functions.contacts import SearchRequest

        result = await self.client(SearchRequest(q=query, limit=limit))
        return [(c.title, c.username) for c in result.chats if getattr(c, "username", None)]

    def read(self, name, limit=80):
        """(نام‌های منطبق، خط‌ها)؛ اگر دقیقاً یک چت منطبق نباشد خط‌ها None است."""
        async def run():
            wanted = name.casefold()
            every = [d for d in await self._visible_dialogs() if d.name]
            match = [d for d in every if d.name.casefold() == wanted] or [d for d in every if wanted in d.name.casefold()]
            if len(match) != 1:
                return [d.name for d in match], None
            lines, size = [], 0
            for message in await self.client.get_messages(match[0].entity, limit=limit):  # تازه‌ترین اول
                if not message.raw_text or secret(message):
                    continue
                sender = "من" if message.out else getattr(message.sender, "first_name", None) or match[0].name
                line = f"{message.date:%Y-%m-%d %H:%M} {sender}: {message.raw_text[:500]}"
                size += len(line)
                if size > 8000:
                    break
                lines.append(line)
            return [match[0].name], lines[::-1]

        return self._call(run())

    async def _send(self, chat_id, text, reply_to):
        await self._ready()
        # شمارهٔ پیام فقط در سوپرگروه بین ربات و اکانت یکی است
        reply = reply_to if str(chat_id).startswith("-100") else None
        return (await self.client.send_message(chat_id, text, reply_to=reply)).id

    def act(self, make, timeout=TIMEOUT, outgoing=None):
        """اجرای یک کار روی loop اکانت؛ FloodWait رعایت می‌شود و خطا دوباره تلاش نمی‌شود."""
        with self.lock:
            if time.monotonic() < self.blocked_until:
                raise SendRefused("flood_wait")
        if outgoing:
            self.recent.append(outgoing.strip())
        self._start()
        future = asyncio.run_coroutine_threadsafe(make(), self.loop)
        try:
            return future.result(timeout)
        except SendRefused:
            raise
        except Timeout:  # شاید انجام شده باشد
            future.cancel()
            raise SendRefused("timeout") from None
        except Exception as error:
            future.cancel()
            seconds = getattr(error, "seconds", None)  # FloodWait و SlowMode: بدون تکرار
            if seconds:
                self.blocked_until = time.monotonic() + seconds
                raise SendRefused("flood_wait") from None
            raise SendRefused(f"error:{type(error).__name__}") from None

    def send(self, chat_id, text, reply_to):
        return self.act(lambda: self._send(chat_id, text, reply_to), outgoing=text)
