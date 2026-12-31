import json
import os
import tempfile
import unittest

from swmc import catalog, db, events, lexicon, novideo, pdftext


class MessageTests(unittest.TestCase):
    def test_new_and_old_format_parse_the_same(self):
        text, _ = events.compose("📁 پوشه", "swmc-event:v1", '{"target": "u1"}')
        for message in (text, 'swmc-event:v1\n{"target": "u1"}'):
            marker, payload = events.parse(message)
            self.assertEqual((marker, json.loads(payload)["target"]), ("swmc-event:v1", "u1"))
            self.assertTrue(novideo._ours(message, "u1"))
        self.assertIsNone(events.parse("سلام\nخوبی"))


class ReversedPdfTests(unittest.TestCase):
    def test_visual_order_is_detected_and_fixed(self):
        words = "تسا هوزج رد لولس".split()
        self.assertTrue(pdftext.visual_order(words))
        self.assertFalse(pdftext.visual_order("این جزوه در مورد سلول است".split()))
        self.assertEqual(pdftext.fix_line("gate 2 لولس"), "سلول gate 2")

    def test_stored_keywords_are_repaired_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            conn = db.connect(os.path.join(tmp, "k.db"))
            db.migrate(conn)
            rid = catalog.add_resource(conn, 1, catalog.add_folder(conn, 1, "a"), "x", "x.pdf")
            with conn:
                conn.execute("UPDATE resources SET mime_type='application/pdf', keywords=?",
                             ("هوزج یلیمکت_تاکن لولس gate",))
            known = {w for t in lexicon.index(conn) for w in t.split()}
            fix = lambda value: pdftext.repair(value, known)
            self.assertEqual(catalog.repair_keywords_once(conn, fix), 1)
            new = conn.execute("SELECT keywords FROM resources WHERE id=?", (rid,)).fetchone()[0]
            self.assertEqual(new, "جزوه نکات_تکمیلی سلول gate")
            self.assertEqual(catalog.repair_keywords_once(conn, fix), 0)
            conn.close()
