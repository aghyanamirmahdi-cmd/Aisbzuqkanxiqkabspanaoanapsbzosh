import os
import tempfile
import unittest

from swmc import catalog, db, premium, rebuild, status, ui


class ManageTests(unittest.TestCase):
    def test_folders_premium_limit_and_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            conn = db.connect(os.path.join(tmp, "m.db"))
            db.migrate(conn)
            a = catalog.add_folder(conn, 1, "a")
            b = catalog.add_folder(conn, 1, "b", a)
            with self.assertRaises(ValueError):
                catalog.move_folder(conn, 1, a, b)
            catalog.move_folder(conn, 1, b, None)
            catalog.rename_folder(conn, 1, b, "c")
            premium.grant(conn, 1, 7, 30, now=1000)
            self.assertTrue(premium.active(conn, 7, now=2000))
            rid = catalog.add_resource(conn, 1, a, "x", "x")
            catalog.set_premium(conn, 1, rid, True)
            self.assertTrue(ui.locked(conn, rid, 8))
            self.assertFalse(ui.deliver(conn, rid, None, 8))
            limit = status.RateLimit(1, 60)
            self.assertEqual([limit.allow(1, t) for t in (0, 1, 61)], [True, False, True])
            self.assertIn("کاربران", status.report(conn))

            import json
            events = [({"id": i, "at": t, "actor": x, "action": act, "target": u, "details": json.loads(d)}, {})
                      for i, t, x, act, u, d in conn.execute(
                          "SELECT id,created_at,actor_id,action,target_uuid,details FROM audit_logs "
                          "WHERE action NOT LIKE 'resource.%' ORDER BY id")]
            new = db.connect(os.path.join(tmp, "n.db"))
            db.migrate(new)
            self.assertEqual(rebuild.apply(new, events, {}), 0)
            self.assertEqual(new.execute("SELECT title,parent_id FROM nodes ORDER BY id").fetchall(),
                             [("a", None), ("c", None)])
            self.assertTrue(premium.active(new, 7, now=2000))
            conn.close()
            new.close()
