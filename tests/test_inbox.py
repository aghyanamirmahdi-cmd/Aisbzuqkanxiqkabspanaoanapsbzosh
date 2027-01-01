"""مرحلهٔ ۲: صندوق پیام."""
import asyncio
import sys
import threading
import unittest
from datetime import timedelta
from types import SimpleNamespace as NS

sys.path.insert(0, "tests")
import test_actions as base  # noqa: E402

from swmc import subsystem_manager  # noqa: E402
from swmc.assistant import inbox, intents  # noqa: E402

NOW, ALI, REZA, ROOM, NEWS = base.NOW, base.ALI, base.REZA, base.ROOM, base.NEWS


def old(number, text, hours, name="علی", sender=ALI, out=False):
    return NS(id=number, raw_text=text, out=out, action=None, chat_id=1, date=NOW - timedelta(hours=hours),
              sender=NS(first_name=name), sender_id=sender, fwd_from=None)


class Inbox(base.Base):
    def test_phrases(self):
        for text, action in (("کی منتظر جوابمه؟", "inbox"), ("گزارش روزانه", "inbox"),
                             ("هر روز ساعت ۸ گزارش بده", "report_on"), ("گزارش روزانه رو خاموش کن", "report_off"),
                             ("علی درباره امتحان چی گفت؟", "said"), ("خلاصه گروه کلاس از دیروز", "digest"),
                             ("کانال اخبار رو خلاصه کن", "digest"), ("اگه کسی نوشت «امتحان» خبرم کن", "watch_word"),
                             ("وقتی علی پیام داد خبرم کن", "watch_person")):
            self.assertEqual((intents.parse(text, NOW) or {}).get("action"), action, text)
            self.assertTrue(intents.triggered(text) or intents.parse(text, NOW), text)
        self.assertEqual(intents.parse("به علی بگو رضا درباره امتحان چی گفت؟", NOW)["action"], "send")

    def test_who_waits_urgent_first_and_daily_once(self):
        self.client.chats[0].message = old(1, "سلام خوبی", 30)
        self.client.chats[1].message = old(2, "امروز فوری زنگ بزن", 1)
        self.client.chats[2].message = old(3, "مرسی", 1, out=True)
        self.client.chats[5].message = old(4, "Login code: 12345", 1)
        self.send("کی منتظر جوابمه؟")
        text = self.last()
        self.assertLess(text.index("رضا"), text.index("علی رضایی"))
        self.assertNotIn("مرسی", text)
        self.assertNotIn("12345", text)
        self.send("هر روز ساعت 13 گزارش بده")
        before = len(self.bot.sent)
        self.tick()  # ۱۲:۰۰
        self.assertEqual(len(self.bot.sent), before)
        self.send("هر روز ساعت 11 گزارش بده")  # گذشته: از فردا
        before = len(self.bot.sent)
        self.tick()
        self.assertEqual(len(self.bot.sent), before)
        self.conn.execute("UPDATE assistant_meta SET value='' WHERE key='report_day'")
        self.tick()
        self.tick()
        self.assertEqual(len(self.bot.sent), before + 1)
        self.assertEqual(self.client.calls, [])

    def model(self, request):
        self.asked.append(request.data.decode())
        return {"choices": [{"message": {"content": '{"reply": "گفت شنبه است"}'}}]}

    def test_said_and_digest_use_only_the_range_and_redact(self):
        self.cfg.ai_key, self.asked, self.ai = "k", [], self.model
        self.client.messages[ALI] = [old(3, "امتحان شنبه است، کارت 603799112233", 2),
                                     old(2, "Login code: 12345", 3), old(1, "چیز قدیمی", 24 * 200)]
        self.send("علی درباره امتحان چی گفت؟")
        self.assertIn("گفت شنبه است", self.last())
        for hidden in ("603799112233", "12345", "چیز قدیمی"):
            self.assertNotIn(hidden, self.asked[-1])
        self.client.messages[ROOM] = [old(5, "تازه", 1), old(4, "سه روز پیش", 72)]
        self.send("خلاصه گروه کلاس از دیروز")
        self.assertIn("1 پیام", self.last())
        self.assertNotIn("سه روز پیش", self.asked[-1])

    def test_without_ai_shows_the_messages(self):
        self.client.messages[ROOM] = [old(6, "امتحان شنبه است", 1), old(5, "امتحان لغو نیست", 2, "رضا", REZA)]
        self.send("توی گروه کلاس علی درباره امتحان چی گفت؟")
        self.assertIn("امتحان شنبه است", self.last())

    def test_watch_and_unwatch(self):
        self.send("اگه کسی نوشت امتحان خبرم کن")
        self.send("وقتی رضا کریمی پیام داد خبرم کن")
        watch = inbox.watcher(self.bot, self.cfg, self.conn, threading.Lock())
        self.assertEqual(len(watch.match(ROOM, ALI, "امتحانه فردا")), 1)
        self.assertEqual(len(watch.match(ROOM, base.SARA, "سلام")), 1)
        self.assertEqual(watch.match(ROOM, ALI, "سلام"), [])
        before = len(self.bot.sent)
        for _ in range(3):  # تکرار پشت‌سرهم یک هشدار
            watch.alert(watch.match(ROOM, ALI, "امتحان"), ROOM, "کلاس", "علی", "امتحان")
        self.assertEqual(len(self.bot.sent), before + 1)
        subsystem_manager.set_enabled(self.conn, "assistant", False)
        self.assertEqual(watch.match(ROOM, ALI, "امتحان"), [])
        subsystem_manager.set_enabled(self.conn, "assistant", True)
        self.send("هشدار امتحان رو خاموش کن")
        self.assertEqual(watch.match(ROOM, ALI, "امتحان"), [])

    def test_listener_alerts_but_not_for_codes_bots_or_own(self):
        seen = []
        watcher = NS(match=lambda *a: [(1, "x")], alert=lambda *a: seen.append(a[-1]))
        handler = self.user.listen(lambda m: None, events=object(), watcher=watcher)

        def event(text, out=False, bot=False):
            async def sender():
                return NS(first_name="علی", bot=bot, is_self=False, support=False)

            async def chat():
                return NS(title=None, first_name="علی")

            return NS(raw_text=text, out=out, is_private=True, chat_id=ALI, sender_id=ALI, id=1, mentioned=False,
                      is_reply=False, get_sender=sender, get_chat=chat,
                      message=NS(raw_text=text, chat_id=ALI, fwd_from=None, sticker=None))

        for item in (event("سلام"), event("Login code: 12345"), event("خودم", out=True), event("ربات", bot=True)):
            asyncio.run_coroutine_threadsafe(handler(item), self.user.loop).result(5)
        self.assertEqual(seen, ["سلام"])


if __name__ == "__main__":
    unittest.main()
