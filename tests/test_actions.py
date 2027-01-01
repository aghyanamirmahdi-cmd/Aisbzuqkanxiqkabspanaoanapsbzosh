"""کارهای اکانت، مرحله به مرحله. تلگرام و Telethon ساختگی‌اند."""
import sys
import threading
import types
import unittest
from datetime import datetime
from types import SimpleNamespace as NS
from unittest import mock

sys.path.insert(0, "tests")
import fake_telegram  # noqa: E402

sys.modules.setdefault("telebot", fake_telegram.module())  # menu به telebot نیاز دارد

from swmc import db, menu, subsystem_manager  # noqa: E402
from swmc.assistant import account, actions, identity, intents, persona, replies  # noqa: E402

NOW = datetime(2027, 1, 1, 12, 0, tzinfo=replies.TEHRAN)
ALI, REZA, SARA, ROOM, NEWS = 11, 12, 13, -100500, -100600


class Request:
    def __init__(self, *args, **kw):
        self.args, self.kw = args, kw


def fake_telethon():
    """فقط نام درخواست‌ها؛ امضای واقعی Telethon با این آزموده نمی‌شود."""
    names = {"functions.messages": ["SendReactionRequest", "DeleteScheduledMessagesRequest",
                                    "CheckChatInviteRequest", "ImportChatInviteRequest"],
             "functions.channels": ["JoinChannelRequest"],
             "types": ["ReactionEmoji", "DocumentAttributeSticker", "InputStickerSetEmpty"]}
    modules = {n: types.ModuleType(n) for n in ("telethon", "telethon.tl", "telethon.tl.functions")}
    for path, classes in names.items():
        module = modules[f"telethon.tl.{path}"] = types.ModuleType(path)
        for name in classes:
            setattr(module, name, type(name, (Request,), {}))
    return mock.patch.dict(sys.modules, modules)


def msg(number, text, out=False, origin=None):
    return NS(id=number, raw_text=text, out=out, action=None, chat_id=1, date=NOW,
              sender=NS(first_name="علی"), fwd_from=origin and NS(from_id=NS(user_id=origin)))


class Client:
    def __init__(self):
        self.calls, self.error = [], None
        room = dict(is_group=True, is_channel=False)
        self.chats = [
            self.dialog(ALI, "علی رضایی", unread=2), self.dialog(REZA, "رضا"), self.dialog(SARA, "رضا کریمی"),
            self.dialog(ROOM, "کلاس فیزیو", **room), self.dialog(NEWS, "اخبار", is_channel=True),
            self.dialog(777000, "Telegram", unread=1)]
        self.messages = {ALI: [msg(3, "کی میای؟"), msg(2, "دارم میام", out=True), msg(1, "سلام")],
                         ROOM: [msg(9, "امتحان شنبه است")]}

    def dialog(self, number, name, unread=0, is_group=False, is_channel=False):
        return NS(id=number, name=name, entity=number, unread_count=unread, is_group=is_group, is_channel=is_channel)

    def is_connected(self):
        return True

    async def get_dialogs(self):
        return self.chats

    async def get_input_entity(self, value):
        return value

    async def get_entity(self, name):
        return NS(title="کانال درسی") if name == "darsi" else NS(first_name="x")

    async def get_messages(self, peer, limit=None, ids=None, scheduled=False, offset_date=None):
        found = self.messages.get(peer, [])
        if offset_date is not None:
            found = [m for m in found if m.date < offset_date]
        if ids is not None:
            return next((m for m in found if m.id == ids), None)
        if scheduled:
            return [msg(40, "تبریک")]
        return found[:limit]

    def note(self, *what):
        if self.error:
            raise self.error
        self.calls.append(what)
        return NS(id=100)

    async def send_message(self, peer, text, reply_to=None, schedule=None, parse_mode=None):
        return self.note("send", peer, text, reply_to, schedule)

    async def forward_messages(self, target, number, source):
        self.note("forward", target, number, source)

    async def edit_message(self, peer, number, text, parse_mode=None):
        self.note("edit", peer, number, text)

    async def delete_messages(self, peer, numbers, revoke):
        self.note("delete", peer, numbers, revoke)

    async def send_file(self, peer, file, caption=None, parse_mode=None, force_document=False, attributes=None):
        self.note("file", peer, file.name, file.read(), force_document, bool(attributes))

    async def send_read_acknowledge(self, peer):
        self.note("read", peer)

    async def pin_message(self, peer, number, notify):
        self.note("pin", peer, number)

    async def unpin_message(self, peer, number):
        self.note("unpin", peer, number)

    async def delete_dialog(self, entity):
        self.note("leave", entity)

    async def __call__(self, request):
        self.note(type(request).__name__)
        return NS(title="گروه دعوتی")


