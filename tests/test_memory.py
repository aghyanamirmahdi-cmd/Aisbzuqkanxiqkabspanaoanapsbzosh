import unittest

from swmc import db
from swmc.assistant import memory, training


class MemoryTest(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect(":memory:")
        db.migrate(self.conn)

    def tearDown(self):
        self.conn.close()

    def test_history_is_per_chat_and_expires(self):
        memory.remember(self.conn, 1, "user", "کهنه", now=1)
        memory.remember(self.conn, 1, "user", "تازه")
        memory.remember(self.conn, 2, "user", "دیگر")
        self.assertEqual([h["text"] for h in memory.history(self.conn, 1)], ["تازه"])
        memory.forget(self.conn, 1)
        self.assertEqual(memory.history(self.conn, 1), [])

    def test_facts_match_and_review_due(self):
        with self.conn:
            self.conn.execute("INSERT INTO assistant_knowledge(title,body) VALUES('ساعت پاسخ','عصرها')")
        self.assertEqual(memory.facts(self.conn, "ساعت پاسخگویی"), ["ساعت پاسخ: عصرها"])
        training.add_lesson(self.conn, "الف | ب | ج")
        training.answer(self.conn, 5, 1, "x", 1)
        training.mark(self.conn, 5, 1, 1, True)
        self.assertEqual(training.lessons(self.conn, 5)[0][2], "due")


if __name__ == "__main__":
    unittest.main()
