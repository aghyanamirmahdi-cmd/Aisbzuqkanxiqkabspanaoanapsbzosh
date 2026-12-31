import asyncio
import os
import tempfile
import threading
import unittest
from types import SimpleNamespace as NS

from swmc import archive, catalog, db, events, rewrite

CHAT = -1001


class Client:
    def __init__(self):
        self.messages, self.edits, self.error = {}, 0, None

    async def send_message(self, chat, text, **_):
        number = len(self.messages) + 1
        self.messages[number] = 'swmc-event:v1\n' + events.parse(text)[1]  # قالب قدیمی
        return NS(id=number)

    async def get_messages(self, chat, ids):
        return NS(message=self.messages[ids])

    async def edit_message(self, chat, message_id, text, **_):
        if self.error:
            raise self.error
        self.messages[message_id] = text
        self.edits += 1


class RestartTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "a.db")
        self.conn = db.connect(self.path)
        db.migrate(self.conn)
        self.client = Client()
        for name in ("a", "b", "c"):
            catalog.add_folder(self.conn, 1, name)
        asyncio.run(events.publish(self.conn, self.client, [CHAT]))

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_rewrite_resumes_after_restart_and_keeps_data(self):
        before = [events.parse(t)[1] for t in self.client.messages.values()]
        asyncio.run(rewrite.step(self.conn, self.client, [CHAT], limit=2))
        self.conn.close()
        self.conn = db.connect(self.path)
        self.assertEqual(rewrite.left(self.conn, [CHAT]), 1)
        asyncio.run(rewrite.step(self.conn, self.client, [CHAT]))
        asyncio.run(rewrite.step(self.conn, self.client, [CHAT]))
        self.assertEqual(self.client.edits, 3)
        self.assertEqual([events.parse(t)[1] for t in self.client.messages.values()], before)
        self.assertTrue(all(t.startswith("📁") for t in self.client.messages.values()))

    def test_refused_edit_is_kept_for_later(self):
        class ChatAdminRequiredError(Exception):
            pass

        self.client.error = ChatAdminRequiredError()
        hold = asyncio.run(archive.rewrite_round(self.conn, self.client, [CHAT], 0, lambda: 100))
        self.assertGreater(hold, 3000)
        self.assertEqual(rewrite.left(self.conn, [CHAT]), 3)

    def test_stop_cancels_long_work_then_finishes(self):
        seen, stop = [], threading.Event()

        async def long_job():
            stop.set()
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                seen.append("cancelled")
                raise

        async def finish():
            seen.append("backup")

        asyncio.run(asyncio.wait_for(archive.until_stopped(long_job(), stop, finish), 5))
        self.assertEqual(seen, ["cancelled", "backup"])

    def test_crashed_worker_starts_again(self):
        calls = []

        async def flaky(_):
            calls.append(1)
            if len(calls) == 1:
                raise ConnectionError("down")

        real, archive._serve = archive._serve, flaky
        try:
            archive.serve(None, retry=0)
        finally:
            archive._serve = real
        self.assertEqual(len(calls), 2)
