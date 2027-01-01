import sys
import threading
import unittest
from types import SimpleNamespace as NS
from unittest import mock

sys.path.insert(0, "tests")
import fake_telegram  # noqa: E402

sys.modules.setdefault("telebot", fake_telegram.module())

from swmc import db, menu, subsystem_manager  # noqa: E402


class LibraryOffTest(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect(":memory:")
        db.migrate(self.conn)
        self.addCleanup(self.conn.close)
        subsystem_manager.set_enabled(self.conn, "library", False)
        self.bot = fake_telegram.Bot()
        cfg = NS(owner_id=1, admin_ids=frozenset({1, 2}))
        subsystem_manager.register(self.bot, fake_telegram.module().types, cfg, self.conn, threading.Lock())

    def test_silent_except_owner_start(self):
        for user, text in ((1, "جزوه"), (2, "/start"), (2, "سلام"), (1, "/health")):
            self.bot.say(user, text)
        self.assertEqual(self.bot.sent, [])
        self.bot.say(1, "/start")
        self.assertEqual(list(self.bot.sent[0][2]), [menu.ASSISTANT])

    def test_old_button_does_nothing(self):
        self.assertIsNone(self.bot.press(2, "f:0:0"))
        self.assertEqual(self.bot.sent, [])

    def test_startup_leaves_library_data_alone(self):
        from swmc import main

        with mock.patch.object(main.novideo, "hide") as hide:
            main.maintain_library(self.conn)
            hide.assert_not_called()
            subsystem_manager.set_enabled(self.conn, "library", True)
            main.maintain_library(self.conn)
            hide.assert_called_once()


if __name__ == "__main__":
    unittest.main()
