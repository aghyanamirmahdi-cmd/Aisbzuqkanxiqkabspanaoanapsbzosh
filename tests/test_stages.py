import asyncio
import hashlib
import json
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, patch

with patch.dict(sys.modules, {} if "telebot" in sys.modules else {"telebot": MagicMock()}):
    from swmc import admin, api, archive, billing, catalog, db, integrity, library, meta, premium, rebuild, ui
    from swmc import config, events, logsafe, main

from tests import fake_telegram

PRIMARY, BACKUP = -1001, -1002
USER, ADMIN = 5, 1


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.conn = self.new_db("a.db")
        self.folder = catalog.add_folder(self.conn, ADMIN, "داخلی")

    def new_db(self, name):
        conn = db.connect(os.path.join(self.dir, name))
        self.addCleanup(conn.close)
        db.migrate(conn)
        return conn

    def resource(self, title="جزوه قلب", name="h.pdf", publish=True, body=None):
        rid = catalog.add_resource(self.conn, ADMIN, self.folder, title, name,
                                   size_bytes=len(body) if body else None,
                                   sha256=hashlib.sha256(body).hexdigest() if body else None)
        if publish:
            catalog.set_rights(self.conn, ADMIN, rid, "open_license")
            catalog.set_publish(self.conn, ADMIN, rid, "published")
        with self.conn:
            for role, chat in (("primary", PRIMARY), ("backup", BACKUP)):
                self.conn.execute("INSERT INTO archive_objects(resource_id,role,chat_id,message_id,"
                                  "manifest_message_id,status) VALUES(?,?,?,?,?,'verified')",
                                  (rid, role, chat, rid, rid + 100))
            self.conn.execute("INSERT INTO ingestion_jobs(idempotency_key,resource_id,state) VALUES(?,?,'VERIFIED')",
                              (f"k{rid}", rid))
        return rid

    def uid(self, rid):
        return self.conn.execute("SELECT uuid FROM resources WHERE id=?", (rid,)).fetchone()[0]


class RightsAndMetaTests(Base):
    def test_unknown_rights_never_published(self):
        rid = self.resource(publish=False)
        with self.assertRaises(ValueError):
            catalog.set_publish(self.conn, ADMIN, rid, "published")
        self.assertEqual(library.newest(self.conn), [])

    def test_expiry_no_redistribution_and_takedown_hide_the_file(self):
        rid = self.resource()
        meta.record_rights(self.conn, ADMIN, rid, "نامهٔ استاد", True, "2999-01-01")
        self.assertEqual(len(library.newest(self.conn)), 1)
        meta.record_rights(self.conn, ADMIN, rid, "نامهٔ استاد", True, "2000-01-01")
        self.assertEqual(library.newest(self.conn), [])
        meta.record_rights(self.conn, ADMIN, rid, "تمدید شد")
        admin.takedown(self.conn, ADMIN, rid, "درخواست ناشر")
        self.assertEqual(library.newest(self.conn), [])
        self.assertEqual(ui.copies(self.conn, rid)[1], [])

    def test_suggestions_need_approval_and_filters_work(self):
        rid = self.resource("جزوه قلب استاد رضایی ۱۴۰۲")
        found = meta.suggest(self.conn, rid)
        self.assertEqual((found["year"][0], found["author"][0], found["resource_type"][0]),
                         ("1402", "رضایی", "جزوه"))
        self.assertEqual(self.conn.execute("SELECT year FROM resources").fetchone()[0], "")
        meta.set_field(self.conn, ADMIN, rid, "year", "۱۴۰۲")
        meta.set_field(self.conn, ADMIN, rid, "university", "تبریز")
        from swmc import search
        self.assertEqual(len(search.find(self.conn, "تبریز")), 1)
        self.assertEqual(search.find(self.conn, "قلب", filters={"year": "1401"}), [])
        self.assertEqual(len(search.find(self.conn, "قلب", filters={"year": "1402"})), 1)
        with self.assertRaises(ValueError):
            meta.set_field(self.conn, ADMIN, rid, "year", "99")

    def test_versions_and_duplicates(self):
        old = self.resource(body=b"one")
        new = self.resource(body=b"two")  # نام یکسان، محتوای متفاوت
        copy = self.resource("اسم دیگر", "x.pdf", body=b"one")
        self.assertEqual(integrity.duplicates(self.conn, old), [copy])
        self.assertEqual(integrity.duplicates(self.conn, new), [])
        meta.set_version(self.conn, ADMIN, new, old)
        self.assertEqual((meta.version_number(self.conn, new), meta.newer(self.conn, old)), (2, new))
        with self.assertRaises(ValueError):
            meta.set_version(self.conn, ADMIN, old, new)


