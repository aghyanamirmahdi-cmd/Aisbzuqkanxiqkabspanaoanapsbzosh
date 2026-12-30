import sys
import unittest
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, patch

with patch.dict(sys.modules, {} if "telebot" in sys.modules else {"telebot": MagicMock()}):
    from swmc import config, login

from tests import fake_telegram

ENV = {"BOT_TOKEN": "123456:" + "a" * 35, "ADMIN_IDS": "1", "API_ID": "5", "API_HASH": "0f" * 16,
       "ARCHIVE_PHONE": "+989120000000", "ARCHIVE_2FA_PASSWORD": "secret-pass"}


class SessionPasswordNeededError(Exception):
    pass


class PhoneCodeInvalidError(Exception):
    pass


class Client:
    session = NS(save=lambda: "1SESSIONSTRING")

    def __init__(self):
        self.password = None

    async def connect(self):
        pass

    async def disconnect(self):
        pass

    async def send_code_request(self, phone):
        return NS(phone_code_hash="h")

    async def sign_in(self, phone=None, code=None, phone_code_hash=None, password=None):
        if password:
            self.password = password
        elif code != "12345":
            raise PhoneCodeInvalidError()
        else:
            raise SessionPasswordNeededError()


class LoginTests(unittest.TestCase):
    def setUp(self):
        fake = fake_telegram.module()
        self.client, self.bot = Client(), fake_telegram.Bot()
        cfg = config.load(ENV)
        self.flow = login.Login(cfg, lambda _: self.client)
        self.addCleanup(self.flow.close)
        login.register(self.bot, fake, cfg, None, self.flow)

    def type(self, digits):
        for key in [*digits, "ok"]:
            note = self.bot.press(1, f"lg:{key}")
        return note

    def test_wrong_code_then_success_with_password(self):
        self.bot.say(1, "/login")
        self.assertIn("اشتباه", self.type("999"))
        self.assertIsNone(self.type("12345"))
        self.assertEqual(self.client.password, "secret-pass")
        self.assertIn("1SESSIONSTRING", self.bot.sent[-1][1])
        self.bot.press(1, "lg:del")
        self.assertTrue(self.bot.deleted)
        self.assertIsNone(self.flow.client)

    def test_strangers_get_nothing(self):
        self.assertIsNone(self.bot.say(2, "/login"))
        self.assertEqual(self.bot.press(2, "lg:1"), "فقط مدیر.")
        self.assertIsNone(self.flow.client)


if __name__ == "__main__":
    unittest.main()
