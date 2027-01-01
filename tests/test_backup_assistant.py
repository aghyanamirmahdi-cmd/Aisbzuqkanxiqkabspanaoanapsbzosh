import asyncio
import unittest
from unittest.mock import AsyncMock, patch

from swmc import backup, db
from swmc.assistant import persona


class AssistantBackupTest(unittest.TestCase):
    def test_rename_triggers_backup(self):
        conn, state = db.connect(":memory:"), {}
        db.migrate(conn)
        with patch.object(backup, "send", AsyncMock(return_value="sent")):
            run = lambda now: asyncio.run(backup.send_if_changed(conn, None, -1, 0, state, now=now))
            run(1)
            self.assertIsNone(run(2))
            persona.rename(conn, "نیلا")
            self.assertEqual(run(3), "sent")
        conn.close()


if __name__ == "__main__":
    unittest.main()
