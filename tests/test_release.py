import sys
import unittest
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, patch

from swmc import db, release
from tests import fake_telegram

with patch.dict(sys.modules, {n: MagicMock() for n in ("telebot", "dotenv") if n not in sys.modules}):
    from swmc import main, menu


class ReleaseTests(unittest.TestCase):
    def test_old_user_must_start_after_update(self):
        conn = db.connect(":memory:")
        self.addCleanup(conn.close)
        db.migrate(conn)
        with conn:
            conn.execute("INSERT INTO users(user_id) VALUES(2)")  # کاربر پیش از آپدیت
        cfg = NS(bot_token="x", admin_ids={1}, chats={"ARCHIVE_PRIMARY_CHAT_ID": -1}, payment_note="",
                 ai_key="", ai_model="", free_daily_limit=0)
        fake = fake_telegram.module()
        with patch.object(main, "telebot", fake), patch.object(menu, "telebot", fake):
            bot = main.build_bot(cfg, conn)
            self.assertEqual(bot.say(2, "قلب"), release.NOTICE)
            self.assertEqual(bot.say(2, menu.LIBRARY), release.NOTICE)
            self.assertIn("/start", bot.press(2, "f:0:0"))
            bot.say(2, "/start")
            self.assertNotEqual(bot.say(2, "قلب"), release.NOTICE)
            bot.say(1, "/forceupdate")
            self.assertEqual(bot.say(2, "قلب"), release.NOTICE)
            self.assertFalse(release.stale(conn, 3))  # کاربر تازه
