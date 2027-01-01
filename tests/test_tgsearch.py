import sys
import threading
import unittest
from types import SimpleNamespace as NS

from swmc import db, subsystem_manager
from swmc.assistant import account, persona, replies, tgsearch

sys.path.insert(0, "tests")
import fake_telegram  # noqa: E402


class SearchTest(unittest.TestCase):
    def test_query(self):
        self.assertEqual(tgsearch.query("نیلا توی تلگرام جزوه فیزیولوژی رو برام سرچ کن", "نیلا"), "جزوه فیزیولوژی")
        self.assertEqual(tgsearch.query("تو تلگرام دنبال آناتومی بگرد"), "آناتومی")
        self.assertEqual(tgsearch.query("چطور تو تلگرام سرچ کنم؟"), "")
        self.assertEqual(tgsearch.query("فیزیولوژی رو سرچ کن"), "")

    def test_owner_request_in_group_goes_to_private_only(self):
        conn = db.connect(":memory:")
        db.migrate(conn)
        subsystem_manager.set_enabled(conn, "assistant", True)
        persona.rename(conn, "نیلا")
        bot, sent = fake_telegram.Bot(), []
        cfg = NS(owner_id=1, admin_ids=frozenset({1}), ai_key="k")
        user = NS(search=lambda words: ([("رفیق", "2027-01-01", "متن خصوصی", "")], [("کانال", "chan")]))
        find = tgsearch.register(bot, cfg, conn, threading.Lock(), user)
        external = replies.register(bot, fake_telegram.module().types, cfg, conn, threading.Lock(),
                                    {"user_account": lambda c, t, r: sent.append((c, t)) or 5},
                                    make=lambda *a, **k: self.fail("AI نباید صدا زده شود"), find=find)
        external(NS(text="نیلا توی تلگرام فیزیو سرچ کن", message_id=7, account_mention=True,
                    chat=NS(id=-100500, type="supergroup"), from_user=NS(id=1, is_bot=False),
                    reply_to_message=None, sender_chat=None, forward_date=None))
        self.assertEqual([chat for chat, *_ in bot.sent], [1])
        self.assertIn("متن خصوصی", bot.sent[0][1])
        self.assertEqual(sent, [(-100500, "🤖 نتیجه رو توی خصوصی ربات فرستادم.")])
        conn.close()

    def test_login_codes_never_returned(self):
        class Message:
            def __init__(self, chat_id):
                self.chat_id, self.id, self.raw_text = chat_id, 3, "کد"
                self.date = __import__("datetime").datetime(2027, 1, 1)

            async def get_chat(self):
                return NS(title="گروه", username=None)

        class Client:
            is_connected = lambda self: True

            async def get_messages(self, entity, search, limit):
                return [Message(777000), Message(-100123)]

        user = account.Account(None, "s", factory=lambda *a: Client())
        found, public = user.search("کد")
        self.assertEqual(found, [("گروه", "2027-01-01", "کد", "https://t.me/c/123/3")])


if __name__ == "__main__":
    unittest.main()
