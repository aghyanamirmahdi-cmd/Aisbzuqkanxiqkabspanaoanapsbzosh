"""ساخت SESSION_STRING از داخل ربات، برای سروری که ترمینال ندارد.

شماره و رمز دومرحله‌ای فقط از Environment خوانده می‌شوند، پس با ربات نمی‌توان وارد اکانت دیگری شد.
کد ورود با دکمه وارد می‌شود و هیچ‌وقت به‌صورت پیام فرستاده نمی‌شود.
"""
import asyncio
import logging
import threading
import time

from . import logsafe

log = logging.getLogger("swmc.login")
COOLDOWN = 120  # ثانیه بین دو درخواست کد
TTL = 300  # مهلت وارد کردن کد
SHOW = 120  # رشته پس از این مدت از چت پاک می‌شود


def _new_client(cfg):
    from telethon import TelegramClient
    from telethon.sessions import StringSession

    return TelegramClient(StringSession(), cfg.api_id, cfg.api_hash)


class Login:
    def __init__(self, cfg, factory=_new_client):
        self.cfg, self.factory = cfg, factory
        self.loop = self.client = None
        self.code, self.code_hash, self.started = "", "", -COOLDOWN
        self.lock = threading.Lock()

    def _run(self, coroutine):
        if self.loop is None:  # کلاینت باید بین دو مرحله روی همان loop بماند
            self.loop = asyncio.new_event_loop()
            threading.Thread(target=self.loop.run_forever, daemon=True).start()
        return asyncio.run_coroutine_threadsafe(coroutine, self.loop).result(60)

    def close(self):
        client, self.client, self.code, self.code_hash = self.client, None, "", ""
        if client:
            try:
                self._run(client.disconnect())
            except Exception as error:
                log.warning("disconnect: %s", type(error).__name__)

    def start(self, now=None):
        now = time.monotonic() if now is None else now
        if now - self.started < COOLDOWN:
            raise ValueError("تازه کد خواسته‌اید؛ دو دقیقه صبر کنید.")
        self.close()
        self.started = now

        async def send():
            client = self.factory(self.cfg)
            await client.connect()
            self.client = client
            return await client.send_code_request(self.cfg.phone)

        self.code_hash = self._run(send()).phone_code_hash

    def submit(self, now=None) -> str:
        """رشتهٔ Session را برمی‌گرداند."""
        now = time.monotonic() if now is None else now
        if not self.client or now - self.started > TTL:
            self.close()
            raise ValueError("مهلت تمام شد؛ دوباره فرمان ورود را بزنید.")

        async def sign_in():
            try:
                await self.client.sign_in(self.cfg.phone, self.code, phone_code_hash=self.code_hash)
            except Exception as error:
                if type(error).__name__ != "SessionPasswordNeededError":
                    raise
                if not self.cfg.password:
                    raise ValueError("رمز دومرحله‌ای دارید: ARCHIVE_2FA_PASSWORD را در Env بگذارید.") from None
                await self.client.sign_in(password=self.cfg.password)
            return self.client.session.save()

        try:
            session = self._run(sign_in())
        except Exception as error:
            if type(error).__name__ == "PhoneCodeInvalidError":
                self.code = ""
                raise ValueError("کد اشتباه است؛ دوباره وارد کنید.") from None
            self.close()
            raise
        logsafe.register(session)
        self.close()  # قطع اتصال نشست را باطل نمی‌کند (log_out نمی‌زنیم)
        return session


def pad(code):
    rows = [[(str(n), f"lg:{n}") for n in row] for row in ((1, 2, 3), (4, 5, 6), (7, 8, 9))]
    rows.append([("⌫", "lg:back"), ("0", "lg:0"), ("✅", "lg:ok")])
    rows.append([("✖️ انصراف", "lg:cancel")])
    return f"کدی که تلگرام به اکانت آرشیو فرستاد را با دکمه‌ها وارد کنید:\n{'● ' * len(code) or '…'}", rows


