import asyncio
import os
import tempfile
import types
import unittest

from swmc import api, db, organize, subsystem_manager as sm


class ModulesTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "a.db")
        self.conn = db.connect(self.path)
        db.migrate(self.conn)

    def tearDown(self):
        self.conn.close()
        self.dir.cleanup()

    def test_independent_and_persistent(self):
        self.assertTrue(sm.enabled(self.conn, "library"))
        self.assertFalse(sm.enabled(self.conn, "assistant"))
        sm.set_enabled(self.conn, "library", False)
        sm.set_enabled(self.conn, "assistant", True)
        other = db.connect(self.path)
        self.assertFalse(sm.enabled(other, "library"))
        self.assertTrue(sm.enabled(other, "assistant"))
        other.close()
        with self.assertRaises(ValueError):
            sm.set_enabled(self.conn, "backup", False)

    def test_api_blocked(self):
        sm.set_enabled(self.conn, "library", False)
        code, _ = api.Api(self.conn, None, frozenset(), 0).handle("GET", "/api/v1/folders", None)
        self.assertEqual(code, 503)

    def test_organize_worker_idle(self):
        sm.set_enabled(self.conn, "library", False)
        real = organize.next_resource
        organize.next_resource = lambda *a: self.fail("خاموش است")

        async def stop(_):
            raise asyncio.CancelledError
        try:
            with self.assertRaises(asyncio.CancelledError):
                asyncio.run(organize.run_forever(self.conn, None, 0, sleep=stop))
        finally:
            organize.next_resource = real

    def test_owner(self):
        cfg = lambda owner, *admins: types.SimpleNamespace(owner_id=owner, admin_ids=frozenset(admins))
        self.assertTrue(sm.is_owner(cfg(0, 5), 5))
        self.assertFalse(sm.is_owner(cfg(0, 5, 6), 5))
        self.assertFalse(sm.is_owner(cfg(6, 5, 6), 5))


if __name__ == "__main__":
    unittest.main()
