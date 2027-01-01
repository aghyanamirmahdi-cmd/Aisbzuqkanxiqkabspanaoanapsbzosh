import unittest

from swmc import db, subsystem_manager
from swmc.assistant import identity, panel


class PanelTest(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect(":memory:")
        db.migrate(self.conn)

    def tearDown(self):
        self.conn.close()

    def go(self, data):
        return panel.route(self.conn, 1, data, False)

    def test_navigation_and_changes(self):
        subsystem_manager.set_enabled(self.conn, "assistant", True)
        self.go("ap:ask")
        self.assertTrue(subsystem_manager.enabled(self.conn, "assistant"))
        self.go("ap:mod:0")
        self.assertFalse(subsystem_manager.enabled(self.conn, "assistant"))
        self.go("ap:on:-100:1")
        self.go("ap:id:-100:bot_account")
        self.assertEqual(identity.settings(self.conn, -100), {"identity": "bot_account", "enabled": True})
        for data in ("ap:home", "ap:chats:0", "ap:queue", "ap:chat:-100"):
            for row in self.go(data)[1]:
                for _, button in row:
                    self.assertLessEqual(len(button.encode()), 64)
        for bad in ("ap:id:-100:root", "ap:zzz:1"):
            with self.assertRaises(ValueError):
                self.go(bad)


if __name__ == "__main__":
    unittest.main()
