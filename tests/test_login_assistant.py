import sys
import unittest
from types import SimpleNamespace as NS

from swmc import login

sys.path.insert(0, "tests")
import fake_telegram  # noqa: E402


class LoginAssistantTest(unittest.TestCase):
    def build(self, existing):
        bot = fake_telegram.Bot()
        fake = NS(lock=__import__("threading").Lock(), client=None, start=lambda: None)
        cfg = NS(admin_ids=frozenset({1, 2}), session_string="archive", api_id=1, phone="+1")
        login.register(bot, fake_telegram.module(), cfg, login=fake, command="login_assistant", prefix="la:",
                       variable="ASSISTANT_SESSION_STRING", allowed=lambda u: u == 1, existing=existing)
        return bot

    def test_owner_only_and_independent_of_archive_session(self):
        bot = self.build(False)
        bot.say(2, "/login_assistant")
        self.assertEqual(bot.sent, [])
        bot.say(1, "/login_assistant")
        self.assertIn("کدی که تلگرام", bot.sent[-1][1])
        self.assertEqual(bot.press(2, "la:1"), "فقط مدیر.")

    def test_refused_when_already_set(self):
        bot = self.build(True)
        bot.say(1, "/login_assistant")
        self.assertIn("ASSISTANT_SESSION_STRING", bot.sent[-1][1])


if __name__ == "__main__":
    unittest.main()
