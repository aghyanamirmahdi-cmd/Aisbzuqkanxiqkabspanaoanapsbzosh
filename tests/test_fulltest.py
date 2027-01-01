import threading
import unittest
from types import SimpleNamespace as NS

from swmc import db
from swmc.assistant import fulltest


class FullTestCommandTest(unittest.TestCase):
    def test_logic_passes_and_live_failures_are_reported(self):
        self.assertEqual([t for t, ok in fulltest.logic() if not ok], [])
        conn = db.connect(":memory:")
        db.migrate(conn)
        health = fulltest.health
        real = health.check, health.report
        health.check, health.report = (lambda *a: None), (lambda *a: "سلامت")

        def boom():
            raise RuntimeError("secret")
        try:
            lines = "\n".join(fulltest.live(NS(get_me=boom), NS(ai_key=""), conn, threading.Lock(), None, None))
        finally:
            health.check, health.report = real
            conn.close()
        self.assertIn("❌ ربات: RuntimeError", lines)
        self.assertNotIn("secret", lines)


if __name__ == "__main__":
    unittest.main()
