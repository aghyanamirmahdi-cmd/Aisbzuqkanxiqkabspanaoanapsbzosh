import asyncio
import json
import os
import tempfile
import unittest
from types import SimpleNamespace as NS

from swmc import archive, backup, catalog, collector, db, events, ingest, media, novideo

PRIMARY, BACKUP, SNAP = -1001, -1002, -1003


class Client:
    def __init__(self):
        self.chats, self.deny, self.last = {PRIMARY: [], BACKUP: [], SNAP: []}, False, 0

    def add(self, chat, text, file=None):
        self.last += 1
        message = NS(id=self.last, message=text, file=file, media=file, out=True)
        self.chats[chat].append(message)
        return message

    async def get_messages(self, chat, ids):
        found = {m.id: m for m in self.chats[chat]}
        return [found.get(i) for i in ids] if isinstance(ids, list) else found.get(ids)

    async def iter_messages(self, chat, limit=None, search=None):
        for message in self.chats[chat][::-1]:
            if not search or search in message.message:
                yield message

    async def iter_download(self, media_):
        yield b"data"

    async def send_file(self, chat, file, caption, **_):
        return self.add(chat, caption, file)

    async def send_message(self, chat, text, **_):
        return self.add(chat, text)

    async def delete_messages(self, chat, ids):
        if not self.deny:
            self.chats[chat] = [m for m in self.chats[chat] if m.id not in ids]

    async def pin_message(self, *a, **k):
        pass


class NoVideoTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conn = db.connect(os.path.join(self.tmp.name, "a.db"))
        db.migrate(self.conn)
        self.client = Client()
        self.folder = catalog.add_folder(self.conn, 1, "آناتومی")

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def add(self, key, name, mime):
        copy = lambda marker: self.client.add(PRIMARY, marker, NS(size=4)).id
        return ingest.ingest(self.conn, 1, self.folder, name, name, mime, 4, key, PRIMARY, copy)

    def old_video(self):
        """ویدئویی که نسخهٔ قبلی ثبت و کامل پردازش کرده بود."""
        rid = self.add("v", "a.bin", "application/octet-stream")
        with self.conn:
            self.conn.execute("UPDATE resources SET file_name='a.mp4', mime_type='video/mp4' WHERE id=?", (rid,))
        asyncio.run(archive.run_due(self.conn, self.client, BACKUP, 1000))
        asyncio.run(events.publish(self.conn, self.client, [PRIMARY, BACKUP]))
        asyncio.run(backup.send(self.conn, self.client, SNAP, 1000))
        return rid

    def purge(self):
        return asyncio.run(novideo.purge(self.conn, self.client, [PRIMARY, BACKUP], SNAP))

    def count(self, table):
        return self.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

    def test_detection(self):
        self.assertTrue(media.is_video("video/mp4", "x"))
        self.assertTrue(media.is_video(None, "x.MKV"))
        self.assertFalse(media.is_video("audio/webm", "x.webm"))
        self.assertFalse(media.is_video("application/pdf", "x.pdf"))

    def test_new_video_is_refused(self):
        with self.assertRaises(ValueError):
            self.add("n", "x.mp4", "video/mp4")
        message = NS(document=NS(id=1), sticker=None, file=NS(mime_type="video/mp4", name=None))
        self.assertFalse(collector._wanted(message))
        self.assertIn("ویدئو", collector._skip_reason(message))

    def test_purge_everywhere_and_keep_the_rest(self):
        self.old_video()
        keep = self.add("p", "b.pdf", "application/pdf")
        uid = self.conn.execute("SELECT uuid FROM resources WHERE file_name='a.mp4'").fetchone()[0]
        self.client.add(BACKUP, f"swmc:{uid}")  # کپی ثبت‌نشده
        self.assertEqual(self.purge(), 0)
        for chat in (PRIMARY, BACKUP):
            self.assertFalse([m for m in self.client.chats[chat] if uid in m.message])
        self.assertEqual([r[0] for r in self.conn.execute("SELECT id FROM resources")], [keep])
        self.assertEqual(self.count("archive_objects"), 1)
        self.assertEqual(len(self.client.chats[SNAP]), 1)  # فقط بکاپ تازه
        self.assertEqual(self.purge(), 0)

    def test_without_delete_right_it_stays_hidden_and_retries(self):
        self.old_video()
        self.client.deny = True
        self.assertEqual(self.purge(), 1)
        self.assertIsNotNone(self.conn.execute("SELECT deleted_at FROM resources").fetchone()[0])
        self.assertEqual(len(self.client.chats[SNAP]), 1)
        self.client.deny = False
        self.assertEqual(self.purge(), 0)
        self.assertEqual(self.count("resources"), 0)


if __name__ == "__main__":
    unittest.main()
