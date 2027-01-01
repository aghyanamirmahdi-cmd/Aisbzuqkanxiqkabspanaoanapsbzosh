import asyncio
import io
import time
import unittest
import zipfile
from types import SimpleNamespace as NS

from swmc import db
from swmc.assistant import account, ingest, memory, training


class IngestTest(unittest.TestCase):
    def test_docx_store_replace_and_reminder_once(self):
        buffer = io.BytesIO()
        ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
        with zipfile.ZipFile(buffer, "w") as z:
            z.writestr("word/document.xml", f'<w:document xmlns:w="{ns}"><w:p><w:t>قلب چهار حفره دارد</w:t></w:p></w:document>')
        conn = db.connect(":memory:")
        db.migrate(conn)
        text = ingest.extract(buffer.getvalue(), "a.docx")
        ingest.store(conn, "a.docx", text)
        self.assertEqual(ingest.store(conn, "a.docx", text), (1, False))
        self.assertEqual(len(memory.facts(conn, "حفره قلب")), 1)
        training.add_lesson(conn, "الف | ب | ج")
        with conn:
            conn.execute("INSERT INTO colleagues VALUES(5)")
        training.answer(conn, 5, 1, "x", 1)
        training.mark(conn, 5, 1, 1, True)
        self.assertEqual(training.due(conn), [(5, "الف")])
        self.assertEqual(training.due(conn), [])
        conn.close()


class ListenTest(unittest.TestCase):
    def test_only_supergroup_mentions_are_forwarded(self):
        handlers, got = [], []

        class Client:
            def is_connected(self):
                return True

            def add_event_handler(self, handler, builder):
                handlers.append(handler)

        user = account.Account(None, "s", factory=lambda *a: Client())
        user.listen(got.append, events=object())
        for _ in range(100):
            if handlers:
                break
            time.sleep(0.01)

        async def sender():
            return NS(first_name="x", bot=False)

        for chat, mentioned in ((-1001, True), (-1001, False), (-55, True)):
            event = NS(mentioned=mentioned, chat_id=chat, raw_text="سلام", id=3, sender_id=9,
                       message=NS(fwd_from=None), get_sender=sender)
            asyncio.run_coroutine_threadsafe(handlers[0](event), user.loop).result(5)
        self.assertEqual([(m.chat.id, m.from_user.id) for m in got], [(-1001, 9)])


if __name__ == "__main__":
    unittest.main()
