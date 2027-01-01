"""صرفه‌جویی AI: مسدودها و سقف‌ها فقط ذخیره می‌شوند؛ مالک محدود نمی‌شود."""
import sys
import unittest

sys.path.insert(0, "tests")
import test_actions as base  # noqa: E402
import test_control  # noqa: E402

from swmc.assistant import control, identity, intents, memory, quota, replies  # noqa: E402


class QuotaTest(test_control.ControlTest):
    def setUp(self):
        super().setUp()
        identity.change(self.conn, 1, base.ROOM, identity="user_account", enabled=True)
        self.conn.execute("INSERT OR IGNORE INTO assistant_auto VALUES(?)", (base.ROOM,))

    def history(self, chat=base.ROOM):
        return " ".join(h["text"] for h in memory.history(self.conn, chat))

    def test_phrases(self):
        for text, action in (("جواب علی رو نده", "dm_stop"), ("دیگه جواب علی رو نده", "dm_stop"),
                             ("جواب هیچکس رو نده", "stop_all")):
            self.assertEqual(intents.parse(text, base.NOW)["action"], action, text)
            self.assertTrue(intents.triggered(text), text)

    def test_blocked_person_is_stored_without_ai_in_group_and_dm(self):
        control.apply(self.conn, 1, {"action": "dm_stop", "to_chat": {"id": base.ALI, "name": "علی"}})
        self.assertFalse(self.incoming(base.ALI, "نیلا سوال گروهی"))
        self.assertFalse(self.incoming(base.ALI, "سوال خصوصی", base.ALI))
        self.assertEqual(quota.used(self.conn), 0)
        self.assertIn("سوال گروهی", self.history())
        self.assertIn("سوال خصوصی", self.history(replies.DM + base.ALI))
        control.dm_off(self.conn)  # /dm off مسدودها را باز نمی‌کند
        self.assertTrue(control.blocked(self.conn, base.ALI))

    def test_daily_limit_and_repeats_skip_others_only(self):
        self.assertTrue(self.incoming(base.ALI, "نیلا امتحان کی برگزار میشه"))
        self.assertFalse(self.incoming(base.ALI, "نیلا امتحان کی برگزار میشه"))  # تکراری
        quota.set_limit(self.conn, 1)
        self.assertFalse(self.incoming(base.REZA, "نیلا یه سوال دیگه"))
        self.assertIn("یه سوال دیگه", self.history())
        self.assertTrue(self.incoming(1, "نیلا خوبی"))  # مالک
        self.assertEqual(quota.used(self.conn), 1)


for _name in [n for n in vars(test_control.ControlTest) if n.startswith("test_")]:
    setattr(QuotaTest, _name, None)


if __name__ == "__main__":
    unittest.main()
