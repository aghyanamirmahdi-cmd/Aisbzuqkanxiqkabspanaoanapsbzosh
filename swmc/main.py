import asyncio
import io
import logging
import os
import re
import signal
import sqlite3
import tempfile
import threading
import time

import telebot
from dotenv import load_dotenv

from .assistant import actions as assistant_actions, tgsearch as assistant_tgsearch, modelscan as assistant_modelscan, group as assistant_group, account as assistant_account, askchats as assistant_askchats, inbox as assistant_inbox, fulltest as assistant_fulltest, handlers as assistant_handlers, panel as assistant_panel, replies as assistant_replies, ingest as assistant_ingest, memory as assistant_memory, style as assistant_style, training as assistant_training
from . import api, archive, backup, cloud, catalog, classify, collector, config, db, extra, health, ingest, lexicon, library, links, login, logsafe, media, menu, novideo, pdftext, perms, premium, preview, release, rewrite, selftest, status, subsystem_manager, tags, transcribe, ui, organize, voice

log = logging.getLogger("swmc")


def build_bot(cfg, conn, worker=None):
    release.refresh(conn)
    voice.HAS_KEY = bool(cfg.ai_key)
    bot = telebot.TeleBot(cfg.bot_token)
    lock = threading.Lock()
    limiter = status.RateLimit()

    def keyboard(buttons):
        markup = telebot.types.InlineKeyboardMarkup(row_width=1)
        def button(t, d):
            return telebot.types.InlineKeyboardButton(t[:60], callback_data=d, style=ui.style(t, d))

        for row in ui.layout(buttons):
            markup.row(*[button(*pair) for pair in row])
        return markup

    def greet(m, text):
        bot.send_message(m.chat.id, text, reply_markup=menu.reply_keyboard(m.from_user.id in cfg.admin_ids,
                                                                   subsystem_manager.is_owner(cfg, m.from_user.id)))

    def outdated(user_id):
        if user_id in cfg.admin_ids:
            return False
        with lock:
            return release.stale(conn, user_id)

    def ask_restart(chat_id):
        markup = telebot.types.ReplyKeyboardMarkup(resize_keyboard=True)
        markup.row(telebot.types.KeyboardButton("/start"))
        bot.send_message(chat_id, release.NOTICE, reply_markup=markup)

    session = os.environ.get("ASSISTANT_SESSION_STRING", "").strip()
    account = None
    if session and session != cfg.session_string and cfg.api_id:
        logsafe.register(session)
        account = assistant_account.Account(cfg, session)
    elif session:
        log.warning("ASSISTANT_SESSION_STRING نادیده گرفته شد: باید جدا از آرشیو باشد و API_ID تنظیم شده باشد")
    # پیش از دستگیره‌های متن: همهٔ پیام‌های گروه را می‌بیند
    learner = assistant_group.register(bot, cfg, conn, lock, account=account)
    senders = assistant_handlers.register(bot, cfg, conn, lock, account)
    find = assistant_tgsearch.register(bot, cfg, conn, lock, account)
    # پیش از replies: «نیلا، به علی بگو…» دستور است نه گپ
    bot.assistant_tick = assistant_actions.register(bot, telebot.types, cfg, conn, lock, account)
    from_account = assistant_replies.register(bot, telebot.types, cfg, conn, lock, senders, find=find)
    login.register(bot, telebot, cfg, command="login_assistant", prefix="la:", variable="ASSISTANT_SESSION_STRING",
                   allowed=lambda user: subsystem_manager.is_owner(cfg, user), existing=bool(session))
    if account:
        account.listen(from_account, learner=learner,
                       watcher=assistant_inbox.watcher(bot, cfg, conn, lock))
    assistant_memory.register(bot, cfg, conn, lock)
    assistant_ingest.register(bot, cfg, conn, lock)
    assistant_fulltest.register(bot, cfg, conn, lock, account)
    assistant_askchats.register(bot, cfg, conn, lock, account)
    assistant_panel.register(bot, telebot.types, cfg, conn, lock, account is not None)
    assistant_style.register(bot, telebot.types, cfg, conn, lock)
    assistant_modelscan.register(bot, telebot.types, cfg, conn, lock)
    assistant_training.register(bot, telebot.types, cfg, conn, lock)
    subsystem_manager.register(bot, telebot.types, cfg, conn, lock)  # پیش از همه

    # این دو دستگیره باید پیش از همه ثبت شوند
    @bot.message_handler(content_types=["text", "document", "video", "video_note", "animation", "audio", "voice",
                                        "photo", "sticker", "contact", "location"], chat_types=["private"],
                         func=lambda m: (m.text or "").split()[:1] != ["/start"] and outdated(m.from_user.id))
    def stopped(m):
        ask_restart(m.chat.id)

    @bot.callback_query_handler(func=lambda c: c.message is not None and c.message.chat.type == "private"
                                and outdated(c.from_user.id))
    def stopped_button(c):
        bot.answer_callback_query(c.id, "ربات به‌روزرسانی شد. /start را بزنید.", show_alert=True)
        ask_restart(c.message.chat.id)

    @bot.message_handler(commands=["forceupdate"], chat_types=["private"], func=lambda m: m.from_user.id in cfg.admin_ids)
    def force_update(m):
        with lock:
            release.force(conn)
        bot.send_message(m.chat.id, "✅ کاربران در اولین کار بعدی باید /start بزنند.")

    @bot.message_handler(commands=["start"], chat_types=["private"])
    def start(m):
        searches.pop(m.from_user.id, None)
        with lock, conn:
            release.seen(conn, m.from_user.id)
            view = ui.folder(conn)
            commands = menu.commands_for(conn, cfg, m.from_user.id)
        menu.publish(bot, commands, m.from_user.id)
        greet(m, "👋 خوش آمدید!\nنام درس، موضوع یا فایل را بنویسید تا پیدایش کنم؛ یا از فهرست زیر انتخاب کنید.")
        bot.send_message(m.chat.id, view[0], reply_markup=keyboard(view[1]))

    @bot.message_handler(commands=["health"], chat_types=["private"])
    def show_health(m):
        if m.from_user.id in cfg.admin_ids:
            with lock:
                text = health.report(health.check(conn, cfg)) + f"\n🧬 نسخهٔ کد: {release._code()}"
                archives = [cfg.chats["ARCHIVE_PRIMARY_CHAT_ID"], cfg.chats["ARCHIVE_BACKUP_CHAT_ID"]]
                text += f"\n📝 پیام قدیمیِ در صف بازنویسی: {rewrite.left(conn, archives)}"
            bot.send_message(m.chat.id, text)

    @bot.message_handler(commands=["aimodels", "aimodel", "aitest", "airead"], chat_types=["private"],
                         func=lambda m: m.from_user.id in cfg.admin_ids)
    def ai_check(m):
        command, *args = m.text.split()
        if not cfg.ai_key:
            return bot.send_message(m.chat.id, "کلید تنظیم نشده. GAPGPT_API_KEY را بگذارید و ربات را ری‌استارت کنید.")
        with lock:
            model = classify.current_model(conn, cfg.ai_model)
        if command.split("@")[0] == "/aimodel":
            if not args:
                return bot.send_message(m.chat.id, f"مدل فعلی: {model}\nتغییر: /aimodel نام‌مدل")
            try:
                with lock:
                    classify.set_model(conn, m.from_user.id, args[0])
            except ValueError as error:
                return bot.send_message(m.chat.id, f"❌ {error}")
            return bot.send_message(m.chat.id, f"✅ مدل: {args[0]}\nبرای اطمینان /aitest را بزنید.")
        if command.split("@")[0] == "/airead":
            with lock:
                if args and args[0] in ("on", "off"):
                    classify.set_reading(conn, m.from_user.id, args[0] == "on")
                state = "روشن" if classify.reads_content(conn) else "خاموش"
            return bot.send_message(m.chat.id, f"خواندن متن PDF با مدل: {state}\nتغییر: /airead on یا /airead off")
        bot.send_message(m.chat.id, "⏳ در حال بررسی…")
        if command.startswith("/aimodels"):
            replies = classify.list_report(cfg.ai_key, cfg.ai_url, " ".join(args))
        else:
            replies = [classify.test_report(cfg.ai_key, args[0] if args else model,
                                            organize.SUBJECTS, organize.SYSTEMS, cfg.ai_url)]
        for text in replies:
            bot.send_message(m.chat.id, text)

    searches = {}  # عبارت و فیلترهای هر کاربر؛ در callback جا نمی‌شوند

    def open_library(m):
        searches.pop(m.from_user.id, None)
        with lock:
            view = ui.folder(conn)
        bot.send_message(m.chat.id, view[0], reply_markup=keyboard(view[1]))

    def open_search(m):
        searches.pop(m.from_user.id, None)
        bot.send_message(m.chat.id, "🔎 عبارت جست‌وجو را بفرستید.")

    def open_help(m):
        with lock:
            commands = menu.commands_for(conn, cfg, m.from_user.id)
        greet(m, menu.help_text(commands))

    login.register(bot, telebot, cfg, worker)
    # پیش از همهٔ دستگیره‌های متن، تا دکمه‌های کنار کیبورد متنِ جست‌وجو حساب نشوند
    ask_university = extra.register(bot, conn, lock, cfg, keyboard,
                                    {menu.LIBRARY: open_library, menu.SEARCH: open_search, menu.HELP: open_help})  # پیش از دستگیرهٔ عمومی متن و دکمه

    primary = cfg.chats["ARCHIVE_PRIMARY_CHAT_ID"]

    def is_admin(m):
        return m.from_user.id in cfg.admin_ids

    def is_staff(m):
        if is_admin(m):
            return True
        with lock:
            return perms.is_folder_admin(conn, m.from_user.id)

    def may_edit(user_id, node_id):  # با lock گرفته‌شده فراخوانی شود
        return user_id in cfg.admin_ids or (node_id is not None and perms.is_folder_admin(conn, user_id, node_id))

    @bot.message_handler(commands=["addadmin", "deladmin", "admins"], chat_types=["private"], func=is_admin)
    def admin_command(m):
        command, *args = m.text.split()
        try:
            with lock:
                if command != "/admins":
                    perms.set_folder_admin(conn, m.from_user.id, int(args[0]), int(args[1]), command == "/addadmin")
                reply = perms.listing(conn)
            if command != "/admins":  # منوی فرد همان لحظه به‌روز می‌شود
                with lock:
                    commands = menu.commands_for(conn, cfg, int(args[0]))
                menu.publish(bot, commands, int(args[0]))
        except (IndexError, ValueError):
            reply = "مثال: /addadmin آیدی‌کاربر شماره‌پوشه"
        except LookupError as error:
            reply = f"⚠️ {error}"
        bot.send_message(m.chat.id, reply)

    @bot.message_handler(commands=["addfolders"], chat_types=["private"], func=is_admin)
    def add_many_folders(m):
        """/addfolders: همهٔ درس‌ها. یا هر نام در یک خط؛ «/addfolders 3» سپس خط‌ها = زیرپوشه‌های ۳"""
        first, *lines = m.text.split("\n")
        args = first.split(maxsplit=1)[1:]
        parent = None
        if args and args[0].strip().isdigit():
            parent = int(args[0])
        else:
            lines = args + lines
        try:
            with lock:
                made, skipped = catalog.add_folders(conn, m.from_user.id, lines or catalog.SUBJECTS, parent)
            reply = "\n".join(f"{i} 📁 {title}" for i, title in made) or "پوشهٔ تازه‌ای ساخته نشد."
            if skipped:
                reply += f"\n({skipped} پوشه از قبل بود)"
        except (LookupError, ValueError) as error:
            reply = f"⚠️ {error}"
        bot.send_message(m.chat.id, reply[:4000])

    @bot.message_handler(commands=["addfolder"], chat_types=["private"], func=is_staff)
    def add_folder(m):
        """/addfolder عنوان   یا   /addfolder 3 عنوان (زیرپوشهٔ ۳)"""
        match = re.fullmatch(r"/addfolder(?:\s+([0-9]+))?\s+(.+)", m.text.strip())
        if not match:
            return bot.send_message(m.chat.id, "مثال: /addfolder آناتومی")
        parent = int(match[1]) if match[1] else None
        try:
            with lock:
                if not may_edit(m.from_user.id, parent):
                    raise ValueError("فقط زیر پوشهٔ خودتان می‌توانید پوشه بسازید.")
                folder = catalog.add_folder(conn, m.from_user.id, match[2], parent)
        except (LookupError, ValueError) as error:
            return bot.send_message(m.chat.id, str(error))
        bot.send_message(m.chat.id, f"✅ پوشه {folder} ساخته شد.")

    @bot.message_handler(commands=["folders", "jobs"], chat_types=["private"], func=is_staff)
    def listing(m):
        if m.text.startswith("/jobs") and not is_admin(m):
            return
        sql = ("SELECT id, title FROM nodes WHERE deleted_at IS NULL ORDER BY id DESC LIMIT 40"
               if m.text.startswith("/folders") else
               "SELECT id, state, COALESCE(error,'') FROM ingestion_jobs ORDER BY id DESC LIMIT 10")
        with lock:
            rows = conn.execute(sql).fetchall()
        bot.send_message(m.chat.id, "\n".join(" | ".join(map(str, r))[:150] for r in rows) or "خالی است")

    @bot.message_handler(content_types=["document", "video", "video_note", "animation", "audio", "voice"], chat_types=["private"], func=is_staff)
    def upload(m):
        document = m.document if m.content_type == "document" else None
        if m.content_type in ("video", "video_note", "animation") or (
                document and media.is_video(document.mime_type, document.file_name)):
            return bot.send_message(m.chat.id, "⚠️ " + media.REFUSED)
        match = re.fullmatch(r"([0-9]+)(?:\s+(.+))?", (m.caption or "").strip(), re.S)
        if not primary or not match:
            return bot.send_message(m.chat.id, "کپشن: شمارهٔ پوشه و عنوان. آرشیو اصلی هم باید تنظیم باشد.")
        item = getattr(m, m.content_type)
        name = getattr(item, "file_name", None) or f"{m.content_type}-{m.message_id}" + (
            ".ogg" if m.content_type == "voice" else "")
        try:
            with lock:
                if not may_edit(m.from_user.id, int(match[1])):
                    return bot.send_message(m.chat.id, "❌ به این پوشه دسترسی ندارید.")
                rid = ingest.ingest(
                    conn, m.from_user.id, int(match[1]), tags.title_from(match[2]) or name, name, item.mime_type, item.file_size,
                    f"tg:{m.chat.id}:{m.message_id}", primary,
                    lambda marker: bot.copy_message(primary, m.chat.id, m.message_id, caption=marker).message_id,
                    tags.extract(match[2]))
        except Exception as error:
            log.warning("upload failed: %s", logsafe.redact(error))
            return bot.send_message(m.chat.id, "❌ ثبت نشد. شمارهٔ پوشه و دسترسی ربات به آرشیو را بررسی کنید.")
        if rid:
            bot.send_message(m.chat.id, f"📥 منبع {rid} در صف آرشیو است. پس از تأیید آرشیو، مدیر اصلی آن را از /pending منتشر می‌کند.")

    @bot.message_handler(commands=["pending"], chat_types=["private"], func=is_admin)
    def show_pending(m):
        with lock:
            text, buttons = ui.pending(conn)
        bot.send_message(m.chat.id, text, reply_markup=keyboard(buttons))

    def suggest(rid, actor):
        with lock:
            title, name = conn.execute("SELECT title,file_name FROM resources WHERE id=?", (rid,)).fetchone()
            options = classify.folders(conn)
            picks = classify.local(conn, rid)
            percent = list(classify.chances(conn, rid).items())[:3]
            model = classify.current_model(conn, cfg.ai_model) if cfg.ai_key else ""
        reason = ""
        if cfg.ai_key:
            try:  # بیرون از lock تا ربات منتظر شبکه نماند
                found = classify.ai(cfg.ai_key, model, title, name, options, url=cfg.ai_url)
                if found:
                    picks = [found[0]] + [p for p in picks if p != found[0]][:2]
                    reason = f"\nهوش مصنوعی: {options[found[0]]}\n{found[1]}"
            except Exception as error:
                log.warning("ai: %s", logsafe.redact(error))
                reason = "\n⚠️ هوش مصنوعی پاسخ نداد؛ پیشنهاد ساده:"
        text = f"پیشنهاد پوشه برای «{title}»:{reason}" if picks else f"پیشنهادی پیدا نشد.{reason}"
        if percent:
            text += "\n📊 " + "، ".join(f"{subject} {value:.0f}٪" for subject, value in percent)
        buttons = [(f"📁 {options[p]}", f"v:{rid}:{p}") for p in picks]
        return text, buttons + [("⬅️ بازگشت", f"m:{rid}")]

    waiting = set()  # (کاربر، منبع): دوبار زدن دکمه دو درخواست نسازد

    def send_preview(rid, user_id, chat_id, photos, total):
        """photos: بایت‌های JPEG یا file_id ذخیره‌شده."""
        with lock:
            visible = ui.copies(conn, rid)[1]  # شاید در این فاصله پس گرفته شده باشد
            locked = user_id not in cfg.admin_ids and ui.locked(conn, rid, user_id)
        count = preview.allowed(total, locked)
        if not visible or not photos or not count:
            return bot.send_message(chat_id, "پیش‌نمایش این فایل در دسترس نیست.")
        ids = []
        for number, photo in enumerate(photos[:count], 1):
            sent = bot.send_photo(chat_id, photo, caption=f"صفحهٔ {number} از {total}")
            ids.append(sent.photo[-1].file_id)
        with lock:
            preview.remember(conn, rid, total, ids)

    def send_stored(rid, user_id, chat_id):
        """پیش‌نمایشِ از پیش ساخته‌شده در گروه پشتیبان؛ False یعنی باید ساخته شود."""
        with lock:
            found = organize.stored_preview(conn, rid)
            visible = ui.copies(conn, rid)[1]
            locked = user_id not in cfg.admin_ids and ui.locked(conn, rid, user_id)
        if not found or not visible:
            return False
        chat, total, ids = found
        count = preview.allowed(total, locked)
        if not count:
            return False
        try:
            bot.copy_messages(chat_id, chat, ids[:count], remove_caption=True)
        except Exception as error:
            log.warning("preview stored: %s", logsafe.redact(error))
            return False
        bot.send_message(chat_id, f"👆 {count} صفحهٔ اول از {total}")
        return True

    def show_preview(rid, user_id, chat_id):
        if send_stored(rid, user_id, chat_id):
            return None
        with lock:
            saved = preview.cached(conn, rid)
        if saved:
            try:
                send_preview(rid, user_id, chat_id, saved[1], saved[0])
                return None
            except Exception as error:  # مثلاً توکن ربات عوض شده: دوباره ساخته می‌شود
                log.warning("preview cache: %s", logsafe.redact(error))
        if worker is None or not worker.is_alive():
            return "پیش‌نمایش فعلاً در دسترس نیست."
        if (user_id, rid) in waiting:
            return "در حال آماده‌سازی است…"
        waiting.add((user_id, rid))

        def done(images, total):
            try:
                send_preview(rid, user_id, chat_id, images, total)
            finally:
                waiting.discard((user_id, rid))

        preview.QUEUE.put((rid, done))
        bot.send_message(chat_id, "⏳ پیش‌نمایش در حال آماده‌سازی است…")

    @bot.callback_query_handler(func=lambda c: c.message is not None and c.message.chat.type == "private")
    def clicked(c):
        kind, *rest = c.data.split(":")
        note = None
        try:
            view = None
            if kind in ("q", "k", "in"):
                with lock:
                    state = searches.setdefault(c.from_user.id, {})
                    if kind == "k":
                        state["kind"] = rest[0] or None
                    elif kind == "in":
                        state["folder"] = None
                    if "query" not in state:  # پس از راه‌اندازی مجدد
                        return bot.answer_callback_query(c.id, "عبارت را دوباره بفرستید.", show_alert=True)
                    view = ui.results(conn, state["query"], int(rest[0]) if kind == "q" else 0,
                                      state.get("folder"), state.get("kind"))
            elif kind == "rq":
                with lock:
                    query = searches.get(c.from_user.id, {}).get("query")
                    if not query:
                        note = "عبارت را دوباره بفرستید."
                    else:
                        try:
                            number = library.report(conn, c.from_user.id, "request", query)
                            note = f"✅ درخواست ثبت شد. شمارهٔ پیگیری: {number}"
                        except ValueError as error:
                            note = str(error)
            elif kind == "o":
                searches[c.from_user.id] = {"folder": int(rest[0])}
                note = "عبارت جست‌وجو در این پوشه را بفرستید."
                bot.send_message(c.message.chat.id, note)
            elif kind == "f":
                with lock:
                    view = ui.folder(conn, int(rest[0]) or None, int(rest[1]))
            elif kind in ("r", "d", "w"):
                rid = int(rest[0])
                with lock:
                    title, found = ui.copies(conn, rid)
                    card = kind == "r" and preview.available(conn, rid)
                    if not found:
                        note = "این فایل فعلاً در دسترس نیست."
                    elif not card and not limiter.allow(c.from_user.id):
                        note = "کمی صبر کنید."
                if note:
                    pass
                elif card:
                    bot.send_message(c.message.chat.id, f"📄 {title or 'فایل'}", reply_markup=keyboard(
                        [("⬇️ دریافت فایل", f"d:{rid}"), ("👁 پیش‌نمایش ۵ صفحهٔ اول", f"w:{rid}"),
                         ("⭐ نشان کردن / برداشتن", f"fav:{rid}")]))
                elif kind == "w":
                    note = show_preview(rid, c.from_user.id, c.message.chat.id)
                else:
                    with lock:
                        admin = c.from_user.id in cfg.admin_ids
                        if not admin and ui.locked(conn, rid, c.from_user.id):
                            note = "⭐ ویژهٔ مشترکان است. /plans را ببینید."
                        elif not admin and library.quota_left(conn, c.from_user.id, cfg.free_daily_limit) == 0:
                            note = "سهمیهٔ امروز تمام شده است. /plans را ببینید."
                        elif not ui.deliver(conn, rid, lambda chat, mid, caption: bot.copy_message(
                                c.message.chat.id, chat, mid, caption=caption,
                                reply_markup=keyboard(extra.file_actions(rid))),
                                c.from_user.id, admin, cfg.free_daily_limit):
                            note = "این فایل فعلاً در دسترس نیست."
            elif kind == "c" and c.from_user.id in cfg.admin_ids:
                view = suggest(int(rest[0]), c.from_user.id)
            elif kind == "v" and c.from_user.id in cfg.admin_ids:
                with lock:
                    catalog.move_resource(conn, c.from_user.id, int(rest[0]), int(rest[1]))
                    view = ui.manage(conn, int(rest[0]))
                note = "منتقل شد."
            elif kind in ("m", "s", "p", "g") and c.from_user.id in cfg.admin_ids:
                with lock:
                    view = ui.admin_action(conn, c.from_user.id, c.data)
            if view:
                bot.edit_message_text(view[0], c.message.chat.id, c.message.message_id,
                                      reply_markup=keyboard(view[1]))
        except Exception as error:  # داده‌ی دکمهٔ قدیمی یا ویرایش تکراری
            log.info("callback: %s", logsafe.redact(error))
        bot.answer_callback_query(c.id, note, show_alert=bool(note))

    @bot.message_handler(commands=["selftest"], chat_types=["private"], func=is_admin)
    def run_selftest(m):
        def say(lines):
            bot.send_message(m.chat.id, "\n".join(lines)[:4000])

        say(["⏳ آزمایش شروع شد…"])
        with lock:
            out = [health.report(health.check(conn, cfg)), selftest.unit_tests()]
        me = bot.get_me().id
        for key, chat in cfg.chats.items():
            if key == "BACKUP_CHAT_ID" or not chat:
                continue
            try:
                status = bot.get_chat_member(chat, me).status
                out.append(selftest.line(status in ("member", "administrator", "creator"), f"ربات در {key}", status))
            except Exception as error:
                out.append(selftest.line(False, f"ربات در {key}", logsafe.redact(error)[:150]))
        ready = worker is not None and worker.is_alive()
        out.append(selftest.line(ready, "Worker آرشیو", "" if ready else "خاموش است؛ API، گروه‌ها و login را ببینید"))
        payload = os.urandom(64 * 1024)
        copied = None
        try:
            file = io.BytesIO(payload)
            file.name = "selftest.bin"
            sent = bot.send_document(m.chat.id, file)
            copied = bot.copy_message(primary, m.chat.id, sent.message_id, caption="swmc-selftest").message_id
            bot.copy_message(m.chat.id, primary, copied)
            bot.delete_message(m.chat.id, sent.message_id)
            out.append(selftest.line(True, "ربات: کپی به آرشیو و تحویل به کاربر"))
        except Exception as error:
            out.append(selftest.line(False, "ربات: کپی و تحویل", logsafe.redact(error)[:150]))
        say(out)

        def done(report):
            if copied:
                try:
                    bot.delete_message(primary, copied)
                except Exception:
                    report.append("⚠️ پیام آزمایشی آرشیو اصلی را دستی پاک کنید")
            say(["نتیجهٔ اکانت آرشیو:"] + report)

        if ready and copied:
            selftest.QUEUE.put((copied, payload, done))
        elif copied:
            done([selftest.line(False, "آزمایش اکانت", "Worker خاموش است")])

    @bot.message_handler(commands=["myid"], chat_types=["private"])
    def my_id(m):
        with lock:
            vip = premium.active(conn, m.from_user.id)
        bot.send_message(m.chat.id, f"آیدی شما: {m.from_user.id}\nاشتراک ویژه: {'فعال' if vip else 'غیرفعال'}")

    @bot.message_handler(commands=["status", "retry", "grant", "rename", "move", "restorefolder"],
                         chat_types=["private"], func=is_staff)
    def manage_command(m):
        command, *args = m.text.split(maxsplit=2)
        actor = m.from_user.id
        try:
            with lock:
                if actor not in cfg.admin_ids and not (
                        command == "/rename" and may_edit(actor, int(args[0]))):
                    reply = "این کار فقط با مدیر اصلی است."
                elif command == "/status":
                    reply = status.report(conn)
                elif command == "/retry":
                    reply = "در صف قرار گرفت." if status.retry(conn, int(args[0])) else "چنین job خطاداری نیست."
                elif command == "/grant":
                    until = premium.grant(conn, actor, int(args[0]), int(args[1]))
                    reply = "✅ فعال شد." if until else "اشتراک لغو شد."
                else:
                    node = int(args[0])
                    if command == "/rename":
                        catalog.rename_folder(conn, actor, node, args[1])
                    elif command == "/move":
                        catalog.move_folder(conn, actor, node, int(args[1]) or None)
                    else:
                        catalog.set_folder_deleted(conn, actor, node, False)
                    reply = "✅ انجام شد."
        except IndexError:
            reply = f"این‌طور بنویسید:\n{menu.USAGE.get(command[1:], command)}"
        except (LookupError, ValueError) as error:
            reply = f"⚠️ {error}"
        bot.send_message(m.chat.id, reply)

    @bot.message_handler(commands=["addsource", "sources", "delsource"], chat_types=["private"], func=is_admin)
    def source_command(m):
        command, *args = m.text.split()
        added = None
        try:
            with lock:
                if command == "/addsource":
                    mode = {"": collector.NEW, "all": collector.ALL, "like": collector.LIKE}.get(" ".join(args[2:]))
                    if mode is None:
                        raise ValueError("آخر دستور فقط all یا like می‌تواند باشد")
                    added = collector.add_source(conn, m.from_user.id, args[0], int(args[1]), mode)
                elif command == "/delsource":
                    collector.remove_source(conn, m.from_user.id, int(args[0]))
                reply = collector.listing(conn)
        except IndexError:
            reply = "مثال: /addsource @channel 1   (برای فایل‌های قدیمی هم: all در آخر)"
        except sqlite3.IntegrityError:
            reply = "این منبع قبلاً ثبت شده است."
        except (LookupError, ValueError) as error:
            reply = f"⚠️ {error}"
        bot.send_message(m.chat.id, reply)
        if added:
            ask_university(m.chat.id, m.from_user.id, added)

    @bot.message_handler(commands=["tag", "untag", "tags"], chat_types=["private"], func=is_admin)
    def tag_command(m):
        command, *args = m.text.split()
        try:
            with lock:
                if command == "/tag":
                    tags.set_rule(conn, m.from_user.id, args[0], int(args[1]))
                elif command == "/untag":
                    tags.set_rule(conn, m.from_user.id, args[0])
                reply = tags.listing(conn)
        except IndexError:
            reply = "مثال: /tag #قلب 3"
        except (LookupError, ValueError) as error:
            reply = f"⚠️ {error}"
        bot.send_message(m.chat.id, reply)

    @bot.message_handler(commands=["syn", "unsyn", "syns"], chat_types=["private"], func=is_admin)
    def synonym_command(m):
        command, _, rest = m.text.partition(" ")
        try:
            with lock:
                if command == "/syn":
                    term, like = rest.split("=", 1)
                    lexicon.add(conn, m.from_user.id, term, like)
                elif command == "/unsyn":
                    lexicon.remove(conn, m.from_user.id, rest)
                reply = lexicon.listing(conn)
        except ValueError:
            reply = "مثال: /syn نفرولوژی = کلیه"
        except LookupError as error:
            reply = f"⚠️ {error}"
        bot.send_message(m.chat.id, reply[:4000])

    @bot.message_handler(commands=["voicebot"], chat_types=["private"], func=is_admin)
    def voice_command(m):
        try:
            with lock:
                reply = voice.command(conn, m.from_user.id, m.text.split()[1:])
        except IndexError:
            reply = "مثال: /voicebot time 60"
        except ValueError as error:
            reply = f"⚠️ {error}"
        bot.send_message(m.chat.id, reply[:4000])

    @bot.message_handler(commands=["aivoice"], chat_types=["private"], func=is_admin)
    def ai_voice(m):
        args = m.text.split()[1:]
        try:
            if args != ["test"]:
                with lock:
                    reply = voice.api_command(conn, m.from_user.id, args)
                return bot.send_message(m.chat.id, reply)
            source = getattr(m, "reply_to_message", None)
            item = source and (source.voice or source.audio or source.document)
            if not cfg.ai_key or not item:
                return bot.send_message(m.chat.id, "کلید را تنظیم کنید و /aivoice test را روی یک ویس ریپلای کنید.")
            if (item.file_size or 0) > 20 * 1024 * 1024:
                return bot.send_message(m.chat.id, "برای آزمایش، فایل زیر ۲۰ مگابایت بفرستید.")
            bot.send_message(m.chat.id, "⏳ در حال تبدیل…")
            with lock:
                model, seconds = voice.api_model(conn), voice.clip_seconds(conn)
            with tempfile.TemporaryDirectory() as folder:
                raw, clip = os.path.join(folder, "source"), os.path.join(folder, "clip.mp3")
                with open(raw, "wb") as file:
                    file.write(bot.download_file(bot.get_file(item.file_id).file_path))
                voice.cut_middle(raw, clip, seconds)
                with open(clip, "rb") as file:
                    text = transcribe.text(cfg.ai_key, cfg.ai_url, model, file.read())
            reply = f"✅ {model}:\n{text}" if text else "⚠️ متنی برنگشت."
        except (IndexError, ValueError) as error:
            reply = f"⚠️ {error}"
        except Exception as error:
            reply = f"❌ {type(error).__name__}: {logsafe.redact(error)[:300]}"
        bot.send_message(m.chat.id, reply[:4000])

    @bot.message_handler(commands=["apiclient", "apiclients", "apirevoke"], chat_types=["private"], func=is_admin)
    def api_command(m):
        command, *args = m.text.split()
        try:
            with lock:
                if command == "/apiclient":
                    if not set(args[1:]) <= set(api.SCOPES):
                        raise ValueError("دسترسی‌ها: " + " ".join(api.SCOPES))
                    scopes = tuple(dict.fromkeys(["read", *args[1:]]))
                    cid, key = api.add_client(conn, m.from_user.id, args[0], scopes)
                    reply = f"کلاینت {cid} ساخته شد. کلید فقط همین یک بار نشان داده می‌شود؛ پس از ذخیره پیام را پاک کنید:\n{key}"
                else:
                    if command == "/apirevoke":
                        api.revoke(conn, m.from_user.id, int(args[0]))
                    reply = api.listing(conn)
        except IndexError:
            reply = "مثال: /apiclient mybot deliver copy admin   |   /apirevoke 1"
        except (LookupError, ValueError) as error:
            reply = f"⚠️ {error}"
        bot.send_message(m.chat.id, reply)

    @bot.message_handler(commands=["search"], chat_types=["private"])
    def ask_search(m):
        open_search(m)

    @bot.message_handler(commands=["help"], chat_types=["private"])
    def show_help(m):
        open_help(m)

    @bot.message_handler(content_types=["text"], chat_types=["private"])
    def find(m):
        if m.text.startswith("/"):
            return
        with lock:
            state = searches.setdefault(m.from_user.id, {})
            state["query"] = m.text[:100]
            text, buttons = ui.results(conn, state["query"], 0, state.get("folder"), state.get("kind"))
        bot.send_message(m.chat.id, text, reply_markup=keyboard(buttons))

    return bot


