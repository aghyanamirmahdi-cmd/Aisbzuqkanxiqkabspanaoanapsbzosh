import asyncio
import unittest
from types import SimpleNamespace as NS

from swmc import config, tg_user


class FloodWaitError(Exception):
    def __init__(self, seconds):
        self.seconds = seconds


class FakeClient:
    def __init__(self, chat, rights, authorized=True):
        self.chat, self.rights, self.authorized, self.closed = chat, rights, authorized, False

    async def connect(self): pass
    async def disconnect(self): self.closed = True
    async def is_user_authorized(self): return self.authorized
    async def get_me(self): return NS(bot=False)
    async def get_dialogs(self): return []
    async def get_entity(self, chat_id): return self.chat
    async def get_permissions(self, chat, who): return self.rights


GROUP = NS(megagroup=True, broadcast=False, username=None, default_banned_rights=None)
MEMBER = NS(is_banned=False, has_left=False, is_admin=False, post_messages=False)


class AccountTests(unittest.TestCase):
    def test_check_all(self):
        client = FakeClient(GROUP, MEMBER)
        result = asyncio.run(tg_user.check_all(client, {"A": -1001, "B": None}))
        self.assertEqual((result["A"], result["B"]), ("ok", "تنظیم نشده"))
        self.assertTrue(client.closed)

    def test_problems(self):
        public = NS(megagroup=True, broadcast=False, username="x")
        self.assertNotEqual(asyncio.run(tg_user.check_chat(FakeClient(public, MEMBER), 1)), "ok")
        result = asyncio.run(tg_user.check_all(FakeClient(GROUP, MEMBER, False), {}))
        self.assertIn("account", result)
        self.assertNotEqual(result["account"], "ok")

    def test_flood_wait(self):
        waits, calls = [], []

        async def sleep(seconds): waits.append(seconds)

        async def call():
            calls.append(1)
            if len(calls) == 1:
                raise FloodWaitError(5)
            return "done"

        async def too_long(): raise FloodWaitError(9999)

        self.assertEqual(asyncio.run(tg_user.with_flood_wait(call, sleep=sleep)), "done")
        self.assertEqual(waits, [6])
        with self.assertRaises(FloodWaitError):
            asyncio.run(tg_user.with_flood_wait(too_long, sleep=sleep))

    def test_api_config(self):
        env = {"BOT_TOKEN": "1:a", "ADMIN_IDS": "1"}
        with self.assertRaises(config.ConfigError):
            config.load({**env, "API_ID": "5"})
        cfg = config.load({**env, "API_ID": "5", "API_HASH": "a" * 32})
        self.assertNotIn("a" * 32, repr(cfg))
