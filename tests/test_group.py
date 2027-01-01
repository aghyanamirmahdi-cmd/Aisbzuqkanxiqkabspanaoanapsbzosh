import asyncio
import json
import sys
import threading
import unittest
from types import SimpleNamespace as NS

from swmc import db, subsystem_manager
from swmc.assistant import account, group, identity, persona, replies

sys.path.insert(0, "tests")
import fake_telegram  # noqa: E402


class GroupTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.out, self.asked, self.seen = db.connect(":memory:"), [], [], []
        db.migrate(self.conn)
        subsystem_manager.set_enabled(self.conn, "assistant", True)
        identity.change(self.conn, 1, -100, identity="bot_account", enabled=True)
        group.set_learning(self.conn, -100, True)
        self.bot = fake_telegram.Bot()
        self.bot.get_me = lambda: NS(id=99, username="lib_bot")
        self.cfg = NS(owner_id=1, admin_ids=frozenset({1}), ai_key="k", ai_model="m", ai_url="http://x")
        self.lock = threading.Lock()
        self.learner = group.register(self.bot, self.cfg, self.conn, self.lock, spawn=lambda job: job(),
                                      post=self.post)
        self.mid = 0

    def tearDown(self):
        self.conn.close()

    def post(self, request):
        self.asked.append(json.loads(request.data)["messages"])
        return {"choices": [{"message": {"content": '{"profile": "خودمانی"}'}}]}

    def say(self, user, text, chat=-100, **extra):
        self.mid += 1
        m = NS(text=text, message_id=self.mid, chat=NS(id=chat, type="supergroup"), reply_to_message=None,
               from_user=NS(id=user, is_bot=False, first_name=f"u{user}"), **extra)
        self.assertFalse(self.learner.watch(m))  # هرگز پیام را مصرف نمی‌کند
        return m

    def count(self):
        return self.conn.execute("SELECT COUNT(*) FROM group_messages").fetchone()[0]

    def test_only_opted_in_groups_and_secrets_removed(self):
        self.say(2, "سلام", chat=-200)
        self.say(2, "/start")
        self.say(2, "فوروارد", forward_date=1)
        self.assertEqual(self.count(), 0)
        self.say(2, "شماره‌ام 09121234567 و @ali")
        self.assertEqual(self.conn.execute("SELECT text FROM group_messages").fetchone()[0], "شماره‌ام [حذف] و [حذف]")
        subsystem_manager.set_enabled(self.conn, "assistant", False)
        self.say(2, "بعد از خاموشی")
        self.assertEqual(self.count(), 1)

    def test_profiles_for_person_group_and_owner(self):
        for i in range(group.FIRST):
            self.say(1, f"چطوری رفیق {i}")
        self.assertEqual(len(self.asked), 3)
        self.assertEqual(group.profile(self.conn, -100, 1), "خودمانی")
        self.assertEqual(group.profile(self.conn, -100, group.GROUP), "خودمانی")
        self.assertEqual(group.profile(self.conn, 0, 1), "خودمانی")
        self.say(1, "یکی دیگر")
        self.assertEqual(len(self.asked), 3)  # تا پیام کافی نیاید دوباره نمی‌پرسد

    def test_assistant_messages_not_learned_as_owner(self):
        m = self.say(1, "این را خود دستیار فرستاده")
        with self.conn:
            self.conn.execute("INSERT INTO assistant_sent VALUES(-100,5,?,0)", (m.message_id,))
        self.assertEqual(group.examples(self.conn, -100, 1, 5), [])

    def test_owner_examples_stay_in_their_group(self):
        group.set_learning(self.conn, -200, True)
        self.say(1, "راز گروه دوم", chat=-200)
        self.say(1, "حرف گروه اول")
        self.assertEqual(group.context(self.conn, -100, 2, owner_id=1)["owner"]["examples"], ["حرف گروه اول"])

    def test_forgetme(self):
        for i in range(group.FIRST):
            self.say(2, f"پیام {i}")
        group.forget_user(self.conn, 2)
        self.say(2, "دوباره")
        self.assertEqual(self.count(), 0)
        self.assertEqual(group.profile(self.conn, -100, 2), "")
        self.assertEqual(group.profile(self.conn, -100, group.GROUP), "")

    def test_reply_uses_context_and_owner_voice_only_for_owner_account(self):
        def make(*args, context=None, **_):
            self.seen.append(context)
            return "باشه"

        senders = {kind: lambda c, t, r: self.out.append(t) or 50 for kind in ("bot_account", "user_account")}
        replies.register(self.bot, fake_telegram.module().types, self.cfg, self.conn, self.lock, senders, make=make)
        incoming = next(h for *_, h in self.bot.messages if h.__name__ == "incoming")
        persona.set_auto(self.conn, -100, True)
        self.say(1, "قربونت")
        self.say(2, "های")
        incoming(self.say(2, "@lib_bot خوبی"))
        self.assertEqual(self.seen[-1]["speaker"]["examples"], ["های"])
        self.assertNotIn("owner", self.seen[-1])
        identity.change(self.conn, 1, -100, identity="user_account")
        incoming(self.say(2, "@lib_bot کجایی"))
        self.assertEqual(self.seen[-1]["owner"]["examples"], ["قربونت"])
        self.assertEqual(self.out, ["باشه", "🤖 پاسخ خودکار:\nباشه"])

    def test_account_only_group(self):
        sent = []

        class Account:
            groups = staticmethod(lambda: [(-100500, "بچه‌های کلاس"), (-100600, "خانواده")])
            send = staticmethod(lambda chat, text, reply: sent.append((chat, text)) or 1)

        bot = fake_telegram.Bot()  # get_chat_member ندارد: یعنی ربات عضو گروه نیست
        learner = group.register(bot, self.cfg, self.conn, self.lock, spawn=lambda job: job(),
                                 post=self.post, account=Account())
        self.assertFalse(learner.wants(-100500))
        bot.say(2, "/account_learn on کلاس")  # غیرمالک
        self.assertEqual(sent, [])
        bot.say(1, "/account_learn on کلاس")
        self.assertTrue(learner.wants(-100500))
        self.assertFalse(learner.wants(-100600))
        self.assertEqual(identity.settings(self.conn, -100500), {"identity": "user_account", "enabled": True})
        self.assertIn("/forgetme", sent[0][1])

        def message(text, mid):
            return NS(text=text, message_id=mid, chat=NS(id=-100500, type="supergroup"), reply_to_message=None,
                      sender_chat=None, from_user=NS(id=2, is_bot=False, first_name="سارا"))

        self.assertFalse(learner.take(message("سلام بچه‌ها", 1)))
        self.assertEqual(self.count(), 1)
        self.assertTrue(learner.take(message("/forgetme", 2)))
        self.assertEqual(self.count(), 0)

    def test_account_listener_records_own_messages_but_never_answers_them(self):
        handlers_, handled, taken = [], [], []

        class Client:
            is_connected = lambda self: True

            def add_event_handler(self, handler, builder):
                handlers_.append(handler)

            async def is_user_authorized(self):
                return True

            async def get_dialogs(self):
                return []

        async def sender():
            return NS(first_name="من", bot=False)

        user = account.Account(None, "s", factory=lambda *a: Client())
        on_message = user.listen(handled.append, events=object(), learner=NS(
            wants=lambda chat: True, take=lambda m: taken.append(m.text) and False))
        for out in (True, False):
            event = NS(raw_text="خوبم", id=1, chat_id=-100500, sender_id=1, mentioned=True, is_private=False,
                       out=out, message=NS(), get_sender=sender)
            asyncio.run_coroutine_threadsafe(on_message(event), user.loop).result(5)
        self.assertEqual((taken, len(handled)), (["خوبم", "خوبم"], 1))

    def test_name_call_is_answered_from_user_account(self):
        sent, clients = [], []

        class Client:
            is_connected = lambda self: True

            def add_event_handler(self, handler, builder):
                clients.append(handler)

            async def is_user_authorized(self):
                return True

            async def get_dialogs(self):
                return []

            async def send_message(self, chat, text, reply_to=None):
                sent.append((chat, text))
                return NS(id=900)

        async def owner():
            return NS(first_name="من", bot=False)

        user = account.Account(None, "s", factory=lambda *a: Client())
        external = replies.register(self.bot, fake_telegram.module().types, self.cfg, self.conn, self.lock,
                                    {"user_account": user.send}, make=lambda *a, **k: "جانم نیلام")
        persona.rename(self.conn, "نیلا")
        identity.change(self.conn, 1, -100500, identity="user_account", enabled=True)
        on_message = user.listen(external, events=object())

        def arrive(text, mid, sender_id, out):
            event = NS(raw_text=text, id=mid, chat_id=-100500, sender_id=sender_id, mentioned=False,
                       is_private=False, out=out, message=NS(), get_sender=owner)
            asyncio.run_coroutine_threadsafe(on_message(event), user.loop).result(5)

        arrive("حرف معمولی", 1, 1, True)
        self.assertEqual(sent, [])
        arrive("نیلا خوبی؟", 2, 1, True)  # مالک از همان اکانت
        self.assertEqual(sent, [(-100500, "🤖 جانم نیلام")])
        arrive("🤖 جانم نیلام", 900, 1, True)  # پاسخ خودش دوباره جواب نمی‌گیرد
        self.assertEqual(len(sent), 1)
        persona.set_auto(self.conn, -100500, True)
        arrive("نیلا کجایی", 3, 2, False)  # عضو دیگر، بدون mention
        self.assertEqual(len(sent), 2)


if __name__ == "__main__":
    unittest.main()