def maintain_library(conn):
    """نگه‌داری هنگام راه‌اندازی؛ با کتابخانهٔ خاموش به داده‌هایش دست نمی‌زند."""
    if not subsystem_manager.enabled(conn, "library"):
        return
    links.clean_existing(conn)
    catalog.default_rights_once(conn)
    known = {word for term in lexicon.index(conn) for word in term.split()}
    catalog.repair_keywords_once(conn, lambda value: pdftext.repair(value, known))
    novideo.hide(conn)  # حذف کامل از آرشیو را Worker انجام می‌دهد


def run():
    load_dotenv()
    logsafe.setup()
    cfg = config.load()
    logsafe.register(cfg.api_hash, cfg.session_string, cfg.phone, cfg.password)
    if os.environ.get("PORT"):  # سرویس وب رایگان: باید به درگاه پاسخ داد
        cloud.health_server(int(os.environ["PORT"]))
    if cfg.session_string:
        # در Deploy تازه، نسخهٔ قبلی باید آخرین بکاپ را بفرستد و خاموش شود؛ دو اتصال هم‌زمان Session را باطل می‌کند
        time.sleep(int(os.environ.get("STARTUP_DELAY") or 0))
        asyncio.run(backup.restore_on_start(cfg))
    conn = db.connect(cfg.db_path)
    if 0 < db.version(conn) < len(db.MIGRATIONS):  # نسخهٔ امن پیش از ارتقا
        safety = sqlite3.connect(f"{cfg.db_path}.v{db.version(conn)}.bak")
        conn.backup(safety)
        safety.close()
    db.migrate(conn)
    maintain_library(conn)
    log.info("version: %s", release._code())
    log.info("health: %s", health.check(conn, cfg))
    worker = None
    if cfg.api_id and all(cfg.chats.values()):
        worker = threading.Thread(target=archive.serve, args=(cfg,), daemon=True)
        worker.start()

        def shutdown(*_):
            archive.STOP.set()
            worker.join(25)
            os._exit(0)

        signal.signal(signal.SIGTERM, shutdown)
    else:
        log.warning("worker آرشیو غیرفعال است: API یا گروه‌ها کامل نیستند")
    bot = build_bot(cfg, conn, worker)
    menu.publish(bot, menu.USER)
    for user_id in cfg.admin_ids | {r[0] for r in conn.execute("SELECT user_id FROM folder_admins")}:
        menu.publish(bot, menu.commands_for(conn, cfg, user_id), user_id)
    port = int(os.environ.get("API_PORT") or 0)  # خالی یا ۰: API خاموش
    if port:
        api_conn = db.connect(cfg.db_path)  # اتصال جدا از ربات
        library = api.Api(api_conn, lambda user, chat, mid, title: bot.copy_message(user, chat, mid, caption=title),
                          cfg.admin_ids, cfg.free_daily_limit)
        threading.Thread(target=api.server(library, port).serve_forever, daemon=True).start()
        log.info("api: 127.0.0.1:%s", port)
    def reminders():
        while True:
            try:
                bot.assistant_tick()
            except Exception as error:
                log.warning("reminders: %s", type(error).__name__)
            time.sleep(20)

    threading.Thread(target=reminders, daemon=True).start()
    bot.infinity_polling()


if __name__ == "__main__":
    run()
