import asyncio
import os
import shutil
import subprocess
import tempfile
import unittest
from types import SimpleNamespace as NS

from swmc import catalog, db, ingest, lexicon, voice

TRANSCRIPT = "خب بچه‌ها امروز درباره سندرم نفروتیک و گلومرولونفریت صحبت می‌کنیم و بعد به نفرون می‌رسیم و ادامه می‌دهیم"


async def no_sleep(_):
    pass


class FakeClient:
    def __init__(self, replies):
        self.replies, self.sent = replies, []
        self.file = NS(size=10, ext=".ogg")

    async def get_messages(self, chat, ids):
        return NS(file=self.file)

    async def download_media(self, message, file):
        open(file, "wb").close()

    async def send_file(self, bot, path, voice_note):
        self.sent.append(bot)
        return NS(id=10)

    async def iter_messages(self, bot, limit, min_id):
        for text, reply_to in self.replies.get(bot, []):
            yield NS(id=11, out=False, message=text, file=None, reply_to_msg_id=reply_to)


class VoiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conn = db.connect(os.path.join(self.tmp.name, "v.db"))
        db.migrate(self.conn)
        folder = catalog.add_folder(self.conn, 1, "ورودی")
        self.rid = ingest.ingest(self.conn, 1, folder, "voice", "v.ogg", "audio/ogg", 10, "k", -1, lambda m: 5)
        self.cut, voice.cut_middle = voice.cut_middle, lambda *a: None

    def tearDown(self):
        voice.cut_middle = self.cut
        self.conn.close()
        self.tmp.cleanup()

    def test_bot_links(self):
        for ref in ("@My_bot", "t.me/My_bot", "https://t.me/My_bot?start=1"):
            self.assertEqual(voice.parse_bot(ref), "@My_bot")
        self.assertRaises(ValueError, voice.parse_bot, "@someperson")

    def test_next_bot_is_tried_and_text_is_classified(self):
        voice.command(self.conn, 1, ["@silent_bot", "@text_bot"])
        client = FakeClient({"@text_bot": [(TRANSCRIPT, 10)]})
        self.assertEqual(voice.next_resource(self.conn, 0), self.rid)
        asyncio.run(voice.process(self.conn, client, self.rid, no_sleep))
        self.assertEqual(client.sent, ["@silent_bot", "@text_bot"])
        status, note = self.conn.execute("SELECT status,note FROM voice_jobs").fetchone()
        self.assertEqual(status, "done")
        self.assertIn("کلیه", note)
        self.assertIsNone(voice.next_resource(self.conn, 1e12))

    def test_late_and_short_replies_are_ignored_then_gives_up(self):
        voice.command(self.conn, 1, ["@text_bot"])
        client = FakeClient({"@text_bot": [(TRANSCRIPT, 3), ("در حال پردازش", 10)]})
        for _ in range(voice.TRIES):
            asyncio.run(voice.process(self.conn, client, self.rid, no_sleep))
        self.assertEqual(self.conn.execute("SELECT status FROM voice_jobs").fetchone()[0], "failed")

    def test_advert_is_not_accepted_as_transcript(self):
        voice.command(self.conn, 1, ["@ad_bot"])
        advert = "برای استفاده از امکانات لطفا ابتدا در کانال ما عضو شوید و سپس دوباره فایل خود را بفرستید"
        asyncio.run(voice.process(self.conn, FakeClient({"@ad_bot": [(advert, 10)]}), self.rid, no_sleep))
        self.assertEqual(self.conn.execute("SELECT status FROM voice_jobs").fetchone()[0], "retry")

    def test_phrases_keep_spaces(self):
        found = lexicon.phrases("استاد: سندرم نفروتیک، و گلومرولونفریت", lexicon.index())
        self.assertIn("سندرم نفروتیک", found)
        self.assertIn("گلومرولونفریت", found)


