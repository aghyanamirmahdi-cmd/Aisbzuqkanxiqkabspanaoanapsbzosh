import unittest

from swmc import db
from swmc.assistant import training


class TrainingTest(unittest.TestCase):
    def test_versions_answers_and_owner_review(self):
        conn = db.connect(":memory:")
        db.migrate(conn)
        training.add_lesson(conn, "الف | متن | پرسش")
        training.add_lesson(conn, "الف | متن نو | پرسش نو")
        self.assertEqual([r[0] for r in training.lessons(conn, 5)], [2])
        self.assertIsNone(training.answer(conn, 5, 1, "x", 1))
        self.assertEqual(training.answer(conn, 5, 2, "x", 1), "پرسش نو")
        training.answer(conn, 5, 2, "y", 2)
        self.assertFalse(training.mark(conn, 5, 2, 1, True))  # دکمهٔ پاسخ قدیمی
        self.assertTrue(training.mark(conn, 5, 2, 2, True))
        self.assertIsNone(training.answer(conn, 5, 2, "z", 3))
        conn.close()


if __name__ == "__main__":
    unittest.main()
