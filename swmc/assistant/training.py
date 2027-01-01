"""آموزش همکاران: محتوا را مالک می‌نویسد و پاسخ‌ها را خود مالک ارزیابی می‌کند (بدون نمرهٔ حدسی)."""
import logging
import threading
import time

from .. import subsystem_manager

REVIEW_MS = 14 * 86400 * 1000  # مرور دوره‌ای
STATUS = {"due": "🔁 وقت مرور", "waiting": "⏳ منتظر بررسی", "done": "✅ تکمیل", "review": "🔁 نیاز به مرور"}


def add_lesson(conn, text) -> str:
    parts = [p.strip() for p in text.split("|")]
    if len(parts) != 3 or not all(parts) or len(text) > 3000:
        return "قالب: /lesson_add عنوان | متن درس | پرسش تمرین"
    with conn:  # عنوان تکراری یعنی نسخهٔ تازه
        version = conn.execute("SELECT COALESCE(MAX(version),0)+1 FROM lessons WHERE title=?", (parts[0],)).fetchone()[0]
        conn.execute("UPDATE lessons SET active=0 WHERE title=?", (parts[0],))
        conn.execute("INSERT INTO lessons(title,body,question,version,active) VALUES(?,?,?,?,1)", (*parts, version))
    return f"درس ذخیره شد (نسخهٔ {version})."


def is_colleague(conn, user) -> bool:
    return conn.execute("SELECT 1 FROM colleagues WHERE user_id=?", (user,)).fetchone() is not None


def lessons(conn, user):
    return conn.execute("SELECT l.id,l.title,CASE WHEN p.status='done' AND p.stamp<? THEN 'due' ELSE p.status END FROM lessons l LEFT JOIN progress p ON p.lesson_id=l.id "
                        "AND p.user_id=? WHERE l.active=1 ORDER BY l.id", (time.time() * 1000 - REVIEW_MS, user)).fetchall()


def answer(conn, user, lesson, text, stamp):
    """پرسش را برمی‌گرداند؛ درس نامعتبر یا تکمیل‌شده: None."""
    row = conn.execute("SELECT question FROM lessons WHERE id=? AND active=1", (lesson,)).fetchone()
    if not row or not text:
        return None
    with conn:
        old = conn.execute("SELECT status,stamp FROM progress WHERE user_id=? AND lesson_id=?", (user, lesson)).fetchone()
        if old and old[0] == "done" and stamp - old[1] < REVIEW_MS:
            return None
        conn.execute("INSERT OR REPLACE INTO progress VALUES(?,?,'waiting',?)", (user, lesson, stamp))
    return row[0]


def mark(conn, user, lesson, stamp, ok) -> bool:
    with conn:
        return conn.execute("UPDATE progress SET status=? WHERE user_id=? AND lesson_id=? AND status='waiting' "
                            "AND stamp=?", ("done" if ok else "review", user, lesson, stamp)).rowcount == 1


def report(conn) -> str:
    rows = conn.execute("SELECT c.user_id,l.title,p.status FROM colleagues c LEFT JOIN progress p "
                        "ON p.user_id=c.user_id LEFT JOIN lessons l ON l.id=p.lesson_id ORDER BY c.user_id").fetchall()
    return "\n".join(f"{u}: {t} {STATUS[s]}" if s else f"{u}: هنوز شروع نکرده" for u, t, s in rows)[:3500] \
        or "همکاری ثبت نشده: /colleague_add شناسه"


def due(conn) -> list:
    """درس‌های موعددار را «وقت مرور» می‌کند؛ هر کدام یک بار."""
    with conn:
        rows = conn.execute("SELECT p.user_id,p.lesson_id,l.title FROM progress p JOIN lessons l ON l.id=p.lesson_id "
                            "JOIN colleagues c ON c.user_id=p.user_id WHERE l.active=1 AND p.status='done' "
                            "AND p.stamp<?", (time.time() * 1000 - REVIEW_MS,)).fetchall()
        conn.executemany("UPDATE progress SET status='due' WHERE user_id=? AND lesson_id=?",
                         [(u, i) for u, i, _ in rows])
    return [(u, t) for u, _, t in rows]


def remind(bot, conn, lock):
    with lock:
        rows = due(conn) if subsystem_manager.enabled(conn, "assistant") else []
    for user, title in rows:
        try:
            bot.send_message(user, f"وقت مرور درس «{title}» است: /learn")
        except Exception as error:  # مثلاً ربات را بسته است
            logging.getLogger("swmc.assistant").warning("remind: %s", type(error).__name__)


def every(seconds, action):
    def loop():
        while True:
            time.sleep(seconds)
            try:
                action()
            except Exception as error:
                logging.getLogger("swmc.assistant").warning("reminder: %s", type(error).__name__)

    threading.Thread(target=loop, daemon=True).start()


