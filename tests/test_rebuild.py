import asyncio
import os
import tempfile
import unittest
from types import SimpleNamespace as NS

from swmc import archive, catalog, db, events, ingest, rebuild
from tests.test_archive import BACKUP, DATA, PRIMARY, FakeClient


class Client(FakeClient):
    def add(self, chat, text, file=None):
        message = super().add(chat, text, file)
        message.out = True
        return message

    async def iter_messages(self, chat, limit, reverse=False):
        for message in (self.chats[chat] if reverse else self.chats[chat][::-1]):
            yield message


class RebuildTests(unittest.TestCase):
    def test_rebuild_keeps_withdrawal_even_if_old_event_is_resent(self):
        with tempfile.TemporaryDirectory() as folder:
            old = db.connect(os.path.join(folder, "old.db"))
            db.migrate(old)
            client = Client()
            node = catalog.add_folder(old, 1, "آناتومی")
            empty = catalog.add_folder(old, 1, "خالی", node)
            rid = ingest.ingest(old, 1, node, "جزوه", "a.pdf", "application/pdf", len(DATA), "k", PRIMARY,
                                lambda m: client.add(PRIMARY, m, NS(size=len(DATA))).id)
            catalog.set_rights(old, 1, rid, "open_license")
            catalog.set_publish(old, 1, rid, "published")
            catalog.set_publish(old, 1, rid, "withdrawn")
            catalog.set_folder_deleted(old, 1, empty, True)
            asyncio.run(archive.run_due(old, client, BACKUP, 1000))
            asyncio.run(events.publish(old, client, [PRIMARY, BACKUP]))
            resent = next(m for m in client.chats[PRIMARY] if '"published"' in m.message)
            client.add(PRIMARY, resent.message)

            new = db.connect(os.path.join(folder, "new.db"))
            db.migrate(new)
            ordered, manifests, failed = asyncio.run(
                rebuild.collect(client, {"primary": PRIMARY, "backup": BACKUP}))
            self.assertEqual((rebuild.apply(new, ordered, manifests), failed), (0, []))
            self.assertEqual(new.execute("SELECT rights_status,publish_status FROM resources").fetchone(),
                             ("open_license", "withdrawn"))
            self.assertEqual(new.execute("SELECT COUNT(*),COUNT(deleted_at) FROM nodes").fetchone(), (2, 1))
            before = [len(v) for v in client.chats.values()]
            asyncio.run(archive.run_due(new, client, BACKUP, 2000))
            asyncio.run(events.publish(new, client, [PRIMARY, BACKUP]))
            self.assertEqual([len(v) for v in client.chats.values()], before)
            self.assertEqual(new.execute("SELECT state FROM ingestion_jobs").fetchone()[0], "VERIFIED")
            with self.assertRaises(RuntimeError):
                rebuild.apply(new, ordered, manifests)
            old.close()
            new.close()
