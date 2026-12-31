import asyncio
import os
import tempfile
import unittest
from types import SimpleNamespace as NS

from swmc import catalog, collector, db


def doc(i, doc_id, sticker=None):
    return NS(id=i, message="", document=NS(id=doc_id), sticker=sticker, media="m",
              file=NS(name="a.pdf", ext=".pdf", size=3, mime_type="application/pdf"))


class Client:
    def __init__(self, protected=False):
        self.protected, self.sent = protected, 0
        self.messages = [doc(1, 10), doc(2, 10), doc(3, 11, sticker=True), doc(4, 12)]

    async def get_entity(self, ref): return NS(noforwards=self.protected)
    async def get_peer_id(self, chat): return -100500

    async def iter_messages(self, chat, limit, min_id=0, reverse=False):
        rows = [m for m in self.messages if m.id > min_id]
        for message in (rows if reverse else rows[::-1])[:limit]:
            yield message

    async def send_file(self, chat, media, caption):
        self.sent += 1
        return NS(id=self.sent)


class CollectorTests(unittest.TestCase):
    def run_case(self, protected, backfill):
        with tempfile.TemporaryDirectory() as tmp:
            conn = db.connect(os.path.join(tmp, "c.db"))
            db.migrate(conn)
            collector.add_source(conn, 1, "@some_channel", catalog.add_folder(conn, 1, "a"), backfill)
            client = Client(protected)
            for _ in range(2):
                asyncio.run(collector.collect(conn, client, -1001))
            rows = conn.execute("SELECT rights_status,publish_status FROM resources").fetchall()
            conn.close()
            return client.sent, rows

    def test_backfill_dedupes_and_stays_draft(self):
        self.assertEqual(self.run_case(False, True), (2, [("public_domain", "draft")] * 2))

    def test_interrupted_import_leaves_one_live_resource(self):
        class Dies(Client):
            async def send_file(self, chat, media, caption):
                raise asyncio.CancelledError  # مثل خاموش شدن وسط انتقال

        with tempfile.TemporaryDirectory() as tmp:
            conn = db.connect(os.path.join(tmp, "c.db"))
            db.migrate(conn)
            collector.add_source(conn, 1, "@some_channel", catalog.add_folder(conn, 1, "a"), True)
            with self.assertRaises(asyncio.CancelledError):
                asyncio.run(collector.collect(conn, Dies(), -1001))
            asyncio.run(collector.collect(conn, Client(), -1001))
            live = conn.execute("SELECT source_message_id FROM resources WHERE deleted_at IS NULL ORDER BY 1")
            self.assertEqual(live.fetchall(), [(1,), (4,)])
            conn.close()

    def test_like_mode_imports_only_reacted(self):
        with tempfile.TemporaryDirectory() as tmp:
            conn = db.connect(os.path.join(tmp, "c.db"))
            db.migrate(conn)
            collector.add_source(conn, 1, "@some_channel", catalog.add_folder(conn, 1, "a"), collector.LIKE)
            client = Client()
            asyncio.run(collector.collect(conn, client, -1001))
            self.assertEqual(client.sent, 0)
            client.messages[3].reactions = NS(results=[NS(chosen_order=None), NS(chosen_order=0)])
            client.messages[0].reactions = NS(results=[NS(chosen_order=None)])  # لایک دیگران
            for _ in range(2):
                asyncio.run(collector.collect(conn, client, -1001))
            self.assertEqual(client.sent, 1)
            conn.close()

    def test_new_only_and_protected(self):
        self.assertEqual(self.run_case(False, False), (0, []))
        self.assertEqual(self.run_case(True, True), (0, []))
