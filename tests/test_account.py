import types
import unittest

from swmc.assistant import account, identity


class Client:
    def __init__(self, error=None):
        self.sent, self.error, self.connected = [], error, False

    def is_connected(self):
        return self.connected

    async def connect(self):
        self.connected = True

    async def is_user_authorized(self):
        return True

    async def get_dialogs(self):
        pass

    async def send_message(self, chat, text, reply_to=None):
        if self.error:
            raise self.error
        self.sent.append((chat, reply_to))
        return types.SimpleNamespace(id=7)


class AccountTest(unittest.TestCase):
    def make(self, client):
        return account.Account(None, "s", factory=lambda *a: client)

    def test_reply_only_in_supergroup(self):
        client = Client()
        user = self.make(client)
        self.assertEqual(user.send(-1001, "x", 3), 7)
        user.send(-55, "x", 3)
        self.assertEqual(client.sent, [(-1001, 3), (-55, None)])

    def test_flood_wait_is_respected(self):
        error = Exception()
        error.seconds = 60
        client = Client(error)
        user = self.make(client)
        with self.assertRaisesRegex(identity.SendRefused, "flood_wait"):
            user.send(-1001, "x", 1)
        client.error = None
        with self.assertRaisesRegex(identity.SendRefused, "flood_wait"):
            user.send(-1001, "x", 2)
        self.assertEqual(client.sent, [])


if __name__ == "__main__":
    unittest.main()
