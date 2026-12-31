import os
import sqlite3
import tempfile
import unittest

from swmc import catalog, db


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conn = db.connect(os.path.join(self.tmp.name, "c.db"))
        db.migrate(self.conn)
        self.folder = catalog.add_folder(self.conn, 1, "آناتومی")

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_rights_and_soft_delete(self):
        c = self.conn
        rid = catalog.add_resource(c, 1, self.folder, "جزوه", "a.pdf")
        with self.assertRaises(ValueError):
            catalog.set_publish(c, 1, rid, "published")
        catalog.set_rights(c, 1, rid, "permission_granted")
        catalog.set_publish(c, 1, rid, "published")
        self.assertEqual(len(catalog.visible_resources(c, self.folder)), 1)
        catalog.set_folder_deleted(c, 1, self.folder, True)
        self.assertEqual(catalog.visible_resources(c, self.folder), [])
        catalog.set_folder_deleted(c, 1, self.folder, False)
        self.assertEqual(len(catalog.visible_resources(c, self.folder)), 1)
        catalog.set_rights(c, 1, rid, "prohibited")
        self.assertEqual(catalog.visible_resources(c, self.folder), [])

    def test_rollback_and_invalid_status(self):
        with self.assertRaises(sqlite3.IntegrityError):
            catalog.set_rights(self.conn, 1, catalog.add_resource(self.conn, 1, self.folder, "x", "x"), "nope")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM audit_logs").fetchone()[0], 2)

    def test_upgrade_from_stage1_and_backup(self):
        old = db.connect(os.path.join(self.tmp.name, "old.db"))
        old.execute(db.MIGRATIONS[0][0])
        old.execute("INSERT INTO users(user_id) VALUES(7)")
        old.execute("PRAGMA user_version=1")
        old.commit()
        self.assertEqual(db.migrate(old), len(db.MIGRATIONS))
        copy = sqlite3.connect(os.path.join(self.tmp.name, "copy.db"))
        old.backup(copy)
        self.assertEqual(copy.execute("SELECT user_id FROM users").fetchone()[0], 7)
        copy.close()
        old.close()


class BulkFolderTests(unittest.TestCase):
    def test_add_all_subjects_once(self):
        import os
        import tempfile

        from swmc import catalog, db, lexicon
        with tempfile.TemporaryDirectory() as tmp:
            conn = db.connect(os.path.join(tmp, "f.db"))
            db.migrate(conn)
            made, skipped = catalog.add_folders(conn, 1, catalog.SUBJECTS)
            self.assertEqual((len(made), skipped), (len(catalog.SUBJECTS), 0))
            self.assertEqual(catalog.add_folders(conn, 1, catalog.SUBJECTS), ([], len(catalog.SUBJECTS)))
            table = lexicon.index()
            for name in catalog.SUBJECTS[:-1]:  # «ورودی» درس نیست
                self.assertTrue(lexicon.concepts(name, table), name)
            conn.close()