class MoneyTests(Base):
    def test_payment_is_idempotent_and_refundable(self):
        billing.set_plan(self.conn, ADMIN, "m1", 30, 100, "ماهانه")
        pid = billing.order(self.conn, USER, "m1")
        self.assertEqual(billing.order(self.conn, USER, "m1"), pid)
        self.assertFalse(premium.active(self.conn, USER))
        self.assertTrue(billing.settle(self.conn, ADMIN, pid, "paid", now=1000))
        until = premium.expires(self.conn, USER)
        self.assertFalse(billing.settle(self.conn, ADMIN, pid, "paid", now=2000))
        self.assertEqual(premium.expires(self.conn, USER), until)
        self.assertTrue(billing.settle(self.conn, ADMIN, pid, "refunded", now=3000))
        self.assertEqual(premium.expires(self.conn, USER), 1000)
        self.assertFalse(premium.active(self.conn, USER, now=3000))  # منقضی: دریافت تازه ندارد

    def test_free_quota(self):
        a, b = self.resource(), self.resource("دوم")
        copy = lambda *x: None
        self.assertTrue(ui.deliver(self.conn, a, copy, USER, free_limit=1))
        self.assertFalse(ui.deliver(self.conn, b, copy, USER, free_limit=1))
        premium.grant(self.conn, ADMIN, USER, 1)
        self.assertTrue(ui.deliver(self.conn, b, copy, USER, free_limit=1))


class ApiStageTests(Base):
    def setUp(self):
        super().setUp()
        self.rid = self.resource()
        self.api = api.Api(self.conn, lambda *a: None, {ADMIN})
        self.key = {s: "Bearer " + api.add_client(self.conn, ADMIN, s, ("read", s))[1]
                    for s in ("deliver", "copy", "admin")}

    def call(self, method, path, scope, body=None):
        return self.api.handle(method, "/api/v1" + path, self.key[scope], json.dumps(body).encode())

    def test_scopes_and_new_routes(self):
        uid = self.uid(self.rid)
        for scope in ("deliver", "copy"):  # کلاینت عادی مسیر مدیر را ندارد
            self.assertEqual(self.call("GET", "/admin/storage/health", scope)[0], 403)
            self.assertEqual(self.call("GET", "/jobs/1", scope)[0], 403)
        self.assertEqual(self.call("GET", "/jobs/1", "admin")[1]["state"], "VERIFIED")
        self.assertEqual(self.call("GET", "/admin/storage/health", "admin")[1]["complete"], 1)
        self.assertEqual(self.call("GET", "/catalog/disciplines", "copy")[1]["items"][0]["title"], "داخلی")
        data = self.call("GET", f"/resources/{uid}", "copy")[1]
        self.assertEqual((data["version"], data["origin"]), (1, "بارگذاری مدیر"))
        # ربات جایگزین: بدون ربات اصلی آدرس پیام آرشیو می‌گیرد
        code, found = self.call("POST", f"/resources/{uid}/locations", "copy", {"user_id": 77})
        self.assertEqual((code, [c["chat_id"] for c in found["copies"]]), (200, [PRIMARY, BACKUP]))
        catalog.set_premium(self.conn, ADMIN, self.rid, True)
        self.assertEqual(self.call("POST", f"/resources/{uid}/locations", "copy", {"user_id": 77})[0], 403)
        self.assertEqual(self.call("POST", f"/resources/{uid}/report", "deliver",
                                   {"user_id": 77, "message": "صفحه ندارد"})[0], 200)
        self.assertEqual(self.call("POST", f"/resources/{uid}/report", "deliver", [1])[0], 400)
        self.assertIn("/api/v1/jobs/{id}", api.openapi()["paths"])


