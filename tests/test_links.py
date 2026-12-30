import os
import unittest
from types import SimpleNamespace as NS

from swmc import links, tags
from tests import test_archive as base


class LinkTests(unittest.TestCase):
    def test_text(self):
        for dirty in ("https://t.me/x/5", "t.me/+AbC", "@med_channel", "site.ir/a?b=1", "www.x.net", "a@b.com"):
            self.assertEqual(links.clean(f"جزوه قلب {dirty}"), "جزوه قلب", dirty)
        self.assertEqual(links.clean("Harrison 21st ed. ch 3.pdf"), "Harrison 21st ed. ch 3.pdf")
        self.assertEqual(links.clean_name("Guyton @medbooks.pdf"), "Guyton.pdf")
        self.assertEqual(tags.extract("x.com/#top #قلب"), "قلب")


class RenameTests(base.ArchiveTests):
    def test_linked_file_name_is_reuploaded(self):
        old = self.client.chats[base.PRIMARY][0]
        old.file.name, old.document = "a @some_channel.pdf", NS(attributes=[])

        async def download(message, file):
            open(file, "wb").close()

        async def send(chat, media, caption, attributes=None):
            if isinstance(media, str):
                self.assertEqual(os.path.basename(media), "a.pdf")
                media = NS(size=len(base.DATA), name="a.pdf")
            return self.client.add(chat, caption, media)

        async def delete(chat, ids):
            self.client.chats[chat] = [m for m in self.client.chats[chat] if m.id not in ids]

        self.client.download_media, self.client.send_file, self.client.delete_messages = download, send, delete
        self.client.add(base.PRIMARY, "x")
        self.assertEqual(self.run_due(1000), "VERIFIED")
        files = [m.file.name for m in self.client.chats[base.PRIMARY] if m.file]
        self.assertEqual(files, ["a.pdf"])
