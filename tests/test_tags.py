import asyncio
import os
import tempfile
import unittest

from swmc import catalog, classify, collector, db, tags
from tests.test_collector import Client, doc


class Album(Client):
    def __init__(self):
        super().__init__()
        self.messages = [doc(1, 1), doc(2, 2)]
        for m in self.messages:
            m.grouped_id = 5
        self.messages[1].message = "جزوه جلسه اول #قلب_و_عروق"

    async def get_messages(self, chat, ids):
        return [m for m in self.messages if m.id in ids]


class TagTests(unittest.TestCase):
    def test_album_hashtag_rule_and_suggestion(self):
        with tempfile.TemporaryDirectory() as tmp:
            conn = db.connect(os.path.join(tmp, "t.db"))
            db.migrate(conn)
            inbox = catalog.add_folder(conn, 1, "ورودی")
            heart = catalog.add_folder(conn, 1, "قلب و عروق")
            tags.set_rule(conn, 1, "#قلب_و_عروق", heart)
            collector.add_source(conn, 1, "@some_channel", inbox, True)
            asyncio.run(collector.collect(conn, Album(), -1001))
            rows = conn.execute("SELECT id,node_id,title,publish_status FROM resources").fetchall()
            self.assertEqual([r[1:] for r in rows], [(heart, "جزوه جلسه اول", "draft")] * 2)
            tags.set_rule(conn, 1, "#قلب_و_عروق")
            catalog.move_resource(conn, 1, rows[0][0], inbox)
            self.assertEqual(classify.local(conn, rows[0][0])[0], heart)
            conn.close()