def register(bot, types, cfg, conn, lock):
    every(3600, lambda: remind(bot, conn, lock))

    def keyboard(buttons):
        markup = types.InlineKeyboardMarkup(row_width=1)
        markup.add(*[types.InlineKeyboardButton(t, callback_data=d) for t, d in buttons])
        return markup

    def owner(user):
        return subsystem_manager.is_owner(cfg, user)

    def owner_id():
        return cfg.owner_id or next(iter(cfg.admin_ids))

    @bot.message_handler(commands=["lesson_add", "colleague_add", "colleague_remove", "training"],
                         chat_types=["private"], func=lambda m: m.chat.type == "private" and owner(m.from_user.id))
    def manage(m):
        head, _, rest = m.text.partition(" ")
        with lock:
            if head.startswith("/lesson_add"):
                return bot.send_message(m.chat.id, add_lesson(conn, rest))
            if head.startswith("/colleague_"):
                if not rest.strip().isdigit():
                    return bot.send_message(m.chat.id, "شناسهٔ عددی همکار را بنویسید (خودش با /myid می‌بیند).")
                with conn:
                    conn.execute("INSERT OR IGNORE INTO colleagues VALUES(?)" if "add" in head
                                 else "DELETE FROM colleagues WHERE user_id=?", (int(rest),))
                return bot.send_message(m.chat.id, "انجام شد.")
            rows = conn.execute("SELECT id,title,active FROM lessons WHERE active=1 OR id IN "
                                "(SELECT MAX(id) FROM lessons GROUP BY title)").fetchall()
            text = report(conn)
        bot.send_message(m.chat.id, text, reply_markup=keyboard(
            [(f"{'🟢' if a else '🔴'} {t[:40]}", f"tr:toggle:{i}") for i, t, a in rows]))

    @bot.message_handler(commands=["learn", "answer"], chat_types=["private"],
                         func=lambda m: m.chat.type == "private")
    def learn(m):
        user, words = m.from_user.id, m.text.split(maxsplit=2)
        with lock:
            if not subsystem_manager.enabled(conn, "assistant") or not is_colleague(conn, user):
                return bot.send_message(m.chat.id, "آموزش برای شما فعال نیست.")
            if words[0].startswith("/answer"):
                stamp = int(time.time() * 1000)
                number = words[1] if len(words) == 3 and words[1].isdigit() else None
                question = number and answer(conn, user, int(number), words[2], stamp)
            else:
                rows = lessons(conn, user)
        if words[0].startswith("/learn"):
            return bot.send_message(m.chat.id, "این دستیار خودکار است؛ درس‌ها را مالک نوشته است.", reply_markup=keyboard(
                [(f"{t[:40]} {STATUS.get(s, '')}", f"tr:open:{i}") for i, t, s in rows]))
        if not question:
            return bot.send_message(m.chat.id, "قالب: /answer شمارهٔ‌درس پاسخ شما (درس فعال و تکمیل‌نشده)")
        base = f"tr:mark:{user}:{number}:{stamp}"
        bot.send_message(owner_id(), f"همکار {user}\nپرسش: {question}\nپاسخ: {words[2][:2000]}",
                         reply_markup=keyboard([("✅ درست", base + ":1"), ("🔁 مرور شود", base + ":0")]))
        bot.send_message(m.chat.id, "پاسخ برای بررسی مالک فرستاده شد. برای هر ابهامی مستقیم با او صحبت کنید.")

    @bot.callback_query_handler(func=lambda c: (c.data or "").startswith("tr:"))
    def press(c):
        _, action, *args = c.data.split(":")
        user = c.from_user.id
        with lock:
            if action == "open":
                row = conn.execute("SELECT title,body,question FROM lessons WHERE id=? AND active=1",
                                   (args[0],)).fetchone()
                allowed = subsystem_manager.enabled(conn, "assistant") and is_colleague(conn, user)
            elif not owner(user):
                return bot.answer_callback_query(c.id, "فقط مالک.")
            elif action == "toggle":
                with conn:
                    conn.execute("UPDATE lessons SET active=1-active WHERE id=?", (args[0],))
                return bot.answer_callback_query(c.id, "تغییر کرد. /training را دوباره بزنید.")
            else:
                ok = args[3] == "1"
                saved = mark(conn, int(args[0]), int(args[1]), int(args[2]), ok)
        if action == "open":
            if not (row and allowed):
                return bot.answer_callback_query(c.id, "در دسترس نیست.")
            bot.answer_callback_query(c.id)
            return bot.send_message(user, f"{row[0]}\n\n{row[1]}\n\nتمرین: {row[2]}\n\nپاسخ: /answer {args[0]} متن شما")
        bot.answer_callback_query(c.id, "ثبت شد." if saved else "قبلاً بررسی شده.")
        if saved:
            bot.send_message(int(args[0]), "پاسخ شما تأیید شد ✅" if ok else "این درس را دوباره مرور کنید 🔁")