class Base(unittest.TestCase):
    def setUp(self):
        patch = fake_telethon()
        patch.start()
        self.addCleanup(patch.stop)
        self.conn = db.connect(":memory:")
        db.migrate(self.conn)
        self.addCleanup(self.conn.close)
        subsystem_manager.set_enabled(self.conn, "assistant", True)
        self.client = Client()
        self.user = account.Account(None, "s", factory=lambda *a: self.client)
        self.bot = fake_telegram.Bot()
        self.bot.get_file = lambda f: NS(file_path=f)
        self.bot.download_file = lambda path: b"DATA"
        self.ai = None
        self.cfg = NS(owner_id=1, admin_ids=frozenset({1, 2}), ai_key="", ai_url="http://x", ai_model="m")
        self.tick = actions.register(self.bot, fake_telegram.module().types, self.cfg, self.conn, threading.Lock(),
                                     self.user, post=lambda request: self.ai(request), now=lambda: NOW)

    def send(self, text=None, user=1, kind="text", **extra):
        """پیام خصوصی به ربات؛ True یعنی دستگیرهٔ کارها آن را گرفت."""
        m = NS(text=text, content_type=kind, from_user=NS(id=user), chat=NS(id=user, type="private"),
               message_id=1, caption=None)
        m.__dict__.update(extra)
        for commands, kinds, func, handler in self.bot.messages:
            if kind not in kinds or (commands and not (text or "").startswith(tuple("/" + c for c in commands))):
                continue
            if func(m):
                handler(m)
                return True
        return False

    def last(self):
        return self.bot.sent[-1][1]

    def button(self, start):
        for _, _, markup in reversed(self.bot.sent):
            for label, data in markup or ():
                if label.startswith(start):
                    return data
        raise AssertionError("دکمه نیست: " + start)

    def press(self, start="✅", user=1):
        return self.bot.press(user, self.button(start))

    def done(self, text):
        """دستور، بدون اجرا پیش از تأیید، سپس تأیید."""
        self.assertTrue(self.send(text))
        self.assertEqual(self.client.calls, [])
        self.press()
        return self.client.calls


class Stage1Send(Base):
    def test_send_needs_confirmation_showing_recipient_and_text(self):
        self.send("به علی بگو دیر می‌رسم")
        for part in ("علی رضایی", str(ALI), "دیر می‌رسم"):
            self.assertIn(part, self.last())
        self.assertEqual(self.client.calls, [])
        data = self.button("✅")
        self.bot.press(1, data)
        self.bot.press(1, data)  # دوبار زدن
        self.assertEqual(self.client.calls, [("send", ALI, "دیر می‌رسم", None, None)])
        self.assertIn("دیر می‌رسم", self.user.recent)  # دستیار به پیام خودش جواب ندهد

    def test_cancel_and_typed_yes_send_nothing(self):
        self.send("به علی بگو سلام")
        self.send("بله")
        self.press("❌")
        self.assertEqual(self.client.calls, [])

    def test_same_name_asks_even_with_exact_match(self):
        self.send("به رضا بگو سلام")
        self.assertIn("کدام", self.last())
        self.press("رضا کریمی")
        self.press()
        self.assertEqual(self.client.calls, [("send", SARA, "سلام", None, None)])

    def test_reply_to_last_in_group(self):
        self.assertEqual(self.done("به گروه کلاس ریپلای بزن: ممنون"), [("send", ROOM, "ممنون", 9, None)])

    def test_buttons_flow(self):
        self.send("/do")
        self.press("ارسال پیام")
        self.send("علی")
        self.send("متن دکمه‌ای")
        self.press()
        self.assertEqual(self.client.calls, [("send", ALI, "متن دکمه‌ای", None, None)])

    def test_name_prefix(self):
        persona.rename(self.conn, "نیلا")
        self.send("نیلا جان، به علی بگو سلام")
        self.assertIn("متن:\nسلام", self.last())


