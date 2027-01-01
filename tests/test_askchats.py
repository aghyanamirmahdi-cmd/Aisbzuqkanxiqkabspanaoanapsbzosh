import datetime
import sys
import threading
import unittest
from types import SimpleNamespace as NS

from swmc import db, subsystem_manager
from swmc.assistant import account, askchats

sys.path.insert(0, "tests")
import fake_telegram  # noqa: E402


class Client:
    def is_connected(self):
        return True

    async def get_dialogs(self):
        return [NS(id=777000, name="Telegram", entity=0), NS(id=5, name="علی", entity=5)]

    async def get_messages(self, entity, limit):
        return [NS(raw_text="فردا میام", out=False, sender=None, date=datetime.datetime(2027, 1, 1))]


class AskChatsTest(unittest.TestCase):
    def test_service_chat_hidden_and_numbers_redacted(self):
        user = account.Account(None, "s", factory=lambda *a: Client())
        self.assertEqual(user.dialogs(), ["علی"])
        self.assertIsNone(user.read("Telegram")[1])
        self.assertIn("فردا میام", user.read("عل")[1][0])
        self.assertEqual(askchats.DIGITS.sub("x", "کد 12345 و 6037-9912"), "کد x و x")

    def test_only_owner_in_private(self):
        conn = db.connect(":memory:")
        db.migrate(conn)
        subsystem_manager.set_enabled(conn, "assistant", True)
        bot = fake_telegram.Bot()
        askchats.register(bot, NS(owner_id=1, admin_ids=frozenset({1, 2}), ai_key="k"), conn, threading.Lock(),
                          NS(read=lambda name: ([name], ["x"])), make=lambda *a: "فردا")
        bot.say(2, "/ask علی | کی میاد")
        self.assertEqual(bot.sent, [])
        bot.say(1, "/ask علی | کی میاد")
        self.assertEqual(bot.sent[-1][1], "فردا")
        group = NS(chat=NS(type="supergroup"), from_user=NS(id=1))
        self.assertFalse(bot.messages[0][2](group))
        conn.close()


if __name__ == "__main__":
    unittest.main()
