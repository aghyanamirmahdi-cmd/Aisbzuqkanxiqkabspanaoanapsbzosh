import asyncio
import os
import tempfile
import unittest
from types import SimpleNamespace as NS

from swmc import backup, catalog, db


class FakeClient:
    def __init__(self):
        self.messages = []

    async def send_file(self, chat, file, caption, force_document, silent=False):
        message = NS(id=len(self.messages) + 1, message=caption, out=True, file=True, blob=file.getvalue())
        self.messages.append(message)
        return message

    async def iter_messages(self, chat, limit):
        for message in self.messages[::-1][:limit]:
            yield message

    async def download_media(self, message, file):
        return message.blob


class BackupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "a.db")
        self.conn = db.connect(self.path)
        db.migrate(self.conn)
        self.client = FakeClient()

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_empty_database_is_not_sent(self):
        self.assertIsNone(asyncio.run(backup.send(self.conn, self.client, -1)))

    def test_picks_most_complete_of_last_three_and_knows_empty_group(self):
        target = os.path.join(self.tmp.name, "r", "b.db")
        with self.assertRaises(backup.NoBackup):
            asyncio.run(backup.restore(self.client, -1, target))
        for name in ("a", "b", "c"):
            catalog.add_folder(self.conn, 1, name)
        asyncio.run(backup.send(self.conn, self.client, -1, now=1))  # کامل
        with self.conn:  # وضعیت ناقصی که بعداً بکاپ شده
            self.conn.execute("DELETE FROM nodes WHERE title!='a'")
        asyncio.run(backup.send(self.conn, self.client, -1, now=2))
        asyncio.run(backup.send(self.conn, self.client, -1, now=3))
        self.assertEqual(asyncio.run(backup.restore(self.client, -1, target)), 1)

    def test_sends_only_after_changes(self):
        state = {}
        run = lambda now: asyncio.run(backup.send_if_changed(self.conn, self.client, -1, 300, state, now=now))
        catalog.add_folder(self.conn, 1, "a")
        run(1000)
        run(2000)  # بدون تغییر
        catalog.add_folder(self.conn, 1, "b")
        run(1100)  # هنوز زود است
        run(2000)
        self.assertEqual(len(self.client.messages), 2)

    def test_flood_wait_is_respected(self):
        class FloodWaitError(Exception):
            seconds = 100

        calls = []

        async def flooded(*_, **__):
            calls.append(1)
            raise FloodWaitError()

        self.client.send_file, state = flooded, {}
        catalog.add_folder(self.conn, 1, "a")
        run = lambda now: asyncio.run(backup.send_if_changed(self.conn, self.client, -1, 60, state, now=now))
        with self.assertRaises(FloodWaitError):
            run(1000)
        run(1060)
        self.assertEqual(len(calls), 1)

    def test_restore_skips_damaged_and_protects_data(self):
        catalog.add_folder(self.conn, 1, "آناتومی")
        asyncio.run(backup.send_if_due(self.conn, self.client, -1, 100, now=1000))
        asyncio.run(backup.send_if_due(self.conn, self.client, -1, 100, now=1050))
        self.assertEqual(len(self.client.messages), 1)
        good = self.client.messages[0]
        self.client.messages.append(NS(**{**vars(good), "id": 2, "blob": b"broken"}))
        with self.assertRaises(RuntimeError):
            asyncio.run(backup.restore(self.client, -1, self.path))
        target = os.path.join(self.tmp.name, "new", "b.db")
        self.assertEqual(asyncio.run(backup.restore(self.client, -1, target)), 1)
        restored = db.connect(target)
        self.assertEqual(restored.execute("SELECT title FROM nodes").fetchone()[0], "آناتومی")
        restored.close()