class Stage2ForwardEditDelete(Base):
    def test_forward(self):
        self.send("آخرین پیام علی رو برای کلاس فوروارد کن")
        self.assertIn("کی میای؟", self.last())
        self.press()
        self.assertEqual(self.client.calls, [("forward", ROOM, 3, ALI)])

    def test_edit_and_delete_only_mine(self):
        self.assertEqual(self.done("آخرین پیامم به علی رو ویرایش کن: نمیام"), [("edit", ALI, 2, "نمیام")])
        self.client.calls.clear()
        self.assertEqual(self.done("آخرین پیامم به علی رو پاک کن"), [("delete", ALI, [2], True)])
        with self.assertRaisesRegex(identity.SendRefused, "not_mine"):
            self.user.delete(ALI, 3)

    def test_pick_message_from_list_and_none_found(self):
        self.send("/do")
        self.press("حذف پیام من")
        self.send("علی")
        self.press("دارم میام")
        self.assertIn("دارم میام", self.last())
        self.send("آخرین پیامم به کلاس رو پاک کن")
        self.assertIn("پیدا نشد", self.last())
        self.assertEqual(self.client.calls, [])


class Stage3ReactFile(Base):
    def test_reaction(self):
        self.assertEqual(self.done("به آخرین پیام علی ❤️ بزن"), [("SendReactionRequest",)])

    def test_photo_with_owner_caption(self):
        photo = [NS(file_id="f", file_size=10)]
        self.assertTrue(self.send(kind="photo", photo=photo, caption="بفرست برای علی"))
        self.assertEqual(self.client.calls, [])
        self.press()
        self.assertEqual(self.client.calls, [("file", ALI, "photo.jpg", b"DATA", False, False)])

    def test_sticker_after_request(self):
        self.send("برای علی استیکر بفرست")
        self.send(kind="sticker", sticker=NS(file_id="s", file_size=5, emoji="🙂", is_animated=False, is_video=False))
        self.press()
        self.assertEqual(self.client.calls[0][2:], ("sticker.webp", b"DATA", False, True))

    def test_forwarded_caption_and_library_upload_are_not_taken(self):
        photo = [NS(file_id="f", file_size=10)]
        self.assertFalse(self.send(kind="photo", photo=photo, caption="بفرست برای علی", forward_date=1))
        document = NS(file_id="d", file_size=10, file_name="a.pdf")
        self.assertFalse(self.send(kind="document", document=document, caption="12 جزوه"))

    def test_too_big(self):
        self.send("برای علی فایل بفرست")
        self.send(kind="document", document=NS(file_id="d", file_size=30 * 1024 * 1024, file_name="a"))
        self.assertIn("۲۰", self.last())


class Stage4Unread(Base):
    def test_summary_does_not_mark_read_until_confirmed(self):
        self.send("پیام‌های نخونده‌ام رو خلاصه کن")
        self.assertIn("علی رضایی: 2 نخوانده", self.last())
        self.assertNotIn("Telegram", self.last())
        self.assertEqual(self.client.calls, [])
        self.press("✔️")
        self.assertEqual(self.client.calls, [("read", ALI)])

    def test_mark_read_command(self):
        self.assertEqual(self.done("پیام‌های علی رو خونده کن"), [("read", ALI)])


