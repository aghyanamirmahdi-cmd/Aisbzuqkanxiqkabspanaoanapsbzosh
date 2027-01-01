import sys
import threading
import unittest
from types import SimpleNamespace as NS

from swmc import db, subsystem_manager
from swmc.assistant import replies

sys.path.insert(0, "tests")
import fake_telegram  # noqa: E402


class DirectMessageTest(unittest.TestCase):
    def test_owner_direct_others_opt_in_and_approval(self):
        conn, sent = db.connect(":memory:"), []
        db.migrate(conn)
        subsystem_manager.set_enabled(conn, "assistant", True)
        bot = fake_telegram.Bot()
        cfg = NS(owner_id=1, admin_ids=frozenset({1}), ai_key="k")
        external = replies.register(bot, fake_telegram.module().types, cfg, conn, threading.Lock(),
                                    {"user_account": lambda c, t, r: sent.append((c, t)) or 1},
                                    make=lambda *a: "پاسخ")

        def dm(user, mid):
            external(NS(text="سلام", message_id=mid, account_dm=True, chat=NS(id=user, type="private"),
                        from_user=NS(id=user, is_bot=False)))

        dm(1, 5)
        dm(1, 5)
        dm(2, 6)
        self.assertEqual((sent, bot.sent), ([(1, "پاسخ")], []))
        bot.say(1, "/dm on")
        dm(2, 7)
        self.assertEqual(len(sent), 1)
        number = conn.execute("SELECT id FROM assistant_pending WHERE status='pending'").fetchone()[0]
        bot.press(1, f"as:ok:{number}")
        self.assertEqual(sent[-1], (2, "پاسخ"))
        conn.close()


if __name__ == "__main__":
    unittest.main()
