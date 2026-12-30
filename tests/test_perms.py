import os
import tempfile
import unittest

from swmc import catalog, db, perms


class PermsTests(unittest.TestCase):
    def test_scope_is_the_subtree(self):
        with tempfile.TemporaryDirectory() as tmp:
            conn = db.connect(os.path.join(tmp, "p.db"))
            db.migrate(conn)
            a = catalog.add_folder(conn, 1, "a")
            child = catalog.add_folder(conn, 1, "child", a)
            other = catalog.add_folder(conn, 1, "other")
            perms.set_folder_admin(conn, 1, 7, a, True)
            self.assertEqual([perms.is_folder_admin(conn, 7, n) for n in (a, child, other)], [True, True, False])
            perms.set_folder_admin(conn, 1, 7, a, False)
            self.assertFalse(perms.is_folder_admin(conn, 7))
            conn.close()