class MediaClient:
    def __init__(self, data):
        self.data = data  # chat -> bytes

    async def get_messages(self, chat, ids):
        return NS(file=NS(size=len(self.data[chat])), media=chat) if chat in self.data else None

    async def iter_download(self, chat):
        yield self.data[chat]


class IntegrityTests(Base):
    def check(self, data):
        rid = self.resource(body=b"good")
        integrity.request(self.conn)
        asyncio.run(integrity.serve(self.conn, MediaClient(data)))
        state = self.conn.execute("SELECT state FROM ingestion_jobs WHERE resource_id=?", (rid,)).fetchone()[0]
        return rid, state

    def test_damaged_copy_is_skipped_and_not_verified(self):
        rid, state = self.check({PRIMARY: b"BAD!", BACKUP: b"good"})
        self.assertEqual(state, "MANUAL_REVIEW")
        self.assertEqual([c[0] for c in ui.copies(self.conn, rid)[1]], [BACKUP])
        with self.assertRaises(archive.Permanent):
            asyncio.run(archive.process(self.conn, None, 1, rid, BACKUP))
        integrity.request(self.conn, rid)  # پس از تعمیر
        asyncio.run(integrity.serve(self.conn, MediaClient({PRIMARY: b"good", BACKUP: b"good"})))
        self.assertEqual(len(ui.copies(self.conn, rid)[1]), 2)

    def test_healthy(self):
        self.assertEqual(self.check({PRIMARY: b"good", BACKUP: b"good"})[1], "VERIFIED")


class SecretTests(unittest.TestCase):
    def test_api_hash_and_session_are_redacted(self):
        secret, session = "0f" * 16, "1BVtsOK" + "x" * 40
        logsafe.register(secret, session)
        self.assertEqual(logsafe.redact(f"a {secret} b {session}"), "a *** b ***")


class RebuildTests(Base):
    def test_new_fields_survive_rebuild_from_one_archive(self):
        old, rid = self.resource("قدیم"), self.resource()
        meta.set_field(self.conn, ADMIN, rid, "author", "رضایی")
        meta.set_version(self.conn, ADMIN, rid, old)
        meta.record_rights(self.conn, ADMIN, rid, "نامه", True, "2999-01-01")
        billing.set_plan(self.conn, ADMIN, "m1", 30, 100, "ماهانه")
        sent = []

        class Sink:
            async def send_message(self, chat, text, **_):
                sent.append(NS(id=len(sent) + 1, message=text, out=True))
                return sent[-1]

        asyncio.run(events.publish(self.conn, Sink(), [BACKUP], 100))
        for i in (old, rid):
            text, _ = archive.manifest(self.conn, i, "backup", i)
            sent.append(NS(id=len(sent) + 1, message=text, out=True))

        class History:
            async def iter_messages(self, chat, limit, reverse):
                if chat == PRIMARY:
                    raise ConnectionError("آرشیو اصلی در دسترس نیست")
                for message in sent:
                    yield message

        ordered, manifests, failed = asyncio.run(rebuild.collect(History(), {"primary": PRIMARY, "backup": BACKUP}))
        fresh = self.new_db("b.db")
        self.assertEqual((rebuild.apply(fresh, ordered, manifests), len(failed)), (0, 1))
        row = fresh.execute("SELECT author,supersedes_uuid,rights_status FROM resources WHERE uuid=?",
                            (self.uid(rid),)).fetchone()
        self.assertEqual(row, ("رضایی", self.uid(old), "open_license"))
        self.assertEqual(meta.origin(fresh, 2), "نامه")
        self.assertEqual(billing.plans(fresh), [("m1", 30, 100, "ماهانه")])


