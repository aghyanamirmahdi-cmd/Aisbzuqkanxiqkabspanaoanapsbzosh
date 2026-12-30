import asyncio
import os
import tempfile
import unittest
from types import SimpleNamespace as NS

from swmc import catalog, db, search, selftest
from tests.test_tg_user import GROUP, MEMBER, FakeClient


class Client(FakeClient):
    def __init__(self):
        super().__init__(GROUP, MEMBER)
        self.files, self.deleted = {1: b"data"}, 0

    async def send_file(self, chat, file, **_):
        self.files[2] = file.getvalue()
        return NS(id=2)

    async def get_messages(self, chat, ids): return NS(id=ids)
    async def download_media(self, message, file): return self.files[message.id]
    async def delete_messages(self, chat, ids): self.deleted += 1


class SelfTestAndSearchTests(unittest.TestCase):
    def test_account_checks_and_search(self):
        with tempfile.TemporaryDirectory() as tmp:
            conn = db.connect(os.path.join(tmp, "s.db"))
            db.migrate(conn)
            client = Client()
            chats = {"ARCHIVE_PRIMARY_CHAT_ID": -1, "ARCHIVE_BACKUP_CHAT_ID": -2, "BACKUP_CHAT_ID": -3}
            report = asyncio.run(selftest.account_checks(conn, client, chats, 1, b"data"))
            self.assertTrue(all(x.startswith("✅") for x in report), report)
            self.assertEqual(client.deleted, 2)

            node = catalog.add_folder(conn, 1, "قلب")
            rid = catalog.add_resource(conn, 1, node, "فيزيولوژي قلب", "a.pdf")
            self.assertEqual(search.find(conn, "فیزیولوژی"), [])
            catalog.set_rights(conn, 1, rid, "open_license")
            catalog.set_publish(conn, 1, rid, "published")
            self.assertEqual(search.find(conn, "فیزیولوژی قلب")[0][0], rid)
            conn.close()
