import unittest
from importlib import metadata
from types import SimpleNamespace as NS

from swmc import doctor


class DoctorTests(unittest.TestCase):
    def test_reports_old_missing_and_hides_token(self):
        def version(name):
            if name == "telethon":
                raise metadata.PackageNotFoundError(name)
            return "4.22.0" if name == "pyTelegramBotAPI" else "99.0"

        self.assertEqual([text for ok, text in doctor.packages(version) if not ok],
                         ["pyTelegramBotAPI 4.22.0 (قدیمی است)", "telethon نصب نیست"])

        class Bad:
            def get_me(self):
                raise RuntimeError("https://api.telegram.org/bot123:SECRET/getMe")

        self.assertNotIn("SECRET", str(doctor.bot_checks(Bad(), {})))

    def test_bot_membership(self):
        bot = NS(get_me=lambda: NS(id=1, username="x"),
                 get_chat_member=lambda chat, me: NS(status="left" if chat == -2 else "administrator"))
        result = doctor.bot_checks(bot, {"ARCHIVE_PRIMARY_CHAT_ID": -1, "ARCHIVE_BACKUP_CHAT_ID": -2})
        self.assertEqual([ok for ok, _ in result], [True, True, False])
