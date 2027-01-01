import threading
import types
import unittest

from swmc import db, subsystem_manager
from swmc.assistant import handlers, identity


class IdentityTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.lock, self.sent = db.connect(":memory:"), threading.Lock(), []
        db.migrate(self.conn)
        subsystem_manager.set_enabled(self.conn, "assistant", True)
        identity.change(self.conn, 1, -5, enabled=True)
        self.senders = {name: (lambda c, t, r, name=name: self.sent.append(name) or len(self.sent))
                        for name in ("user_account", "bot_account")}

    def tearDown(self):
        self.conn.close()

    def send(self, reply_to, senders=None):
        return identity.send(self.conn, self.lock, self.senders if senders is None else senders,
                             -5, reply_to, "x")

    def refused(self, reason, reply_to, senders=None):
        with self.assertRaisesRegex(identity.SendRefused, reason):
            self.send(reply_to, senders)

    def test_only_selected_identity_once(self):
        self.send(1)
        identity.change(self.conn, 1, -5, identity="bot_account")
        self.send(2)
        self.refused("duplicate", 2)
        self.assertEqual(self.sent, ["user_account", "bot_account"])
        self.assertTrue(identity.own_message(self.conn, -5, 1))

    def test_no_fallback_manual_or_off(self):
        self.refused("unavailable", 1, {"bot_account": self.senders["bot_account"]})
        identity.change(self.conn, 1, -5, identity="manual")
        self.refused("manual", 2)
        subsystem_manager.set_enabled(self.conn, "assistant", False)
        self.refused("off", 3)
        self.assertEqual(self.sent, [])

    def test_telegram_error_is_reported_not_retried(self):
        def boom(*a):
            raise RuntimeError
        self.refused("error:RuntimeError", 1, {"user_account": boom})
        self.refused("duplicate", 1)

    def test_owner_check(self):
        cfg = types.SimpleNamespace(owner_id=1, admin_ids=frozenset({1, 2}))
        msg = lambda user=1, **extra: types.SimpleNamespace(from_user=types.SimpleNamespace(id=user), **extra)
        self.assertTrue(handlers.genuine_owner(cfg, msg()))
        for bad in (msg(2), msg(sender_chat=object()), msg(forward_date=1), msg(forward_origin=object())):
            self.assertFalse(handlers.genuine_owner(cfg, bad))


if __name__ == "__main__":
    unittest.main()
