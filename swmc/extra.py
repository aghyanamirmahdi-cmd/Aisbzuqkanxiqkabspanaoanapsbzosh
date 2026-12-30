"""دستورها و دکمه‌های Stage 6 تا 12. منطق در ماژول‌های جدا و قابل‌تست است؛ اینجا فقط رابط است."""
import logging
import time

from . import admin, billing, catalog, integrity, library, meta, status, ui
from .logsafe import redact

USER_CALLBACKS = ("fav", "rep", "inf", "buy")
ADMIN_CALLBACKS = ("adm", "mta", "mtk", "dfy")
REPORT_WAIT = 600  # ثانیه
log = logging.getLogger("swmc")


def file_actions(rid):
    return [("⭐ نشان کردن / برداشتن", f"fav:{rid}"), ("ℹ️ مشخصات", f"inf:{rid}"), ("⚠️ گزارش مشکل", f"rep:{rid}")]


def panel():
    return "🗂 پنل مدیریت", [("📊 داشبورد", "adm:stats"), ("⚠️ خطادارها", "adm:failed"),
                            ("📨 گزارش‌ها", "adm:reports"), ("💳 پرداخت‌ها", "adm:payments"),
                            ("📜 تاریخچهٔ تغییرها", "adm:audit"), ("📥 در انتظار انتشار", "adm:pending")]


def panel_view(conn, page):
    back = [("⬅️ پنل", "adm:home")]
    if page == "stats":
        return admin.dashboard(conn), back
    if page == "failed":
        rows = conn.execute("SELECT id,error FROM ingestion_jobs WHERE state='MANUAL_REVIEW' LIMIT 10").fetchall()
        text = "\n".join(f"job {i}: {(e or '')[:150]}" for i, e in rows) or "خطایی نداریم."
        return text, [(f"🔁 تلاش دوباره {i}", f"adm:retry:{i}") for i, _ in rows] + back
    if page == "reports":
        return admin.reports(conn) + "\n\nبستن: /close شماره", back
    if page == "payments":
        return billing.listing(conn) + "\n\n/paid شماره — /payfail شماره — /refund شماره", back
    if page == "audit":
        return admin.audit(conn), back
    if page == "pending":
        text, buttons = ui.pending(conn)
        return text, buttons + back
    return panel()


def suggestions(conn, rid):
    found = meta.suggest(conn, rid)
    lines = [f"{meta.FIELDS[k]}: {v}  (اطمینان {c}؛ شاهد: «{e}»)" for k, (v, c, e) in found.items()]
    text = "پیشنهادها (تا تأیید ثبت نمی‌شوند):\n" + "\n".join(lines) if lines else "پیشنهاد تازه‌ای نیست."
    buttons = [(f"✅ {meta.FIELDS[k]}: {v}", f"mtk:{rid}:{k}") for k, (v, _, _) in found.items()]
    return text + f"\n\nدستی: /meta {rid} university نام", buttons + [("⬅️ بازگشت", f"m:{rid}")]


def command(conn, actor, text) -> str:
    """دستورهای متنی مدیر اصلی. خطاها به فراخواننده می‌رسند."""
    name, _, rest = text.partition(" ")
    name, args = name[1:].split("@")[0], rest.split()
    if name == "meta":
        meta.set_field(conn, actor, int(args[0]), args[1], " ".join(args[2:]))
    elif name == "rights":
        rid, body = rest.split(maxsplit=1)
        origin, _, flag = (x.strip() for x in body.partition("|"))
        meta.record_rights(conn, actor, int(rid), origin, flag != "no", "" if flag == "no" else flag)
    elif name == "version":
        meta.set_version(conn, actor, int(args[0]), int(args[1]))
    elif name == "takedown":
        rid, reason = rest.split(maxsplit=1)
        admin.takedown(conn, actor, int(rid), reason)
        return "⛔ پنهان و ممنوع شد. برای پاک‌کردن پیام فایل، آن را دستی از هر دو آرشیو حذف کنید."
    elif name == "close":
        admin.close_report(conn, actor, int(args[0]))
    elif name == "verify":
        return f"{integrity.request(conn, int(args[0]) if args else None)} منبع در صف بررسی است."
    elif name == "setplan":
        code, days, price, title = rest.split(maxsplit=3)
        billing.set_plan(conn, actor, code, int(days), int(price), title)
    elif name in ("paid", "payfail", "refund"):
        state = {"paid": "paid", "payfail": "failed", "refund": "refunded"}[name]
        if not billing.settle(conn, actor, int(args[0]), state):
            return "این پرداخت در وضعیت مناسب نیست؛ تغییری نکرد."
    elif name == "interval":
        admin.set_backup_interval(conn, actor, int(args[0]))
    elif name in ("pausesource", "resumesource"):
        with conn:
            if not conn.execute("UPDATE sources SET paused=? WHERE id=?",
                                (name == "pausesource", int(args[0]))).rowcount:
                raise LookupError("منبع پیدا نشد")
            catalog._audit(conn, actor, "source." + name[:-6], args[0])
    elif name == "skips":
        rows = conn.execute("SELECT source_id,message_id,reason FROM skips ORDER BY rowid DESC LIMIT 20").fetchall()
        return "\n".join(f"منبع {s} | پیام {m} | {r}" for s, m, r in rows) or "موردی ثبت نشده."
    return "✅ انجام شد."


