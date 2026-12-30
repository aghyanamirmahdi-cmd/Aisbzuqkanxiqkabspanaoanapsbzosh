import asyncio
import os
import tempfile
import unittest
from types import SimpleNamespace as NS

from swmc import catalog, collector, db, ui
from tests.test_collector import Client


class DislikeTests(unittest.TestCase):
    def test_which_reactions_are_automatic(self):
        def post(emoji, mine=0):
            return NS(reactions=NS(results=[NS(chosen_order=mine, reaction=NS(emoticon=emoji))]))

        for emoji in ("👎", "💔", "😢", "😭", "😁", "🤣"):
            self.assertTrue(collector._disliked(post(emoji)), emoji)
        for other in (post("👍"), post("❤"), post("💔", None)):
            self.assertFalse(collector._disliked(other))

    def test_dislike_classifies_and_drops_caption(self):
        with tempfile.TemporaryDirectory() as tmp:
            conn = db.connect(os.path.join(tmp, "d.db"))
            db.migrate(conn)
            inbox = catalog.add_folder(conn, 1, "ورودی")
            heart = catalog.add_folder(conn, 1, "فیزیولوژی")
            collector.add_source(conn, 1, "@some_channel", inbox, collector.LIKE)
            client = Client()
            message = client.messages[0]
            message.message = "جلسه اول\nدرس فیزیولوژی"
            message.reactions = NS(results=[NS(chosen_order=0, reaction=NS(emoticon="👎"))])
            asyncio.run(collector.collect(conn, client, -1001))
            rid, node, publish = conn.execute("SELECT id,node_id,publish_status FROM resources").fetchone()
            self.assertEqual((node, publish), (heart, "draft"))
            catalog.set_rights(conn, 1, rid, "open_license")
            catalog.set_publish(conn, 1, rid, "published")
            self.assertEqual(ui.copies(conn, rid)[0], "")
            conn.close()
