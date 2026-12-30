import os
import tempfile
import unittest

from swmc import config, db, health, logsafe

ENV = {"BOT_TOKEN": "123456:" + "a" * 35, "ADMIN_IDS": "1, 2"}


class BaseTests(unittest.TestCase):
    def test_config(self):
        cfg = config.load(ENV)
        self.assertEqual(cfg.admin_ids, {1, 2})
        self.assertNotIn(ENV["BOT_TOKEN"], repr(cfg))
        for bad in ({"BOT_TOKEN": ""}, {"ADMIN_IDS": "x"}, {"BACKUP_CHAT_ID": "-55"},
                    {"BACKUP_CHAT_ID": "-1001", "ARCHIVE_BACKUP_CHAT_ID": "-1001"}):
            with self.assertRaises(config.ConfigError):
                config.load({**ENV, **bad})

    def test_redact(self):
        self.assertNotIn("a" * 35, logsafe.redact("url/bot" + ENV["BOT_TOKEN"] + "/x"))

    def test_migrate_and_health(self):
        with tempfile.TemporaryDirectory() as folder:
            conn = db.connect(os.path.join(folder, "t.db"))
            self.assertEqual(db.migrate(conn), len(db.MIGRATIONS))
            self.assertEqual(db.migrate(conn), len(db.MIGRATIONS))
            result = health.check(conn, config.load(ENV))
            self.assertTrue(result["database"] and result["schema"])
            self.assertFalse(result["BACKUP_CHAT_ID"])
            conn.close()
