"""مرحلهٔ ۳: پیگیری، یادآوری تکرارشونده و کارها."""
import json
import sys
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace as NS

sys.path.insert(0, "tests")
import test_actions as base  # noqa: E402

from swmc.assistant import dates, intents  # noqa: E402

NOW, ALI, ROOM = base.NOW, base.ALI, base.ROOM


def note(text, hours, out=False, number=1):
    return NS(id=number, raw_text=text, out=out, action=None, chat_id=1, date=NOW + timedelta(hours=hours),
              sender=NS(first_name="علی"), sender_id=ALI, fwd_from=None)


def show(value):
    return f"{value:%Y-%m-%d %H:%M}"


class Parsing(unittest.TestCase):
    def test_followup_and_deadlines(self):
        found = intents.parse("اگه علی تا شب جواب نداد یادم بنداز", NOW)
        self.assertEqual((found["action"], found["to"], show(found["when"])), ("followup", "علی", "2027-01-01 21:00"))
        for text, expected in (("فردا", "2027-01-02 09:00"), ("۲ ساعت", "2027-01-01 14:00"),
                               ("ساعت ۵", "2027-01-01 17:00"), ("فردا شب", "2027-01-02 21:00")):
            self.assertEqual(show(intents.deadline(text, NOW)), expected, text)
        self.assertIsNone(intents.deadline("ظهر", NOW))

    def test_repeat(self):  # NOW جمعه ۱۱ دی ساعت ۱۲
        for text, spec, first, body in (
                ("هر روز ساعت ۸ یادم بنداز قرص بخورم", "d:1", "2027-01-02 08:00", "قرص بخورم"),
                ("هر شنبه ساعت 10 یادم بنداز گزارش", "d:7", "2027-01-02 10:00", "گزارش"),
                ("هر ۳ ساعت یادم بنداز آب", "h:3", "2027-01-01 15:00", "آب"),
                ("هر ماه ۵م یادم بنداز اجاره", "m:5", "2027-01-25 09:00", "اجاره")):
            found = intents.parse(text, NOW)
            self.assertEqual((found["repeat"], show(found["when"]), found["text"]), (spec, first, body), text)

    def test_monthly_clamps_and_missed_turns_skip(self):
        start = NOW.replace(year=2026, month=9, day=22)  # ۳۱ شهریور
        following = dates.advance("m:31", start, start)
        self.assertEqual(dates.to_jalali(following)[1:], (7, 30))
        self.assertEqual(show(dates.advance("d:1", NOW, NOW + timedelta(days=5, hours=1))), "2027-01-07 12:00")


class Work(base.Base):
    def test_followup_fires_only_without_reply(self):
        self.client.messages[ALI] = [note("میای؟", -1, out=True)]
        self.send("اگه علی تا شب جواب نداد یادم بنداز")
        self.assertIn("یادتان", self.last())
        due = (NOW + timedelta(hours=9)).timestamp()
        before = len(self.bot.sent)
        self.tick(due)
        self.tick(due)
        self.assertEqual(len(self.bot.sent), before + 1)
        self.assertIn("هنوز جواب نداده", self.last())
        self.send("اگه علی تا شب جواب نداد خبرم کن")
        self.client.messages[ALI].insert(0, note("آره", 1, number=2))
        before = len(self.bot.sent)
        self.tick(due)
        self.assertEqual(len(self.bot.sent), before)
        self.assertEqual(self.client.calls, [])

    def test_send_then_follow_up_in_one_sentence(self):
        self.send("به علی بگو میای؟ و اگه تا شب جواب نداد یادم بنداز")
        self.assertIn("برنامه (2 کار)", self.last())
        self.press("✅ تأیید همه")
        self.assertEqual(self.client.calls[0][1:3], (ALI, "میای؟"))
        self.assertEqual(self.conn.execute("SELECT chat_id FROM assistant_followups").fetchall(), [(ALI,)])

    def test_recurring_reminder_moves_and_cancels(self):
        self.send("هر روز ساعت ۸ یادم بنداز قرص")
        due = self.conn.execute("SELECT due FROM assistant_reminders").fetchone()[0]
        self.tick(due)
        row = self.conn.execute("SELECT due,status FROM assistant_reminders").fetchone()
        self.assertEqual(row, (due + 86400, "pending"))
        self.press("لغو یادآوری")
        before = len(self.bot.sent)
        self.tick(due + 10 * 86400)
        self.assertEqual(len(self.bot.sent), before)

    def model(self, request):
        self.asked.append(json.loads(request.data)["messages"][1]["content"])
        items = [{"chat": 0, "who": "me", "text": "فرستادن جزوه", "quote": "جزوه رو فردا می‌فرستم",
                  "due": "2027-01-02 10:00"},
                 {"chat": 0, "who": "me", "text": "پول بده", "quote": "این در چت نیست", "due": None},
                 {"chat": 7, "who": "me", "text": "x", "quote": "جزوه رو", "due": None}]
        return {"choices": [{"message": {"content": json.dumps({"items": items}, ensure_ascii=False)}}]}

    def test_promises_are_proposals_until_owner_saves(self):
        self.cfg.ai_key, self.asked, self.ai = "k", [], self.model
        self.client.chats[0].message = note("باشه", -1)
        self.client.messages[ALI] = [note("جزوه رو فردا می‌فرستم", -2, out=True),
                                     note("کد ورود: 12345", -3, number=2), note("کارت 603799112233", -4, number=3)]
        self.send("قول‌هام رو از چت‌ها دربیار")
        count = lambda: self.conn.execute("SELECT COUNT(*) FROM assistant_tasks").fetchone()[0]
        self.assertEqual((count(), len(self.asked)), (0, 1))
        for hidden in ("12345", "603799112233"):
            self.assertNotIn(hidden, self.asked[0])
        self.assertNotIn("پول بده", " ".join(t for _, t, _ in self.bot.sent))
        data = self.button("➕")
        self.bot.press(1, data)
        self.bot.press(1, data)
        self.assertEqual(count(), 1)
        self.press("⏰")
        self.assertEqual(self.conn.execute("SELECT text FROM assistant_reminders").fetchone()[0], "فرستادن جزوه")
        self.send("کارهام")
        self.assertIn("فرستادن جزوه", self.last())
        self.press("✅ انجام شد")
        self.send("کارهام")
        self.assertIn("کار بازی ندارید", self.last())

    def test_manual_task_and_phrases(self):
        self.send("کار جدید: خرید کتاب")
        self.assertIn("خرید کتاب", self.last())
        for text, action in (("کارهام", "tasks"), ("پیگیری‌ها", "followups"), ("قول‌هام چیه؟", "tasks_scan"),
                             ("قول‌هام تو چت علی", "tasks_scan_chat"),
                             ("کارهامو از چت‌ها دربیار", "tasks_scan")):
            self.assertEqual((intents.parse(text, NOW) or {}).get("action"), action, text)
        self.assertFalse(self.send("کارهام", user=2))


if __name__ == "__main__":
    unittest.main()