class BotTests(Base):
    """دستگیره‌های واقعی main.py و extra.py با تلگرام ساختگی."""

    def setUp(self):
        super().setUp()
        self.rid = self.resource()
        cfg = config.load({"BOT_TOKEN": "123456:" + "a" * 35, "ADMIN_IDS": str(ADMIN), "FREE_DAILY_LIMIT": "5",
                           "PAYMENT_NOTE": "واریز و ارسال رسید"})
        patcher = patch.object(main, "telebot", fake_telegram.module())
        patcher.start()
        self.addCleanup(patcher.stop)
        self.bot = main.build_bot(cfg, self.conn)

    def test_user_journey(self):
        bot = self.bot
        bot.say(USER, "/start")
        bot.press(USER, f"d:{self.rid}")
        self.assertEqual(bot.copied[-1][3], "جزوه قلب")
        self.assertIn(("⚠️ گزارش مشکل", f"rep:{self.rid}"), bot.copied[-1][4])
        self.assertEqual(bot.press(USER, f"fav:{self.rid}"), "⭐ نشان شد.")
        for command in ("/favorites", "/popular", "/new"):
            bot.say(USER, command)
            self.assertIn(f"r:{self.rid}", [d for _, d in bot.sent[-1][2]], command)
        bot.press(USER, f"inf:{self.rid}")
        self.assertIn("نسخه: 1", bot.sent[-1][1])
        bot.press(USER, f"rep:{self.rid}")
        self.assertIn("ثبت شد", bot.say(USER, "صفحهٔ ۳ ندارد"))
        self.assertIn("نتایج", bot.say(USER, "قلب"))  # متن بعدی دوباره جست‌وجو است
        self.assertIn("پیگیری", bot.say(USER, "/request فیزیولوژی"))
        billing.set_plan(self.conn, ADMIN, "m1", 30, 100, "ماهانه")
        bot.say(USER, "/plans")
        bot.press(USER, "buy:m1")
        self.assertIn("واریز و ارسال رسید", bot.sent[-1][1])
        self.assertFalse(premium.active(self.conn, USER))

    def test_library_switch_blocks_handlers(self):
        bot = self.bot
        bot.say(USER, "/library_off")  # غیرمالک
        bot.say(USER, "/start")
        self.assertNotIn("خاموش", bot.sent[-1][1])
        bot.say(ADMIN, "/library_off")
        before = len(bot.sent)
        bot.say(USER, "قلب")
        self.assertEqual(len(bot.sent), before)  # خاموش یعنی ساکت
        self.assertIsNone(bot.press(USER, f"d:{self.rid}"))
        self.assertEqual(bot.copied, [])
        self.assertEqual(bot.press(USER, "md:library:1"), "فقط مالک.")
        bot.press(ADMIN, "md:library:1")
        bot.press(USER, f"d:{self.rid}")
        self.assertEqual(len(bot.copied), 1)

    def test_admin_only(self):
        for data in ("adm:audit", f"dfy:{self.folder}", f"mta:{self.rid}"):
            self.assertEqual(self.bot.press(USER, data), "فقط مدیر.", data)
        before = len(self.bot.sent)
        for text in ("/panel", f"/takedown {self.rid} x", "/setplan a 1 1 x"):
            self.bot.say(USER, text)
        self.assertEqual(len(self.bot.sent), before)
        self.assertEqual(len(library.newest(self.conn)), 1)

    def test_admin_journey(self):
        bot = self.bot
        bot.say(ADMIN, "/panel")
        for page in ("stats", "failed", "reports", "payments", "audit", "pending", "home"):
            self.assertIsNone(bot.press(ADMIN, f"adm:{page}"), page)
        for text in (f"/meta {self.rid} university تبریز", f"/rights {self.rid} نامه | 2999-01-01",
                     "/setplan m1 30 100 طرح ماهانه", "/interval 10", "/verify"):
            self.assertNotIn("⚠️", bot.say(ADMIN, text), text)
        self.assertIn("این‌طور", bot.say(ADMIN, "/meta"))
        self.assertIn("⚠️", bot.say(ADMIN, "/close 99"))
        billing.order(self.conn, USER, "m1")
        self.assertIn("انجام شد", bot.say(ADMIN, "/paid 1"))
        self.assertIn("تغییری نکرد", bot.say(ADMIN, "/paid 1"))
        bot.press(ADMIN, f"mta:{self.rid}")
        bot.press(ADMIN, f"mtk:{self.rid}:resource_type")
        self.assertIn("جزوه", meta.info(self.conn, self.rid).split("نوع: ")[1])
        self.assertIn("1 منبع", bot.say(ADMIN, f"/delfolder {self.folder}"))
        self.assertEqual(len(library.newest(self.conn)), 1)  # بدون تأیید حذف نمی‌شود
        bot.press(ADMIN, f"dfy:{self.folder}")
        self.assertEqual(library.newest(self.conn), [])


if __name__ == "__main__":
    unittest.main()