def register(bot, telebot, cfg, worker=None, login=None, command="login", prefix="lg:",
             variable="SESSION_STRING", allowed=None, existing=None):
    """telebot: همان ماژولی که main استفاده می‌کند.
    existing: اگر داده شود، به‌جای بررسی Session آرشیو استفاده می‌شود."""
    allowed = allowed or (lambda user: user in cfg.admin_ids)
    login = login or Login(cfg)

    def markup(rows):
        keys = telebot.types.InlineKeyboardMarkup()
        for row in rows:  # pad با «lg:» می‌سازد؛ هر ورود پیشوند خودش را دارد
            keys.row(*[telebot.types.InlineKeyboardButton(t, callback_data=d.replace("lg:", prefix, 1))
                       for t, d in row])
        return keys

    def blocked():
        if existing is not None:
            if existing:
                return f"{variable} از قبل تنظیم است. برای ورود دوباره، اول آن را از Env پاک کنید."
        elif cfg.session_string or (worker is not None and worker.is_alive()):
            return "اکانت آرشیو از قبل تنظیم است. برای ورود دوباره، اول SESSION_STRING را از Env پاک کنید."
        if not (cfg.api_id and cfg.phone):
            return "اول API_ID، API_HASH و ARCHIVE_PHONE را در Env بگذارید."
        return None

    def delete(chat_id, message_id):
        try:
            bot.delete_message(chat_id, message_id)
        except Exception as error:
            log.warning("delete: %s", type(error).__name__)

    @bot.message_handler(commands=["login"] if command == "login" else [command], chat_types=["private"],
                         func=lambda m: m.chat.type == "private" and allowed(m.from_user.id))
    def begin(m):
        text = blocked()
        rows = []
        if not text:
            with login.lock:
                try:
                    login.start()
                    text, rows = pad("")
                except ValueError as error:
                    text = str(error)
                except Exception as error:
                    log.warning("login: %s", logsafe.redact(error))
                    login.close()
                    text = f"❌ درخواست کد ناموفق بود: {type(error).__name__}"
        bot.send_message(m.chat.id, text, reply_markup=markup(rows) if rows else None)

    @bot.callback_query_handler(func=lambda c: (c.data or "").startswith(prefix))
    def press(c):
        if not allowed(c.from_user.id) or c.message is None or c.message.chat.type != "private":
            return bot.answer_callback_query(c.id, "فقط مدیر.", show_alert=True)
        key, chat, message_id = c.data[len(prefix):], c.message.chat.id, c.message.message_id
        note = None
        with login.lock:
            if key == "del":
                delete(chat, message_id)
            elif key == "cancel":
                login.close()
                bot.edit_message_text("لغو شد.", chat, message_id)
            elif login.client is None:
                note = f"این ورود تمام شده؛ دوباره /{command} بزنید."
            elif key == "ok":
                try:
                    session = login.submit()
                except ValueError as error:
                    note = str(error)
                    if login.client:
                        text, rows = pad("")
                        bot.edit_message_text(text, chat, message_id, reply_markup=markup(rows))
                except Exception as error:
                    log.warning("login: %s", logsafe.redact(error))
                    note = f"❌ ورود ناموفق بود: {type(error).__name__}"
                else:
                    bot.edit_message_text("✅ وارد شد.", chat, message_id)
                    sent = bot.send_message(
                        chat, f"این را در {variable} رندر بگذارید. دو دقیقهٔ دیگر پاک می‌شود:\n\n"
                              f"<code>{session}</code>", parse_mode="HTML",
                        reply_markup=markup([[("🗑 کپی کردم، پاک کن", "lg:del")]]))
                    timer = threading.Timer(SHOW, delete, (chat, sent.message_id))
                    timer.daemon = True
                    timer.start()
            else:
                login.code = (login.code[:-1] if key == "back" else (login.code + key)[:8])
                text, rows = pad(login.code)
                try:
                    bot.edit_message_text(text, chat, message_id, reply_markup=markup(rows))
                except Exception:  # متن تغییر نکرده
                    pass
        bot.answer_callback_query(c.id, note, show_alert=bool(note))
