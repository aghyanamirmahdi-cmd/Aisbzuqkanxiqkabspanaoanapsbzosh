"""تنظیم پاسخ‌دهی با حرف مالک، و اثر واقعی آن روی پیام‌های رسیده به اکانت."""
import sys
import threading
import unittest
from types import SimpleNamespace as NS

sys.path.insert(0, "tests")
import test_actions as base  # noqa: E402
import fake_telegram  # noqa: E402

from swmc import subsystem_manager  # noqa: E402
from swmc.assistant import control, identity, intents, persona, replies  # noqa: E402


class ControlTest(base.Base):
    def setUp(self):
        super().setUp()
        self.out, self.answer = [], "باشه"

        async def participants(peer, search, limit):
            people = [NS(id=base.ALI, first_name="علی", last_name="رضایی"), NS(id=base.REZA, first_name="رضا", last_name=None)]
            return [u for u in people if search in u.first_name]

        self.client.get_participants = participants
        self.external = replies.register(
            self.bot, fake_telegram.module().types, self.cfg, self.conn, threading.Lock(),
            {"user_account": lambda c, t, r: self.out.append((c, t)) or 500 + len(self.out)},
            make=lambda *a, **k: self.answer)
        self.cfg.ai_key = "k"
        persona.rename(self.conn, "نیلا")
        self.number = 0

    def incoming(self, sender, text="نیلا سلام", chat=base.ROOM):
        self.number += 1
        private = chat > 0
        m = NS(text=text, message_id=self.number, chat=NS(id=chat, type="private" if private else "supergroup"),
               from_user=NS(id=sender, is_bot=False, first_name="x"), reply_to_message=None,
               account_mention=True, account_dm=private, forward_date=None, sender_chat=None)
        before = len(self.out)
        self.external(m)
        return len(self.out) > before

    def test_parse(self):
        cases = {
            "توی گروه جواب اعضارو بده": ("group_on", None, None),
            "توی گروه کلاس جواب اعضا رو بده": ("group_on", "کلاس", None),
            "توی گروه کلاس فقط به علی جواب بده": ("group_only", "کلاس", "علی"),
            "توی گروه کلاس دیگه جواب نده": ("group_off", "کلاس", None),
            "فقط به علی جواب بده": ("dm_only", "علی", None),
            "به علی دیگه جواب نده": ("dm_stop", "علی", None),
            "به گروه کلاس جواب بده": ("group_on", "کلاس", None),
            "به هیچ‌کس جواب نده": ("stop_all", None, None),
        }
        for text, (action, to, who) in cases.items():
            found = intents.parse(text, base.NOW)
            self.assertEqual((found["action"], found.get("to"), found.get("who")), (action, to, who), text)
            self.assertTrue(intents.triggered(text), text)
        self.assertEqual(intents.parse("به علی جواب بده: میام", base.NOW)["action"], "reply")

    def test_group_needs_confirmation_then_really_answers(self):
        self.assertFalse(self.incoming(base.ALI))
        self.send("توی گروه جواب اعضارو بده")
        self.send("کلاس")
        self.assertIn("⚠️", self.last())
        self.assertFalse(self.incoming(base.ALI))
        self.press()
        self.assertTrue(self.incoming(base.ALI))
        self.assertTrue(self.incoming(base.REZA))

    def test_only_one_member_then_also_then_off(self):
        self.send("توی گروه کلاس فقط به علی جواب بده")
        self.press()
        self.assertTrue(self.incoming(base.ALI))
        self.assertFalse(self.incoming(base.REZA))
        self.send("توی گروه کلاس به رضا هم جواب بده")
        self.press()
        self.assertTrue(self.incoming(base.REZA))
        self.send("توی گروه کلاس جواب نده")  # خاموش کردن تأیید نمی‌خواهد
        self.assertFalse(self.incoming(base.ALI))

    def test_approval_mode_and_sensitive(self):
        self.send("توی گروه کلاس جواب اعضا رو بده با تأیید من")
        self.press()
        self.assertFalse(self.incoming(base.ALI))
        self.assertIn("پیش‌نویس", self.last())
        self.send("توی گروه کلاس جواب اعضا رو بده")
        self.press()
        self.assertFalse(self.incoming(base.ALI, "نیلا رمز کارت چیه"))

    def test_private_only_one_person(self):
        self.send("فقط به علی جواب بده")
        self.press()
        self.assertTrue(self.incoming(base.ALI, "سلام", base.ALI))
        self.assertFalse(self.incoming(base.REZA, "سلام", base.REZA))
        self.answer = replies.Unsure("شاید")
        self.assertFalse(self.incoming(base.ALI, "فردا هستی؟", base.ALI))
        self.answer = "باشه"
        self.send("به علی جواب نده")
        self.assertEqual(control.dm_mode(self.conn, base.ALI), "off")
        self.assertFalse(self.incoming(base.ALI, "سلام", base.ALI))

    def test_stop_all_status_power_and_dm_off(self):
        self.send("توی گروه کلاس جواب بده")
        self.press()
        self.send("به علی جواب بده")
        self.press()
        self.send("وضعیت جواب‌ها")
        self.assertIn("کلاس فیزیو", self.last())
        self.assertIn("علی رضایی", self.last())
        self.bot.say(1, "/dm off")
        self.assertEqual(control.dm_mode(self.conn, base.ALI), "")
        self.send("به هیچ‌کس جواب نده")
        self.assertFalse(identity.settings(self.conn, base.ROOM)["enabled"])
        self.send("دستیار رو خاموش کن")
        self.assertFalse(subsystem_manager.enabled(self.conn, "assistant"))
        self.send("به علی بگو سلام")
        self.assertIn("خاموش است", self.last())
        self.send("دستیار رو روشن کن")
        self.assertTrue(subsystem_manager.enabled(self.conn, "assistant"))

    def test_others_cannot_change_settings(self):
        self.assertFalse(self.send("توی گروه کلاس جواب بده", user=2))
        self.assertFalse(self.send("توی گروه کلاس جواب بده", forward_date=1))
        self.incoming(base.REZA, "نیلا توی گروه کلاس جواب اعضا رو بده")
        self.assertFalse(identity.settings(self.conn, base.ROOM)["enabled"])


if __name__ == "__main__":
    unittest.main()
