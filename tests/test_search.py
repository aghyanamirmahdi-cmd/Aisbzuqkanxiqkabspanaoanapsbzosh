import os
import tempfile
import unittest

from swmc import catalog, db, search, ui


class SearchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, "s.db")
        self.conn = db.connect(self.path)
        self.addCleanup(self.conn.close)
        db.migrate(self.conn)
        self.node = catalog.add_folder(self.conn, 1, "پوشه")

    def add(self, title, publish=True):
        rid = catalog.add_resource(self.conn, 1, self.node, title, "x.pdf")
        if publish:
            catalog.set_rights(self.conn, 1, rid, "open_license")
            catalog.set_publish(self.conn, 1, rid, "published")
        return rid

    def ids(self, query, **kw):
        return [r[0] for r in search.find(self.conn, query, **kw)]

    def test_persian_spelling_and_ranking(self):
        title = self.add("بافت‌شناسی")
        body = self.add("جزوه")
        with self.conn:
            self.conn.execute("UPDATE resources SET keywords='بافت شناسی' WHERE id=?", (body,))
        for query in ("بافت شناسی", "بافتشناسی", "بافت‌شناسی", "histology"):
            self.assertEqual(set(self.ids(query)), {title, body}, query)
        self.assertEqual(self.ids("بافت شناسي")[0], title)  # «ي» عربی؛ عنوان جلوتر

    def test_hidden_resources_and_hostile_input(self):
        rid = self.add("قلب")
        self.add("قلب پیش‌نویس", publish=False)
        self.assertEqual(self.ids("قلب"), [rid])
        for query in ('"', "قلب OR *", "NEAR( - :", "%"):
            self.ids(query)  # خطای نحوی FTS نمی‌دهد
        catalog.set_publish(self.conn, 1, rid, "withdrawn")
        self.assertEqual(self.ids("قلب"), [])

    def test_folder_and_kind_filters(self):
        sub = catalog.add_folder(self.conn, 1, "زیر", self.node)
        other = catalog.add_folder(self.conn, 1, "دیگر")
        rid = self.add("قلب")
        catalog.move_resource(self.conn, 1, rid, sub)
        self.assertEqual(self.ids("قلب", folder=self.node, kind="pdf"), [rid])
        self.assertEqual(self.ids("قلب", folder=other), [])
        self.assertEqual(self.ids("قلب", kind="audio"), [])
        self.assertIn(("✅ 📕 PDF", "k:"), ui.results(self.conn, "قلب", kind="pdf")[1])

    def test_folder_shortcut_and_request_when_nothing_found(self):
        self.add("جزوه")
        title = self.conn.execute("SELECT title FROM nodes WHERE id=?", (self.node,)).fetchone()[0]
        self.assertIn(f"f:{self.node}:0", [b[1] for b in ui.results(self.conn, title)[1]])
        self.assertEqual([b[1] for b in ui.results(self.conn, "ناموجودِ کامل")[1]], ["rq"])
        empty = catalog.add_folder(self.conn, 1, "خالی")
        shown = [b[1] for b in ui.folder(self.conn)[1]]
        self.assertIn(f"f:{self.node}:0", shown)
        self.assertNotIn(f"f:{empty}:0", shown)

    def test_pages(self):
        for i in range(ui.PAGE + 1):
            self.add(f"ریه {i}")
        first, second = ui.results(self.conn, "ریه")[1], ui.results(self.conn, "ریه", 1)[1]
        self.assertIn("q:1", [b[1] for b in first])
        self.assertIn("q:0", [b[1] for b in second])
        self.assertEqual(sum(b[1].startswith("r:") for b in second), 1)

    def test_upgrade_indexes_existing_rows(self):
        old = db.connect(self.path + ".old")
        self.addCleanup(old.close)
        all_steps = db.MIGRATIONS[:]
        try:
            del db.MIGRATIONS[9:]
            db.migrate(old)
            node = catalog.add_folder(old, 1, "پوشه")
            rid = catalog.add_resource(old, 1, node, "کلیه", "k.pdf")
            catalog.set_rights(old, 1, rid, "open_license")
            catalog.set_publish(old, 1, rid, "published")
        finally:
            db.MIGRATIONS[:] = all_steps
        db.migrate(old)
        self.assertEqual(search.find(old, "کلیه")[0][0], rid)
