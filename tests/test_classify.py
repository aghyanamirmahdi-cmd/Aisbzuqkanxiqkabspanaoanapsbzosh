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
                return lambda request: {"content": [{"type": "thinking"}, {"type": "text", "text": text}]}

            good = '{"folder_id": %d, "reason": "r"}' % heart
            self.assertEqual(classify.ai("k", "m", "t", "f", options, reply(good)), (heart, "r"))
            for bad in ('{"folder_id": 999}', '{"folder_id": null}', "no json"):
                self.assertIsNone(classify.ai("k", "m", "t", "f", options, reply(bad)))
            catalog.move_resource(conn, 1, rid, heart)
            self.assertEqual(conn.execute("SELECT node_id FROM resources").fetchone()[0], heart)
            conn.close()
