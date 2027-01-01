"""مرحلهٔ ۱: تاریخ شمسی، لقب، ادامهٔ حرف، چند کار و ویس."""
import sys
import threading
import unittest
from datetime import date, timedelta
from types import SimpleNamespace as NS

sys.path.insert(0, "tests")
import fake_telegram  # noqa: E402
import test_actions as base  # noqa: E402

from swmc.assistant import actions, dates, intents  # noqa: E402

NOW, ALI, REZA, SARA, ROOM = base.NOW, base.ALI, base.REZA, base.SARA, base.ROOM


class Dates(unittest.TestCase):
    def test_jalali_both_ways(self):
        self.assertEqual(dates.to_jalali(date(2027, 1, 1)), (1405, 10, 11))
        self.assertEqual(dates.from_jalali(1406, 1, 1), date(2027, 3, 21))
        self.assertIsNone(dates.from_jalali(1405, 12, 30))
        for n in range(0, 2000, 3):
            day = date(2024, 1, 1) + timedelta(days=n)
            self.assertEqual(dates.from_jalali(*dates.to_jalali(day)), day)

    def test_phrases(self):  # NOW جمعه است
        for text, expected in (("شنبهٔ بعد", "2027-01-02 09:00"), ("جمعه ساعت ۱۰", "2027-01-08 10:00"),
                               ("پنج‌شنبه شب ساعت 8", "2027-01-07 20:00"), ("پنج شنبه", "2027-01-07 09:00"),
                               ("۱۵ دی ساعت ۱۴", "2027-01-05 14:00"), ("1405/10/20", "2027-01-10 09:00")):
            self.assertEqual(f"{intents.find_when(text, NOW)[0]:%Y-%m-%d %H:%M}", expected, text)
        self.assertEqual(intents.parse("به علی بگو شنبه میام", NOW)["action"], "send")
        self.assertEqual(intents.parse("شنبه به علی بگو سلام", NOW)["action"], "schedule")


class Understand(base.Base):
    def test_nickname(self):
        self.send("لقب علی رضایی رو بذار استاد فیزیو")
        self.assertIn(str(ALI), self.last())
        self.press()
        self.assertEqual(self.done("به استاد فیزیو بگو سلام")[0][1:3], (ALI, "سلام"))
        self.send("لقب استاد فیزیو رو پاک کن")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM assistant_nicknames").fetchone()[0], 0)

    def test_ambiguous_nickname_target_asks(self):
        self.send("لقب رضا رو بذار داداش")
        self.assertIn("کدام", self.last())

    def test_again_and_him(self):
        self.send("همونو برای سارا هم بفرست")
        self.assertIn("چیزی برای تکرار ندارم", self.last())
        self.done("به علی بگو فردا کلاس نیست")
        self.client.calls.clear()
        self.assertEqual(self.done("همونو برای کریمی هم بفرست")[0][1:3], (SARA, "فردا کلاس نیست"))
        self.client.calls.clear()
        self.assertEqual(self.done("بهش بگو ممنون")[0][1:3], (SARA, "ممنون"))

    def test_plan_one_confirmation_in_order(self):
        self.send("به علی بگو سلام و به کلاس بگو خداحافظ")
        self.assertIn("برنامه (2 کار)", self.last())
        self.assertEqual(self.client.calls, [])
        self.press("✅ تأیید همه")
        self.assertEqual([c[1:3] for c in self.client.calls], [(ALI, "سلام"), (ROOM, "خداحافظ")])

    def test_plan_asks_ambiguous_name_and_can_be_one_message(self):
        self.send("به رضا بگو سلام و به علی هم همینو بگو")
        self.press("رضا کریمی")
        self.assertIn("برنامه", self.last())
        self.press("✉️")
        self.press("رضا کریمی")
        self.press()
        self.assertEqual([c[1:3] for c in self.client.calls], [(SARA, "سلام و به علی هم همینو بگو")])

    def test_plan_stops_at_failure(self):
        self.send("به علی بگو سلام و به کلاس بگو خداحافظ")
        self.client.error = ValueError()
        self.press("✅ تأیید همه")
        self.assertIn("متوقف شد", self.last())

    def test_ai_steps_are_checked(self):
        self.cfg.ai_key = "k"
        content = ['{"steps": [{"action": "send", "to": "علی", "text": "x"}, {"action": "drop_all"}]}']
        self.ai = lambda request: {"choices": [{"message": {"content": content[0]}}]}
        self.send("/do دو تا کار عجیب")
        self.assertIn("متوجه نشدم", self.last())
        content[0] = ('{"steps": [{"action": "send", "to": "علی", "text": "x"},'
                      '{"action": "read", "to": "علی"}]}')
        self.send("/do دو تا کار")
        self.assertIn("برنامه (2 کار)", self.last())
        self.assertEqual(self.client.calls, [])


class Voice(base.Base):
    def setUp(self):
        super().setUp()
        self.heard, self.bot.messages[:] = "به علی بگو دیر میام.", []
        self.cfg.ai_key = "k"
        actions.register(self.bot, fake_telegram.module().types, self.cfg, self.conn, threading.Lock(), self.user,
                         now=lambda: NOW, hear=lambda *a, **k: self.heard)

    def voice(self, user=1, **extra):
        return self.send(kind="voice", user=user, voice=NS(file_id="v", file_size=10, duration=5), **extra)

    def test_owner_voice_is_a_command_but_never_confirms(self):
        self.assertTrue(self.voice())
        self.assertIn("متن:\nدیر میام", self.last())
        self.heard = "بله تأیید"
        self.voice()
        self.assertEqual(self.client.calls, [])

    def test_others_and_forwarded_voice_ignored_and_codes_not_echoed(self):
        self.assertFalse(self.voice(user=2))
        self.assertFalse(self.voice(forward_date=1))
        self.assertEqual(self.bot.sent, [])
        self.heard = "کد ورود من 12345"
        self.voice()
        self.assertNotIn("12345", self.last())


if __name__ == "__main__":
    unittest.main()
