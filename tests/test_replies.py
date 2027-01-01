import sys
import threading
import unittest
from types import SimpleNamespace as NS

from swmc import db, subsystem_manager
from swmc.assistant import identity, persona, replies

sys.path.insert(0, "tests")
import fake_telegram  # noqa: E402


class RepliesTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.out = db.connect(":memory:"), []
        db.migrate(self.conn)
        subsystem_manager.set_enabled(self.conn, "assistant", True)
        identity.change(self.conn, 1, -100, identity="bot_account", enabled=True)
        self.bot = fake_telegram.Bot()
        self.bot.get_me = lambda: NS(id=99, username="lib_bot")
        cfg = NS(owner_id=1, admin_ids=frozenset({1}), ai_key="k")
        replies.register(self.bot, fake_telegram.module().types, cfg, self.conn, threading.Lock(),
                         {"bot_account": lambda c, t, r: self.out.append((c, t, r)) or 50},
                         make=lambda *a: "پاسخ")
        self.owner_filter, self.from_owner = self.bot.messages[0][2:]
        self.filter, self.incoming = self.bot.messages[1][2:]

    def tearDown(self):
        self.conn.close()

    def message(self, text, mid=10):
        return NS(text=text, message_id=mid, chat=NS(id=-100, type="supergroup"),
                  from_user=NS(id=2, is_bot=False), reply_to_message=None)

    def test_approval_required_and_sent_once(self):
        self.assertFalse(self.filter(self.message("سلام")))
        m = self.message("@lib_bot سلام")
        self.assertTrue(self.filter(m))
        self.incoming(m)
        self.incoming(m)
        self.assertEqual((self.out, len(self.bot.sent)), ([], 1))
        self.assertEqual(self.bot.press(2, "as:ok:1"), "فقط مالک.")
        self.assertEqual(self.bot.press(1, "as:ok:1"), "ارسال شد.")
        self.bot.press(1, "as:ok:1")
        self.assertEqual(self.out, [(-100, "پاسخ", 10)])

    def test_auto_only_when_enabled_and_safe(self):
        persona.set_auto(self.conn, -100, True)
        self.incoming(self.message("@lib_bot سلام", 1))
        self.incoming(self.message("@lib_bot دوز دارو", 2))
        self.assertEqual(self.out, [(-100, "🤖 پاسخ خودکار:\nپاسخ", 1)])
        self.assertEqual(len(self.bot.sent), 1)  # حساس: برای تأیید

    def test_name_is_remembered_and_owner_always_answered(self):
        identity.change(self.conn, 1, -100, enabled=False)
        owner = self.message("اسمت از این به بعد نیلا", 3)
        owner.from_user.id = 1
        self.assertTrue(self.owner_filter(owner))
        self.from_owner(owner)
        self.assertEqual(persona.name(self.conn), "نیلا")
        ask = self.message("نیلا، سلام", 4)
        self.assertFalse(self.filter(ask))  # گروه غیرفعال برای عضو
        ask.from_user.id = 1
        self.assertTrue(self.owner_filter(ask))
        self.assertIsNone(persona.new_name("اسمت چیه؟"))

    def test_off_means_no_processing_or_sending(self):
        m = self.message("@lib_bot سلام")
        self.incoming(m)
        subsystem_manager.set_enabled(self.conn, "assistant", False)
        self.assertFalse(self.filter(m))
        self.assertEqual(self.bot.press(1, "as:ok:1"), "دستیار خاموش است.")
        self.assertEqual(self.out, [])


if __name__ == "__main__":
    unittest.main()
