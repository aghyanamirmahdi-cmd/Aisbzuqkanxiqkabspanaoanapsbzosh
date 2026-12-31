import asyncio
import hashlib
import os
import tempfile
import unittest
from types import SimpleNamespace as NS

from swmc import archive, catalog, db, ingest

PRIMARY, BACKUP, DATA = -1001, -1002, b"pdf-bytes"


class FakeClient:
    def __init__(self):
        self.chats, self.fail_message = {PRIMARY: [], BACKUP: []}, False

    def add(self, chat, text, file=None):
        message = NS(id=max([m.id for m in self.chats[chat]], default=0) + 1, message=text, file=file, media=file)
        self.chats[chat].append(message)
        return message

    async def get_messages(self, chat, ids):
        return next((m for m in self.chats[chat] if m.id == ids), None)

    async def iter_messages(self, chat, limit):
        for message in self.chats[chat][::-1][:limit]:
            yield message

    async def iter_download(self, media):
        yield DATA

    async def send_file(self, chat, media, caption):
        return self.add(chat, caption, media)

    async def send_message(self, chat, text, **_):
        if self.fail_message:
            self.fail_message = False
            raise ConnectionError("down")
        return self.add(chat, text)


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conn = db.connect(os.path.join(self.tmp.name, "a.db"))
        db.migrate(self.conn)
        self.client = FakeClient()
        folder = catalog.add_folder(self.conn, 1, "آناتومی")
        copy = lambda marker: self.client.add(PRIMARY, marker, NS(size=len(DATA))).id
        self.args = (self.conn, 1, folder, "جزوه", "a.pdf", "application/pdf", len(DATA), "k", PRIMARY, copy)
        self.rid = ingest.ingest(*self.args)

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def run_due(self, now):
        asyncio.run(archive.run_due(self.conn, self.client, BACKUP, now))
        return self.conn.execute("SELECT state FROM ingestion_jobs").fetchone()[0]

    def test_full_flow_after_failure_without_duplicates(self):
        self.assertIsNone(ingest.ingest(*self.args))
        self.client.fail_message = True
        self.assertEqual(self.run_due(1000), "RETRY_WAIT")
        self.assertEqual(self.run_due(1001), "RETRY_WAIT")
        self.assertEqual(self.run_due(5000), "VERIFIED")
        self.assertEqual([len(v) for v in self.client.chats.values()], [2, 2])
        sha = self.conn.execute("SELECT sha256 FROM resources").fetchone()[0]
        self.assertEqual(sha, hashlib.sha256(DATA).hexdigest())

    def test_flood_wait_stops_all_sending_until_it_ends(self):
        class FloodWaitError(Exception):
            seconds = 85

        calls = []

        async def flooded(chat, text, **_):
            calls.append(chat)
            raise FloodWaitError()

        self.client.send_message = flooded
        now = [1000]
        round_ = lambda hold: asyncio.run(archive.send_round(
            self.conn, self.client, PRIMARY, BACKUP, hold, lambda: now[0]))
        hold = round_(0)
        self.assertEqual(hold, 1086)
        for now[0] in (1011, 1050, 1085):
            self.assertEqual(round_(hold), hold)
        self.assertEqual(len(calls), 1)
        del self.client.send_message
        now[0] = 1086
        self.assertEqual(round_(hold), 0)
        self.assertEqual(self.conn.execute("SELECT state FROM ingestion_jobs").fetchone()[0], "VERIFIED")

    def test_adopts_unrecorded_copy(self):
        uid = self.conn.execute("SELECT uuid FROM resources").fetchone()[0]
        self.client.add(BACKUP, f"swmc:{uid}", NS(size=len(DATA)))
        self.assertEqual(self.run_due(1000), "VERIFIED")
        self.assertEqual(len(self.client.chats[BACKUP]), 2)

    def test_missing_file_goes_to_review(self):
        self.client.chats[PRIMARY].clear()
        self.assertEqual(self.run_due(1000), "MANUAL_REVIEW")