class Stage5ScheduleRemind(Base):
    def test_when(self):
        for text, expected in (("۲۰ دقیقه دیگه", "01 12:20"), ("نیم ساعت دیگه", "01 12:30"),
                               ("ساعت ۹", "02 09:00"), ("امشب ساعت ۹", "01 21:00"),
                               ("فردا ساعت 8:30 صبح", "02 08:30"), ("2027-01-05 18:30", "05 18:30")):
            self.assertEqual(f"{intents.find_when(text, NOW)[0]:%d %H:%M}", expected, text)
        for text in ("امروز ساعت ۹ صبح", "ساعت ۳۰", "2020-01-01 10:00", "بعداً"):
            self.assertIsNone(intents.find_when(text, NOW)[0], text)

    def test_schedule_uses_telegram_schedule(self):
        calls = self.done("فردا ساعت ۹ به علی بگو صبح بخیر")
        self.assertEqual(calls[0][2], "صبح بخیر")
        self.assertEqual(f"{calls[0][4]:%d %H:%M}", "02 09:00")

    def test_time_inside_message_is_just_text(self):
        self.assertEqual(self.done("به علی بگو ساعت ۵ میام")[0][2:], ("ساعت ۵ میام", None, None))

    def test_scheduled_list_and_cancel(self):
        self.send("پیام‌های زمان‌بندی‌شدهٔ علی")
        self.press("🗑")
        self.assertEqual(self.client.calls, [("DeleteScheduledMessagesRequest",)])

    def test_reminder_survives_and_fires_once(self):
        self.send("۱۰ دقیقه دیگه یادم بنداز دارو بخرم")
        self.assertIn("12:10", self.last())
        due = self.conn.execute("SELECT due,text FROM assistant_reminders").fetchone()
        self.assertEqual(due[1], "دارو بخرم")
        before = len(self.bot.sent)
        self.tick(due[0] - 1)
        subsystem_manager.set_enabled(self.conn, "assistant", False)
        self.tick(due[0])
        self.assertEqual(len(self.bot.sent), before)
        subsystem_manager.set_enabled(self.conn, "assistant", True)
        self.tick(due[0])
        self.tick(due[0])
        self.assertEqual(len(self.bot.sent), before + 1)

    def test_cancel_reminder(self):
        self.send("۱۰ دقیقه دیگه یادم بنداز زنگ بزنم")
        self.press("لغو یادآوری")
        self.tick(NOW.timestamp() + 10**6)
        self.assertNotIn("⏰ یادآوری:", self.last())


class Stage6PinJoinLeave(Base):
    def test_pin_and_unpin(self):
        self.assertEqual(self.done("آخرین پیام کلاس رو پین کن"), [("pin", ROOM, 9)])
        self.client.calls.clear()
        self.assertEqual(self.done("آخرین پیام کلاس رو آنپین کن"), [("unpin", ROOM, 9)])

    def test_join_public_and_invite(self):
        self.send("عضو @darsi شو")
        self.assertIn("کانال درسی", self.last())
        self.press()
        self.assertEqual(self.client.calls, [("JoinChannelRequest",)])
        self.client.calls.clear()
        self.send("عضو https://t.me/+abc123 شو")
        self.assertIn("گروه دعوتی", self.last())
        self.press()
        self.assertEqual(self.client.calls[-1], ("ImportChatInviteRequest",))

    def test_leave_only_rooms(self):
        self.assertEqual(self.done("از گروه کلاس لفت بده"), [("leave", ROOM)])
        with self.assertRaisesRegex(identity.SendRefused, "not_a_group"):
            self.user.leave(ALI)  # delete_dialog روی شخص تاریخچه را پاک می‌کرد


