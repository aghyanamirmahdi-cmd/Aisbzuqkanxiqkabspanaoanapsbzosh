import asyncio
import os
import tempfile
import unittest
from types import SimpleNamespace as NS

from swmc import catalog, db, ingest, organize, review, ui

DATA = b"pdf"


class FakeClient:
    def __init__(self):
        self.backup, self.albums, self.caption = [], 0, "جزوه فیزیولوژی کلیه دکتر فائلی جلسه سوم"

    async def get_messages(self, chat, ids):
        if isinstance(ids, list):
            return [m for m in self.backup if m.id in ids]
        return NS(message=self.caption, file=NS(size=3))

    async def download_media(self, message, file):
        return DATA

    async def iter_messages(self, chat, limit, search):
        for message in self.backup[::-1]:
            if search in message.message:
                yield message

    async def send_file(self, chat, files, caption):
        self.albums += 1
        sent = [NS(id=100 + len(self.backup) + i, message=c, grouped_id=self.albums) for i, c in enumerate(caption)]
        self.backup += sent
        return sent


class OrganizeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conn = db.connect(os.path.join(self.tmp.name, "o.db"))
        db.migrate(self.conn)
        self.physio = catalog.add_folder(self.conn, 1, "فیزیولوژی")
        self.inbox = catalog.add_folder(self.conn, 1, "ورودی")
        with self.conn:
            self.conn.execute("INSERT INTO sources(ref,folder_id,added_by,chat_id) VALUES('@s',?,1,-500)",
                              (self.inbox,))
        self.real = organize.preview.render, organize.pdftext.head, organize.pdftext.keywords
        organize.preview.render = lambda data: ([b"1", b"2"], 9)
        organize.pdftext.head = lambda data: ""
        organize.pdftext.keywords = lambda data: ""

    def tearDown(self):
        organize.preview.render, organize.pdftext.head, organize.pdftext.keywords = self.real
        self.conn.close()
        self.tmp.cleanup()

    def add(self, title, message_id=7, folder=None, name="file-7.pdf"):
        rid = ingest.ingest(self.conn, 1, folder or self.inbox, title, name, "application/pdf", 3,
                            f"k{message_id}", -1, lambda marker: message_id)
        with self.conn:
            self.conn.execute("UPDATE resources SET source_chat_id=-500, source_message_id=?, sha256=? WHERE id=?",
                              (message_id, f"h{rid}", rid))
            self.conn.execute("UPDATE ingestion_jobs SET state='VERIFIED' WHERE resource_id=?", (rid,))
        return rid

    def row(self, rid):
        return self.conn.execute("SELECT title,node_id,author,university,publish_status FROM resources WHERE id=?",
                                 (rid,)).fetchone()

    def path(self, node):
        return review._path(self.conn, node)

    def run_one(self, rid, client):
        asyncio.run(organize.process(self.conn, client, rid, -2))

    def test_detection_helpers(self):
        self.assertEqual(organize.teacher("جزوه_دکتر_فائلی_جلسه_۲"), "فائلی")
        self.assertEqual(organize.teacher("دکتری تخصصی"), "")
        self.assertEqual(organize.session("پارت ۴"), 4)
        self.assertEqual(organize.session("جلسه دوم"), 2)
        self.assertTrue(organize.generic("file-12.pdf"))
        self.assertFalse(organize.generic("فیزیولوژی کلیه.pdf"))

    def test_existing_file_is_named_foldered_and_previewed_once(self):
        organize.set_university(self.conn, 1, 1, "دانشگاه تهران")
        rid = self.add("file-7")
        client = FakeClient()
        self.assertEqual(organize.next_resource(self.conn, 0), rid)
        self.run_one(rid, client)
        title, node, author, university, status = self.row(rid)
        self.assertIn("دکتر فائلی", title)
        self.assertIn("جلسه 3", title)
        self.assertEqual(self.path(node), "فیزیولوژی / کلیه / دانشگاه تهران / دکتر فائلی")
        self.assertEqual((author, university, status), ("فائلی", "تهران", "draft"))
        self.assertEqual(organize.stored_preview(self.conn, rid), (-2, 9, [100, 101]))
        self.assertIsNone(organize.next_resource(self.conn, 1e12))
        with self.conn:  # دیتابیس از بکاپ قدیمی‌تر: پیام قبلی پیدا می‌شود و دوباره فرستاده نمی‌شود
            self.conn.execute("DELETE FROM preview_archive")
        self.run_one(rid, client)
        self.assertEqual(client.albums, 1)
        self.assertEqual(organize.stored_preview(self.conn, rid)[2], [100, 101])
        # پوشهٔ استاد بدون فایل منتشرشده به کاربر نشان داده نمی‌شود
        self.assertNotIn("تهران", str(ui.folder(self.conn, self.physio)))

    def test_manual_folder_kept_and_published_file_fixed_then_rechecked(self):
        other = catalog.add_folder(self.conn, 1, "متفرقه")
        manual = self.add("نام دستی فیزیولوژی", 1, other)
        published = self.add("file-2", 50)
        catalog.set_publish(self.conn, 1, published, "published")
        for rid in (manual, published):
            self.run_one(rid, FakeClient())
        self.assertEqual(self.row(manual)[:2], ("نام دستی فیزیولوژی", other))
        self.assertTrue(self.path(self.row(published)[1]).startswith("فیزیولوژی"))
        self.assertNotEqual(self.row(published)[0], "file-2")
        self.assertIn("منتشرشده", review.home(self.conn, 1)[0])
        review.action(self.conn, 1, ["ok"])
        self.assertNotIn("منتشرشده", review.home(self.conn, 1)[0])

    def test_missing_subject_folder_is_created_unless_deleted(self):
        client = FakeClient()
        client.caption = "جزوه آناتومی اندام"
        rid = self.add("file-1", 10)
        self.run_one(rid, client)
        self.assertNotEqual(self.row(rid)[1], self.inbox)
        catalog.set_folder_deleted(self.conn, 1, self.physio, True)
        client.caption = "جزوه فیزیولوژی کلیه"
        other = self.add("file-9", 90)
        self.run_one(other, client)
        self.assertNotIn("فیزیولوژی", self.path(self.row(other)[1]).split(" / ")[0])

    def test_neighbor_in_same_set_inherits_subject_and_teacher(self):
        first, second = self.add("file-1", 10), self.add("file-2", 11)
        client = FakeClient()
        self.run_one(first, client)
        client.caption = ""
        self.run_one(second, client)
        self.assertEqual(self.row(second)[1], self.row(first)[1])
        self.assertEqual(self.row(second)[2], "فائلی")
        self.assertNotEqual(self.row(second)[0], self.row(first)[0])

    def test_bulk_approve_skips_withdrawn_duplicates_forbidden_and_changed(self):
        ids = [self.add(f"file-{n}", n * 20) for n in range(1, 6)]
        for rid in ids:
            self.run_one(rid, FakeClient())
        good, withdrawn, forbidden, duplicate, renamed = ids
        catalog.set_publish(self.conn, 1, withdrawn, "withdrawn")
        catalog.set_rights(self.conn, 1, forbidden, "prohibited")
        with self.conn:
            self.conn.execute("UPDATE resources SET sha256=? WHERE id=?", (f"h{good}", duplicate))
        review.home(self.conn, 1)
        catalog._update(self.conn, 0, renamed, "title", "نام تازهٔ دیده‌نشده")
        review.action(self.conn, 1, ["ok"])
        self.assertEqual([self.row(r)[4] for r in ids], ["published", "withdrawn", "draft", "draft", "draft"])
        self.assertRaises(ValueError, review.action, self.conn, 1, ["one", str(withdrawn)])

    def test_pages_bulk_move_and_approve_all(self):
        client = FakeClient()
        for n in range(1, 24):
            self.run_one(self.add(f"file-{n}", n * 20), client)
        text, buttons = review.home(self.conn, 7)
        self.assertIn("23", text)
        self.assertIn("صفحهٔ 1 از 3", str(buttons))
        self.assertIn("صفحهٔ 3 از 3", str(review.action(self.conn, 7, ["p", "2"])[1]))
        target = catalog.add_folder(self.conn, 1, "متفرقه")
        review.action(self.conn, 7, ["mv", str(target)])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM resources WHERE node_id=?", (target,)).fetchone()[0], 3)
        review.action(self.conn, 7, ["all"])
        review.action(self.conn, 7, ["yes"])
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM resources WHERE publish_status='published'").fetchone()[0], 23)

    def filed(self, caption, message_id):
        client = FakeClient()
        client.caption = caption
        rid = self.add(f"file-{message_id}", message_id)
        self.run_one(rid, client)
        return self.path(self.row(rid)[1])

    def test_discipline_then_system(self):
        self.assertEqual(self.filed("جزوه فیزیولوژی خون", 100), "فیزیولوژی / خون")
        self.assertEqual(self.filed("فیزیولوژی کلیه نفرون و گلومرول", 200), "فیزیولوژی / کلیه")
        self.assertEqual(self.filed("پاتولوژی کلیوی", 300), "پاتولوژی / کلیه")
        self.assertEqual(self.filed("جزوه فیزیولوژی", 400), "فیزیولوژی")

    def test_existing_and_system_first_folders_are_reused(self):
        catalog.add_folder(self.conn, 1, "کلیوی", self.physio)
        self.assertEqual(self.filed("فیزیولوژی کلیه", 100), "فیزیولوژی / کلیوی")
        heart = catalog.add_folder(self.conn, 1, "قلب")
        catalog.add_folder(self.conn, 1, "آناتومی", heart)
        self.assertEqual(self.filed("آناتومی قلب", 200), "قلب / آناتومی")

    def test_deleted_system_folder_and_manual_subfolder_respected(self):
        gone = catalog.add_folder(self.conn, 1, "کلیه", self.physio)
        catalog.set_folder_deleted(self.conn, 1, gone, True)
        self.assertEqual(self.filed("فیزیولوژی کلیه", 100), "فیزیولوژی")
        mine = catalog.add_folder(self.conn, 1, "ترم دو", self.physio)
        rid = self.add("فیزیولوژی قلب", 200, mine)
        self.run_one(rid, FakeClient())
        self.assertEqual(self.row(rid)[1], mine)

    def use_ai(self, answer):
        calls = []

        def fake(*args, **kwargs):
            calls.append(args[-1])  # متن فرستاده‌شده
            if isinstance(answer, Exception):
                raise answer
            return dict(answer)

        real, organize.classify.ai_analyze = organize.classify.ai_analyze, fake
        self.addCleanup(setattr, organize.classify, "ai_analyze", real)
        return calls

    def ai_run(self, title, message_id, caption="", notify=None):
        client = FakeClient()
        client.caption = caption
        rid = self.add(title, message_id)
        asyncio.run(organize.process(self.conn, client, rid, -2, ("k", "m", "u"), notify))
        return rid

    def test_ai_decides_folder_type_and_name(self):
        calls = self.use_ai({"subject": "فیزیولوژی", "system": "کلیه", "type": "گزارش کار",
                             "topic": "تغلیظ ادرار", "title_ok": False})
        organize.pdftext.head = lambda data: "متن صفحه اول"
        client = FakeClient()
        client.caption = ""
        rid = self.add("مطالب هفته سوم", 500)
        with self.conn:  # فایلی که خود ربات از منبع جمع کرده، نه آپلود مدیر
            self.conn.execute("UPDATE ingestion_jobs SET idempotency_key='doc:1' WHERE resource_id=?", (rid,))
        asyncio.run(organize.process(self.conn, client, rid, -2, ("k", "m", "u")))
        self.assertEqual(self.path(self.row(rid)[1]), "فیزیولوژی / کلیه / گزارش کار")
        self.assertTrue(self.row(rid)[0].startswith("گزارش کار فیزیولوژی: تغلیظ ادرار"), self.row(rid)[0])
        organize.classify.set_reading(self.conn, 1, False)
        self.ai_run("file-8", 1500, "یادداشت")
        self.assertEqual(calls, ["متن صفحه اول", ""])

    def test_ai_non_study_file_is_kept_apart_and_unticked(self):
        self.use_ai({"subject": "", "system": "", "type": "غیردرسی", "topic": "برنامه امتحانات", "title_ok": True})
        rid = self.ai_run("برنامه امتحان", 500)
        self.assertEqual(self.path(self.row(rid)[1]), "غیردرسی")
        self.assertEqual(review._problem(self.conn, rid), "حدس ضعیف")

    def test_ai_failure_alerts_once_retries_and_reports_recovery(self):
        sent = []
        self.use_ai(OSError("down"))
        ids = [self.ai_run("فیزیولوژی کلیه", n * 100, notify=sent.append) for n in range(1, 6)]
        self.assertEqual(len(sent), 1)
        self.assertIn("⚠️", sent[0])
        self.assertEqual(self.path(self.row(ids[0])[1]), "فیزیولوژی / کلیه")  # قاعده‌ها جایگزین‌اند
        self.assertEqual(organize.next_resource(self.conn, 1e12), ids[0])
        self.use_ai({"subject": "فیزیولوژی", "system": "کلیه", "type": "جزوه", "topic": "", "title_ok": True})
        self.ai_run("فیزیولوژی کلیه", 900, notify=sent.append)
        self.assertIn("✅", sent[-1])
