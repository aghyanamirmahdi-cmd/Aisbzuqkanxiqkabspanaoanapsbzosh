import unittest

from swmc import db
from swmc.assistant import style


class StyleTest(unittest.TestCase):
    def test_add_filter_limit_delete(self):
        conn = db.connect(":memory:")
        db.migrate(conn)
        for bad in ("", "زنگ بزن 09121234567", "به @someone بگو", "https://x.y"):
            style.add(conn, bad)
        self.assertEqual(style.samples(conn), [])
        for i in range(25):
            style.add(conn, f"سلام {i}")
        self.assertEqual(len(style.view(conn)[1]), style.KEEP)
        self.assertEqual(len(style.samples(conn)), style.USE)
        style.delete(conn, 20)
        self.assertNotIn("سلام 19", style.samples(conn))
        conn.close()


if __name__ == "__main__":
    unittest.main()