class ApiTests(unittest.TestCase):
    def setUp(self):
        VoiceTests.setUp(self)
        self.real, voice.HAS_KEY = voice.transcribe.text, True

    def tearDown(self):
        voice.transcribe.text, voice.HAS_KEY = self.real, False
        VoiceTests.tearDown(self)

    def run_voice(self, client, answer):
        def fake(*_):
            if isinstance(answer, Exception):
                raise answer
            return answer

        def cut(source, target, *_):
            open(target, "wb").close()

        voice.cut_middle, voice.transcribe.text = cut, fake
        asyncio.run(voice.process(self.conn, client, self.rid, no_sleep, api=("k", "u")))
        return self.conn.execute("SELECT status,note FROM voice_jobs").fetchone()

    def test_api_needs_no_bot(self):
        client = FakeClient({})
        status, note = self.run_voice(client, TRANSCRIPT)
        self.assertEqual((status, client.sent), ("done", []))
        self.assertIn("کلیه", note)

    def test_outage_keeps_the_file_waiting(self):
        with self.assertRaises(voice.ApiDown):
            self.run_voice(FakeClient({}), ConnectionError("down"))
        self.assertEqual(voice.waiting_count(self.conn), 1)
        self.assertIsNone(self.conn.execute("SELECT * FROM voice_jobs").fetchone())

    def test_bots_take_over_when_api_fails(self):
        voice.command(self.conn, 1, ["@text_bot"])
        client = FakeClient({"@text_bot": [(TRANSCRIPT, 10)]})
        self.assertEqual(self.run_voice(client, ConnectionError("down"))[0], "done")
        self.assertEqual(client.sent, ["@text_bot"])

    def test_audio_sent_as_plain_file_is_found(self):
        with self.conn:
            self.conn.execute("UPDATE resources SET mime_type='application/octet-stream', file_name='a.AMR'")
        self.assertEqual(voice.next_resource(self.conn, 0), self.rid)

    def test_request_shape(self):
        seen = []
        self.assertEqual(self.real("k", "https://x/v1/", "whisper-1", b"abc",
                                   lambda r: seen.append(r) or {"text": " سلام "}), "سلام")
        self.assertEqual(seen[0].full_url, "https://x/v1/audio/transcriptions")
        self.assertIn(b"abc", seen[0].data)


class ParallelTests(unittest.TestCase):
    setUp, tearDown = VoiceTests.setUp, VoiceTests.tearDown

    def test_two_bots_work_at_the_same_time_with_spacing(self):
        other = ingest.ingest(self.conn, 1, 1, "voice2", "w.ogg", "audio/ogg", 10, "k2", -1, lambda m: 6)
        voice.command(self.conn, 1, ["@a_bot", "@b_bot"])
        client = FakeClient({"@a_bot": [(TRANSCRIPT, 10)], "@b_bot": [(TRANSCRIPT, 10)]})
        waits, real = [], asyncio.sleep

        async def fast(seconds):
            waits.append(seconds)
            await real(0)

        async def main():
            task = asyncio.create_task(voice.run_forever(self.conn, client, fast))
            for _ in range(500):
                await real(0.001)
                if self.conn.execute("SELECT COUNT(*) FROM voice_jobs WHERE status='done'").fetchone()[0] == 2:
                    break
            task.cancel()

        asyncio.run(main())
        self.assertEqual(sorted(client.sent), ["@a_bot", "@b_bot"])
        self.assertEqual(voice.waiting_count(self.conn), 0)
        self.assertTrue(any(voice.ACCOUNT_GAP - 1 < w <= voice.ACCOUNT_GAP for w in waits))
        self.assertFalse(voice.pending(self.conn, other))

    def test_silent_bot_is_left_sooner_than_a_processing_one(self):
        count = []

        async def tick(_):
            count.append(1)

        asyncio.run(voice.ask(FakeClient({}), "@a_bot", "x", tick, 60))
        silent = len(count)
        count.clear()
        asyncio.run(voice.ask(FakeClient({"@a_bot": [("در حال پردازش", 10)]}), "@a_bot", "x", tick, 60))
        self.assertGreater(len(count), silent * 2)


@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg نصب نیست")
class CutTests(unittest.TestCase):
    def test_takes_the_middle(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, clip = os.path.join(tmp, "a.wav"), os.path.join(tmp, "c.ogg")
            tone = "aevalsrc='if(between(t,40,80),sin(2000*t),0)':d=120"
            subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", tone, source], check=True)
            voice.cut_middle(source, clip, 30)
            info = subprocess.run(["ffmpeg", "-i", clip, "-af", "volumedetect", "-f", "null", "-"],
                                  capture_output=True, text=True).stderr
            self.assertIn("Duration: 00:00:30", info)
            self.assertNotIn("mean_volume: -91", info)  # تکه از بخش صدادارِ وسط است
