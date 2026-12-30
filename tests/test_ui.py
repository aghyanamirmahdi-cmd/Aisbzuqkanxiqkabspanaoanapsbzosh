import os
import tempfile
import unittest

from swmc import catalog, db, ingest, ui


class UiTests(unittest.TestCase):
    def test_button_colors(self):
        cases = [("📁 قلب", "f:1:0", "primary"), ("⭐ جزوه", "r:1", "success"), ("📄 جزوه", "r:1", None),
                 ("✅ 📕 PDF", "k:", "success"), ("📢 انتشار", "p:1:published", "success"),
                 ("⛔ پس گرفتن", "p:1:withdrawn", "danger"), ("⭐ ویژه شود", "g:1:1", None),
                 ("⬅️ بازگشت", "f:0:0", None)]
        for text, data, color in cases:
            self.assertEqual(ui.style(text, data), color, text)

    def test_publish_then_deliver_with_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            conn = db.connect(os.path.join(tmp, "u.db"))
            db.migrate(conn)
            node = catalog.add_folder(conn, 1, "آناتومی")
            rid = ingest.ingest(conn, 1, node, "جزوه", "a.pdf", "application/pdf", 3, "k", -1001, lambda m: 5)
            sent = []
            copy = lambda chat, mid, title: sent.append((chat, mid, title))
            self.assertFalse(ui.deliver(conn, rid, copy))
            ui.admin_action(conn, 1, f"s:{rid}:open_license")
            self.assertIn("⚠️", ui.admin_action(conn, 1, f"p:{rid}:published")[0])  # آرشیو تأیید نشده
            with conn:
                conn.execute("UPDATE ingestion_jobs SET state='VERIFIED'")
                conn.execute("INSERT INTO archive_objects(resource_id,role,chat_id,message_id,status) "
                             "VALUES(?,'backup',-1002,9,'verified')", (rid,))
            ui.admin_action(conn, 1, f"p:{rid}:published")
            self.assertIn(("📄 جزوه", f"r:{rid}"), ui.folder(conn, node)[1])

            def primary_down(chat, mid, title):
                if chat == -1001:
                    raise ConnectionError
                copy(chat, mid, title)

            self.assertTrue(ui.deliver(conn, rid, primary_down))
            self.assertEqual(sent, [(-1002, 9, "جزوه")])
            ui.admin_action(conn, 1, f"p:{rid}:withdrawn")
            self.assertFalse(ui.deliver(conn, rid, copy))
            conn.close()
