"""حافظهٔ کوتاه هر گفت‌وگو (۲۴ ساعت) و دانشی که خود مالک ثبت کرده است."""
import time

from .. import lexicon, subsystem_manager
from .retrieval import STOP

TTL, LAST = 86400, 20


def remember(conn, chat_id, role, text, now=None):
    now = now or time.time()
    with conn:
        conn.execute("DELETE FROM assistant_history WHERE at<?", (now - TTL,))
        conn.execute("INSERT INTO assistant_history VALUES(?,?,?,?)", (chat_id, role, text[:600], now))


def history(conn, chat_id) -> list:
    rows = conn.execute("SELECT role,text FROM assistant_history WHERE chat_id=? AND at>? ORDER BY at DESC, rowid DESC "
                        "LIMIT ?", (chat_id, time.time() - TTL, LAST)).fetchall()
    return [{"role": r, "text": t} for r, t in reversed(rows)]


def forget(conn, chat_id):
    with conn:
        conn.execute("DELETE FROM assistant_history WHERE chat_id=?", (chat_id,))


def facts(conn, question, limit=3) -> list:
    words = {w for w in lexicon.tokens(question) if len(w) > 2 and w not in STOP}
    scored = [(len(words & set(lexicon.tokens(f"{t} {b}"))), i, f"{t}: {b}")
              for i, t, b in conn.execute("SELECT id,title,body FROM assistant_knowledge")]
    return [text for score, _, text in sorted(scored, reverse=True)[:limit] if score]


def register(bot, cfg, conn, lock):
    @bot.message_handler(commands=["know_add", "know", "know_del", "forget"],
                         func=lambda m: subsystem_manager.is_owner(cfg, m.from_user.id)
                         and not getattr(m, "forward_date", None) and not getattr(m, "sender_chat", None))
    def command(m):
        head, _, rest = m.text.partition(" ")
        name = head[1:].split("@")[0]
        with lock:
            if name == "forget":
                forget(conn, m.chat.id)
                reply = "حافظهٔ این گفت‌وگو پاک شد."
            elif m.chat.type != "private":
                reply = "این فرمان فقط در چت خصوصی است."
            elif name == "know_add":
                title, _, body = rest.partition("|")
                if title.strip() and body.strip():
                    with conn:
                        conn.execute("INSERT INTO assistant_knowledge(title,body) VALUES(?,?)",
                                     (title.strip()[:100], body.strip()[:2000]))
                    reply = "ثبت شد."
                else:
                    reply = "قالب: /know_add عنوان | متن"
            elif name == "know_del" and rest.strip().isdigit():
                with conn:
                    conn.execute("DELETE FROM assistant_knowledge WHERE id=?", (int(rest),))
                reply = "حذف شد."
            elif name == "know_del" and rest.strip():
                from .ingest import remove  # حذف همهٔ بخش‌های یک فایل
                with conn:
                    remove(conn, rest.strip())
                reply = "حذف شد."
            else:
                rows = conn.execute("SELECT id,title FROM assistant_knowledge ORDER BY id").fetchall()
                reply = "\n".join(f"{i}: {t}" for i, t in rows)[:3800] or "دانشی ثبت نشده: /know_add عنوان | متن"
        bot.send_message(m.chat.id, reply)
