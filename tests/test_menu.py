import re
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
import sys

with patch.dict(sys.modules, {} if "telebot" in sys.modules else {"telebot": MagicMock()}):
    from swmc import db, menu


class MenuTests(unittest.TestCase):
    def test_roles_and_every_command_has_a_handler(self):
        conn = db.connect(":memory:")
        self.addCleanup(conn.close)
        db.migrate(conn)
        cfg = SimpleNamespace(admin_ids={1})
        self.assertEqual(menu.commands_for(conn, cfg, 1), menu.ADMIN)
        self.assertEqual(menu.commands_for(conn, cfg, 2), menu.USER)
        self.assertNotIn("grant", dict(menu.FOLDER_ADMIN))
        folder = Path(__file__).resolve().parents[1] / "swmc"
        source = "".join((folder / n).read_text(encoding="utf-8") for n in ("main.py", "extra.py", "login.py"))
        handled = {name for group in re.findall(r"(?:commands=|ADMIN_COMMANDS = )\[([^\]]*)\]", source)
                   for name in re.findall(r'"(\w+)"', group)}
        self.assertEqual(set(dict(menu.ADMIN)) - handled, set())
        self.assertEqual(len(menu.ADMIN), len(dict(menu.ADMIN)))
