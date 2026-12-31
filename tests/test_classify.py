import os
import tempfile
import unittest

from swmc import catalog, classify, db


class ClassifyTests(unittest.TestCase):
    def test_local_ai_validation_and_move(self):
        with tempfile.TemporaryDirectory() as tmp:
            conn = db.connect(os.path.join(tmp, "k.db"))
            db.migrate(conn)
            inbox = catalog.add_folder(conn, 1, "ورودی")
            heart = catalog.add_folder(conn, 1, "قلب")
            rid = catalog.add_resource(conn, 1, inbox, "فیزیولوژی قلب", "x.pdf")
            self.assertEqual(classify.local(conn, rid), [heart])
            options = classify.folders(conn)

            def reply(text):
                return lambda request: {"choices": [{"message": {"content": text}}]}

            good = '{"folder_id": %d, "reason": "r"}' % heart
            self.assertEqual(classify.ai("k", "m", "t", "f", options, reply(good)), (heart, "r"))
            for bad in ('{"folder_id": 999}', '{"folder_id": null}', "no json"):
                self.assertIsNone(classify.ai("k", "m", "t", "f", options, reply(bad)))
            seen = []

            def capture(request):
                seen.append(request)
                return reply('{"subject": "قلب", "system": "x"}')(request)

            self.assertEqual(classify.ai_analyze("k", "m", "t", "f", "c", {"قلب"}, set(), post=capture),
                             {"subject": "قلب", "system": "", "type": "", "topic": "", "title_ok": True})
            self.assertEqual(seen[0].full_url, "https://api.gapgpt.ir/v1/chat/completions")
            self.assertEqual(seen[0].get_header("Authorization"), "Bearer k")
            for bad in ('{"subject": "x"}', '{"subject": ["قلب"]}', "[]"):
                with self.subTest(bad):
                    try:
                        self.assertIsNone(classify.ai_analyze("k", "m", "t", "f", "c", {"قلب"}, set(),
                                                              post=reply(bad)))
                    except ValueError:
                        self.assertEqual(bad, "[]")
            catalog.move_resource(conn, 1, rid, heart)
            self.assertEqual(conn.execute("SELECT node_id FROM resources").fetchone()[0], heart)
            conn.close()

    def test_model_list_and_model_check(self):
        listed = classify.list_report("k", word="qwen", post=lambda r: {"data": [{"id": "gpt"}, {"id": "Qwen-1"}]})
        self.assertIn("Qwen-1", listed[0])
        self.assertNotIn("\ngpt", listed[0])

        def answer(request):
            return {"choices": [{"message": {"content": '{"subject": "فیزیولوژی", "system": "کلیه"}'}}]}

        report = classify.test_report("k", "m", {"فیزیولوژی"}, {"کلیه"}, post=answer)
        self.assertIn("2 از 3", report)

        def broken(request):
            raise OSError("x")

        self.assertIn("❌", classify.list_report("k", post=broken)[0])
        self.assertIn("❌", classify.test_report("k", "m", set(), set(), post=broken))
