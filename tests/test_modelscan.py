import json
import sys
import threading
import unittest
from types import SimpleNamespace as NS

from swmc import db
from swmc.assistant import modelscan, replies

sys.path.insert(0, "tests")
import fake_telegram  # noqa: E402


def post(request):
    body = json.loads(request.data)
    if body["model"] == "broken":
        return {}
    good = {"۱": "فیزیولوژی رو می‌گردم", "خیلی رو مخی": "حق داری، کوتاه می‌گم"}
    message = json.loads(body["messages"][1]["content"])["message"]
    text = good.get(message, "۱۱:۴۵") if body["model"] == "smart" else "من می‌توانم کمک کنم"
    return {"choices": [{"message": {"content": json.dumps({"reply": text}, ensure_ascii=False)}}]}


class ScanTest(unittest.TestCase):
    def test_button_flow_picks_best(self):
        conn = db.connect(":memory:")
        db.migrate(conn)
        bot = fake_telegram.Bot()
        cfg = NS(owner_id=1, admin_ids=frozenset({1}), ai_key="k", ai_url="http://x", ai_model="nano")
        modelscan.register(bot, fake_telegram.module().types, cfg, conn, threading.Lock(),
                           spawn=lambda job: job(), post=post,
                           listing=lambda key, url: ["weak", "broken", "smart", "whisper-1"])
        self.assertEqual(bot.press(2, "mb:go"), "فقط مالک.")
        bot.press(1, "mb:ask")
        self.assertIn("3 مدل", bot.sent[-1][1])
        bot.press(1, "mb:go")
        _, text, buttons = bot.sent[-1]
        self.assertEqual([data for _, data in buttons], ["mb:set:smart", "mb:set:weak"])
        self.assertIn("1 مدل جواب", text)
        bot.press(1, "mb:set:smart")
        self.assertEqual(replies.chat_model(conn, "nano"), "smart")
        bot.press(1, "mb:set:default")
        self.assertEqual(replies.chat_model(conn, "nano"), "nano")
        conn.close()


if __name__ == "__main__":
    unittest.main()