ADMIN_COMMANDS = ["meta", "rights", "version", "takedown", "close", "verify", "setplan", "paid", "payfail",
                  "refund", "interval", "pausesource", "resumesource", "skips"]
USAGE = {"meta": "/meta شماره university|author|year|language|resource_type مقدار",
         "rights": "/rights شماره منشأ | 2027-01-01   (یا | no برای منع بازنشر)",
         "version": "/version شمارهٔ‌تازه شمارهٔ‌قدیمی", "takedown": "/takedown شماره دلیل",
         "close": "/close شمارهٔ‌گزارش", "verify": "/verify   (یا /verify شماره)",
         "setplan": "/setplan کد روز قیمت عنوان", "paid": "/paid شماره", "payfail": "/payfail شماره",
         "refund": "/refund شماره", "interval": "/interval دقیقه", "pausesource": "/pausesource شماره",
         "resumesource": "/resumesource شماره"}


def register(bot, conn, lock, cfg, keyboard):
    waiting = {}  # کاربر -> (منبع، زمان) برای متن گزارش
    limiter = status.RateLimit(20, 60)
    private = ["private"]

    def send(chat_id, text, buttons=()):
        bot.send_message(chat_id, text[:4000], reply_markup=keyboard(buttons) if buttons else None)

    def is_admin(m):
        return m.from_user.id in cfg.admin_ids

    def listing(m, title, rows):
        send(m.chat.id, title if rows else f"{title}\nهنوز چیزی نیست.",
             [ui.file_button(conn, i, t) for i, t in rows])

    @bot.message_handler(commands=["new", "popular", "favorites"], chat_types=private)
    def lists(m):
        name = m.text.split()[0][1:].split("@")[0]
        with lock:
            rows = (library.newest(conn) if name == "new" else library.popular(conn) if name == "popular"
                    else library.favorites(conn, m.from_user.id))
            listing(m, {"new": "🆕 منابع جدید", "popular": "🔥 محبوب‌های ۳۰ روز اخیر",
                        "favorites": "⭐ نشان‌شده‌ها"}[name], rows)

    @bot.message_handler(commands=["request"], chat_types=private)
    def request(m):
        body = m.text.partition(" ")[2]
        try:
            with lock:
                number = library.report(conn, m.from_user.id, "request", body)
            send(m.chat.id, f"✅ ثبت شد. شمارهٔ پیگیری: {number}")
        except ValueError as error:
            send(m.chat.id, f"⚠️ {error}\nمثال: /request جزوهٔ فیزیولوژی کلیه")

    @bot.message_handler(commands=["plans"], chat_types=private)
    def show_plans(m):
        with lock:
            rows = billing.plans(conn)
            mine = billing.listing(conn, m.from_user.id)
        text = "طرح‌های اشتراک:" if rows else "هنوز طرحی تعریف نشده است."
        send(m.chat.id, f"{text}\n\nسفارش‌های شما:\n{mine}",
             [(f"{title} — {days} روز — {price:,}", f"buy:{code}") for code, days, price, title in rows])

    @bot.message_handler(commands=["panel"], chat_types=private, func=is_admin)
    def show_panel(m):
        send(m.chat.id, *panel())

    @bot.message_handler(commands=ADMIN_COMMANDS, chat_types=private, func=is_admin)
    def admin_text(m):
        name = m.text.split()[0][1:].split("@")[0]
        try:
            with lock:
                reply = command(conn, m.from_user.id, m.text)
        except (IndexError, ValueError) as error:
            reply = f"این‌طور بنویسید:\n{USAGE.get(name, name)}\n{error if isinstance(error, ValueError) else ''}"
        except LookupError as error:
            reply = f"⚠️ {error}"
        send(m.chat.id, reply)

    @bot.message_handler(commands=["delfolder"], chat_types=private, func=is_admin)
    def confirm_delete(m):
        try:
            node = int(m.text.split()[1])
            with lock:
                title = conn.execute("SELECT title FROM nodes WHERE id=?", (node,)).fetchone()[0]
                folders, files = admin.folder_impact(conn, node)
        except (IndexError, ValueError, TypeError):
            return send(m.chat.id, "این‌طور بنویسید: /delfolder شماره")
        send(m.chat.id, f"پوشهٔ «{title}»: {folders} پوشه و {files} منبع پنهان می‌شوند. قابل بازگردانی است.",
             [("🗑 بله، حذف شود", f"dfy:{node}")])

    def report_text(m):
        entry = waiting.get(m.from_user.id)
        return bool(entry and time.time() - entry[1] < REPORT_WAIT and m.text and not m.text.startswith("/"))

    @bot.message_handler(content_types=["text"], chat_types=private, func=report_text)
    def take_report(m):
        rid = waiting.pop(m.from_user.id)[0]
        try:
            with lock:
                number = library.report(conn, m.from_user.id, "problem", m.text, rid)
            send(m.chat.id, f"✅ گزارش {number} ثبت شد.")
        except (LookupError, ValueError) as error:
            send(m.chat.id, f"⚠️ {error}")

    def mine(c):
        return c.message is not None and c.message.chat.type == "private" \
            and c.data.split(":")[0] in USER_CALLBACKS + ADMIN_CALLBACKS

    @bot.callback_query_handler(func=mine)
    def clicked(c):
        kind, *rest = c.data.split(":")
        user, chat, note, view = c.from_user.id, c.message.chat.id, None, None
        try:
            if kind in ADMIN_CALLBACKS and user not in cfg.admin_ids:
                note = "فقط مدیر."
            elif not limiter.allow(user):
                note = "کمی صبر کنید."
            else:
                with lock:
                    if kind == "fav":
                        note = "⭐ نشان شد." if library.toggle_favorite(conn, user, int(rest[0])) else "برداشته شد."
                    elif kind == "inf":
                        rid = int(rest[0])
                        if not library.visible(conn, [rid]):
                            note = "این فایل فعلاً در دسترس نیست."
                        else:
                            newer = library.visible(conn, [meta.newer(conn, rid)])
                            send(chat, meta.info(conn, rid),
                                 [(f"🆕 نسخهٔ تازه‌تر: {t}", f"r:{i}") for i, t in newer])
                    elif kind == "rep":
                        waiting[user] = (int(rest[0]), time.time())
                        send(chat, "مشکل را در یک پیام بنویسید.")
                    elif kind == "buy":
                        number = billing.order(conn, user, rest[0])
                        how = cfg.payment_note or "راه پرداخت را از مدیر بپرسید."
                        send(chat, f"سفارش {number} ثبت شد.\n{how}\nاشتراک پس از تأیید مدیر فعال می‌شود.")
                    elif kind == "mta":
                        view = suggestions(conn, int(rest[0]))
                    elif kind == "mtk":
                        rid, field = int(rest[0]), rest[1]
                        found = meta.suggest(conn, rid)
                        if field in found:
                            meta.set_field(conn, user, rid, field, found[field][0])
                        view = suggestions(conn, rid)
                    elif kind == "dfy":
                        catalog.set_folder_deleted(conn, user, int(rest[0]), True)
                        view = f"✅ حذف شد. بازگردانی: /restorefolder {int(rest[0])}", []
                    elif kind == "adm":
                        if rest[0] == "retry":
                            status.retry(conn, int(rest[1]))
                            view = panel_view(conn, "failed")
                        else:
                            view = panel_view(conn, rest[0])
            if view:
                bot.edit_message_text(view[0][:4000], chat, c.message.message_id, reply_markup=keyboard(view[1]))
        except (LookupError, ValueError) as error:
            note = str(error)[:150]
        except Exception as error:
            log.info("callback: %s", redact(error))
        bot.answer_callback_query(c.id, note, show_alert=bool(note))
