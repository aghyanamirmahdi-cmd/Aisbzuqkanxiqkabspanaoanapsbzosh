import json
import unittest
from types import SimpleNamespace as NS

from swmc import classify, db
from swmc.assistant import replies

BAD = ("فربد گرامی، خوش آمدید. منظورتان از «معرفی» چیست؟ می‌توانم یکی از این‌ها را ادامه دهم: 1) خدمات؛ 2) کتاب‌ها. "
       "کدام را ترجیح می‌دهید؟")


class ToneTest(unittest.TestCase):
    def run_draft(self, *answers, history=()):
        queue, sent = list(answers), []

        def post(request):
            sent.append(json.loads(json.loads(request.data)["messages"][1]["content"]))
            content = json.dumps({"reply": queue.pop(0), "needs_human": False}, ensure_ascii=False)
            return {"choices": [{"message": {"content": content}}]}

        cfg = NS(ai_key="k", ai_model="m", ai_url="http://x")
        return replies.draft(cfg, "۱", history=history, quoted="کدوم؟", post=post), sent

    def test_stiff_reply_is_retried(self):
        text, sent = self.run_draft(BAD, "باشه، کتابخونه‌ست دیگه")
        self.assertEqual((text, len(sent), sent[0]["replying_to"]), ("باشه، کتابخونه‌ست دیگه", 2, "کدوم؟"))

    def test_still_stiff_is_removed(self):
        self.assertEqual(self.run_draft(BAD, BAD)[0], replies.FALLBACK)
        self.assertEqual(self.run_draft(BAD, "فربد گرامی، خوش آمدید. آره هست.")[0], "آره هست.")

    def test_old_stiff_replies_are_not_shown_to_model(self):
        _, sent = self.run_draft("اوکی", history=[{"role": "assistant", "text": BAD}, {"role": "user", "text": "اره"}])
        self.assertEqual(sent[0]["history"], [{"role": "user", "text": "اره"}])

    def test_chat_model_is_separate_from_classifier(self):
        conn = db.connect(":memory:")
        db.migrate(conn)
        self.assertEqual(replies.chat_model(conn, "nano"), "nano")
        with conn:
            conn.execute("INSERT INTO assistant_meta VALUES('model','big')")
        self.assertEqual(replies.chat_model(conn, "nano"), "big")
        self.assertEqual(classify.current_model(conn, "nano"), "nano")
        conn.close()


if __name__ == "__main__":
    unittest.main()
