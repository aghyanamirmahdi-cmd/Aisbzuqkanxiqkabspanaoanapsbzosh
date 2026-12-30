import asyncio
import io
import os
import tempfile
import unittest
from types import SimpleNamespace as NS

from swmc import catalog, db, preview


def make_pdf(pages):
    import pypdfium2

    pdf = pypdfium2.PdfDocument.new()
    for _ in range(pages):
        pdf.new_page(595, 842)
    out = io.BytesIO()
    pdf.save(out)
    return out.getvalue()


class PreviewTests(unittest.TestCase):
    def test_renders_first_five_pages_from_backup_when_primary_fails(self):
        data = make_pdf(7)

        class Client:
            async def get_messages(self, chat, ids):
                if chat == -1:
                    raise ConnectionError
                return NS(file=NS(size=len(data)))

            async def download_media(self, message, file):
                return data

        with tempfile.TemporaryDirectory() as tmp:
            conn = db.connect(os.path.join(tmp, "p.db"))
            db.migrate(conn)
            rid = catalog.add_resource(conn, 1, catalog.add_folder(conn, 1, "a"), "x", "x.pdf")
            with conn:
                conn.execute("INSERT INTO archive_objects(resource_id,role,chat_id,message_id,status) "
                             "VALUES(?,'primary',-1,1,'saved'),(?,'backup',-2,1,'saved')", (rid, rid))
            got = []
            preview.QUEUE.put((rid, lambda images, total: got.append((images, total))))
            asyncio.run(preview.serve(conn, Client()))
            images, total = got[0]
            self.assertEqual((len(images), total), (5, 7))
            self.assertTrue(images[0].startswith(b"\xff\xd8"))
            preview.remember(conn, rid, total, ["a"])  # ناقص
            self.assertIsNone(preview.cached(conn, rid))
            preview.remember(conn, rid, total, list("abcde"))
            self.assertEqual(preview.cached(conn, rid), (7, list("abcde")))
            conn.close()

    def test_premium_limit_never_shows_whole_file(self):
        self.assertEqual([preview.allowed(n, True) for n in (1, 2, 4, 30)], [0, 1, 2, 5])
        self.assertEqual(preview.allowed(3, False), 3)
