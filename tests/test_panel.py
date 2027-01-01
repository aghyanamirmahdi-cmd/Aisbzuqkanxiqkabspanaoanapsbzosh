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




class HelpTest(unittest.TestCase):
    def test_every_assistant_command_is_listed(self):
        text = "\n".join(panel.help_page(key)[0] for key in panel.HELP)
        for name in ("assistant_on", "assistant_off", "library_on", "library_off", "modules", "assistant_chat",
                     "whoami_mode", "assistant_auto", "assistant_status", "assistant_test", "dm", "forget",
                     "know_add", "know_del", "style_add", "style", "lesson_add", "colleague_add",
                     "colleague_remove", "training", "learn", "answer", "login_assistant", "fulltest"):
            self.assertIn("/" + name, text)
        self.assertLess(max(len(panel.help_page(k)[0]) for k in panel.HELP), 4096)