class Security(Base):
    def test_only_owner_own_words(self):
        text = "به علی بگو سلام"
        self.assertFalse(self.send(text, user=2))  # ادمین غیرمالک
        for extra in ({"forward_date": 1}, {"forward_origin": 1}, {"via_bot": NS(id=5)}, {"sender_chat": NS(id=5)}):
            self.assertFalse(self.send(text, **extra), extra)
        self.assertFalse(self.send("جزوه فیزیولوژی"))  # جست‌وجوی کتابخانه دست نمی‌خورد
        self.assertFalse(self.send("به من بگو فیزیولوژی چیه"))
        self.assertFalse(self.send(menu.SEARCH))
        self.send(text)
        self.assertEqual(self.press(user=2), "فقط مالک.")
        subsystem_manager.set_enabled(self.conn, "assistant", False)
        self.assertEqual(self.press(), "دستیار خاموش است.")
        self.assertEqual(self.client.calls, [])

    def test_confirmation_expires(self):
        self.send("به علی بگو سلام")
        with mock.patch("swmc.assistant.actions.time.time", return_value=10**11):
            self.assertIn("منقضی", self.press())
        self.assertEqual(self.client.calls, [])

    def test_login_codes_never_read_or_sent(self):
        self.client.messages[ALI] = [msg(5, "Login code: 12345"), msg(4, "x", origin=777000), msg(1, "سلام")]
        self.assertEqual(self.user.recent_messages(ALI), [(1, "سلام")])
        self.assertEqual(self.user.read("علی")[1], ["2027-01-01 12:00 علی: سلام"])
        self.client.chats[0].unread_count = 3
        self.assertEqual(self.user.unread()[0][3], ["علی: سلام"])
        for number in (4, 5):
            with self.assertRaisesRegex(identity.SendRefused, "login_code"):
                self.user.forward(ALI, number, REZA)
        with self.assertRaisesRegex(identity.SendRefused, "service_chat"):
            self.user.recent_messages(777000)
        self.assertEqual(self.user.find_chats("telegram"), [])
        self.send("به علی بگو کد ورود: 12345")
        self.assertIn("کد ورود دارد", self.last())
        self.assertEqual(self.client.calls, [])

    def test_ai_only_maps_to_fixed_commands(self):
        self.cfg.ai_key, seen = "k", []

        def reply(content):
            def post(request):
                seen.append(request.data.decode())
                return {"choices": [{"message": {"content": content}}]}
            return post

        self.ai = reply('{"action": "send", "to": ["علی", "رضا"], "text": "x"}')
        self.send("/do علی و رضا رو خبر کن")
        self.ai = reply('{"action": "delete_account"}')
        self.send("/do همه چیز را پاک کن")
        self.assertIn("متوجه نشدم", self.last())
        self.ai = reply('{"action": "send", "to": "علی", "text": "دیرتر میام"}')
        self.send("/do علی رو خبر کن دیرتر میام")
        self.assertIn("دیرتر میام", self.last())
        count = len(seen)
        self.send("/do علی رو خبر کن ۱۲۳۴۵")  # عدد بلند به AI نمی‌رود
        self.assertEqual((len(seen), self.client.calls), (count, []))

    def test_flood_wait_blocks_everything(self):
        error = Exception()
        error.seconds = 60
        self.client.error = error
        self.send("به علی بگو سلام")
        self.press()
        self.assertIn("FloodWait", self.last())
        self.client.error = None
        with self.assertRaisesRegex(identity.SendRefused, "flood_wait"):
            self.user.mark_read(ALI)
        self.assertEqual(self.client.calls, [])

    def test_no_mass_sending(self):
        for number in range(actions.LIMIT + 2):
            self.send(f"به علی بگو پیام {number}")
            self.press()
        self.assertEqual(len(self.client.calls), actions.LIMIT)
        self.assertIn("سقف ارسال", self.last())

    def test_same_text_to_many_is_refused(self):
        self.client.chats += [self.client.dialog(n, f"دوست{n}") for n in range(30, 35)]
        for number in range(30, 35):
            self.send(f"به دوست{number} بگو تبلیغ")
            self.press()
        self.assertEqual(len(self.client.calls), actions.SAME_TEXT)


if __name__ == "__main__":
    unittest.main()
