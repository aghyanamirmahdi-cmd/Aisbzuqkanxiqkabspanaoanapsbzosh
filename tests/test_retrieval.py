from unittest.mock import patch

import unittest

from swmc import db, search, subsystem_manager
from swmc.assistant import retrieval


class RetrievalTest(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect(":memory:")
        db.migrate(self.conn)

    def tearDown(self):
        self.conn.close()

    def test_ranks_by_matched_words(self):
        data = {"فیزیولوژی": [(1, "الف"), (2, "ب")], "قلب": [(2, "ب")]}
        with patch.object(search, "find", lambda conn, word, limit: data.get(word, [])):
            self.assertEqual(retrieval.titles(self.conn, "سلام جزوه فیزیولوژی قلب دارید"), ["ب", "الف"])

    def test_library_off_reads_nothing(self):
        subsystem_manager.set_enabled(self.conn, "library", False)
        with patch.object(search, "find", side_effect=AssertionError):
            self.assertEqual(retrieval.titles(self.conn, "فیزیولوژی قلب"), [])


if __name__ == "__main__":
    unittest.main()
