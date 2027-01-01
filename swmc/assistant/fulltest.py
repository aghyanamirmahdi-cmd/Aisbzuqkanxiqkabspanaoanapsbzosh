"""/fulltest: بررسی یک‌جا. منطق روی دیتابیس موقت در حافظه آزمایش می‌شود و هیچ پیامی به گروه نمی‌رود."""
import threading

from .. import db, health, subsystem_manager
from . import identity, memory, persona, replies, style, training


def logic() -> list:
    """[(نام، درست؟)] روی دیتابیس خالی؛ دادهٔ واقعی دست نمی‌خورد."""
    conn, lock, sent = db.connect(":memory:"), threading.Lock(), []
    db.migrate(conn)
    senders = {"bot_account": lambda *a: sent.append(a) or 1}

    def refused(reason, number):
        try:
            identity.send(conn, lock, senders, -1, number, "x")
        except identity.SendRefused as error:
            return str(error).startswith(reason)
        return False

    def switches():
        subsystem_manager.set_enabled(conn, "library", False)
        independent = not subsystem_manager.enabled(conn, "assistant")
        subsystem_manager.set_enabled(conn, "assistant", True)
        return independent and not subsystem_manager.enabled(conn, "library")

    def sending():
        identity.change(conn, 0, -1, identity="bot_account", enabled=True)
        identity.send(conn, lock, senders, -1, 1, "x")
        once = refused("duplicate", 1)
        identity.change(conn, 0, -1, identity="user_account")
        return once and refused("unavailable", 2) and len(sent) == 1

    def limits():
        made = [replies.create(conn, -1, n) for n in range(replies.PER_WINDOW + 1)]
        return made[-1] is None and all(made[:-1])

    def remembering():
        persona.rename(conn, "نیلا")
        memory.remember(conn, -1, "user", "x")
        style.add(conn, "سلام")
        return persona.called(conn, "نیلا، سلام") and len(memory.history(conn, -1)) == 1 and style.samples(conn) == ["سلام"]

    def teaching():
        training.add_lesson(conn, "a | b | c")
        training.answer(conn, 1, 1, "x", 1)
        return training.mark(conn, 1, 1, 1, True)

    results = []
    for title, check in (("خاموش/روشن مستقل", switches), ("ارسال امن بدون جایگزینی", sending),
                         ("سقف پیش‌نویس", limits), ("اسم، حافظه، سبک", remembering), ("آموزش", teaching)):
        try:
            results.append((title, bool(check())))
        except Exception:
            results.append((title, False))
    conn.close()
    return results


def live(bot, cfg, conn, lock, account, make) -> list:
    """بررسی اتصال‌های واقعی؛ هر خطا فقط همان سطر را رد می‌کند."""
    def check(title, action):
        try:
            ok, note = action()
        except Exception as error:
            ok, note = False, type(error).__name__  # متن خطا ممکن است راز داشته باشد
        return f"{'✅' if ok else '❌'} {title}" + (f": {note}" if note else "")

    def database():
        with lock:
            return conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok", ""

    def telegram():
        me = bot.get_me()
        reads = getattr(me, "can_read_all_group_messages", False)
        return True, "" if reads else "⚠️ Privacy روشن است؛ اسم دستیار در گروه دیده نمی‌شود"

    def ai():
        if not cfg.ai_key:
            return False, "GAPGPT_API_KEY تنظیم نشده"
        return bool(make(cfg, "سلام، آزمایش اتصال")), ""

    def user():
        if account is None:
            return False, "ASSISTANT_SESSION_STRING تنظیم نشده"
        return account.check(), ""

    def groups():
        with lock:
            ids = [r[0] for r in conn.execute("SELECT chat_id FROM assistant_chats WHERE enabled=1")]
        bad = []
        for chat_id in ids:
            try:
                bot.get_chat(chat_id)
            except Exception:
                bad.append(str(chat_id))
        return not bad, f"{len(ids)} گروه فعال" + (f"؛ ربات دسترسی ندارد: {', '.join(bad)}" if bad else "")

    lines = [check(t, a) for t, a in (("دیتابیس", database), ("ربات", telegram), ("سرویس AI", ai),
                                      ("اکانت اصلی", user), ("گروه‌ها", groups))]
    with lock:
        states = subsystem_manager.report(conn).split("\n")[:2]
        system = health.report(health.check(conn, cfg))
    return lines + states + ["", system]


MANUAL = ("دستی (خودکار قابل بررسی نیست):\n۱. /assistant_test در گروه با bot و user\n۲. mention و «تأیید و ارسال»\n"
          "۳. /assistant_auto on و سؤال با اکانت دیگر\n۴. PDF با کپشن «دانش»\n۵. /learn با اکانت همکار\n"
          "۶. /library_off و جست‌وجو، سپس /library_on")


def register(bot, cfg, conn, lock, account, make=replies.draft):
    running = threading.Lock()

    def run(chat_id):
        try:
            lines = ["منطق (دیتابیس موقت):"] + [f"{'✅' if ok else '❌'} {t}" for t, ok in logic()]
            lines += ["", "اتصال‌ها:"] + live(bot, cfg, conn, lock, account, make)
            bot.send_message(chat_id, "\n".join(lines)[:4000])
            bot.send_message(chat_id, MANUAL)
        finally:
            running.release()

    @bot.message_handler(commands=["fulltest"], chat_types=["private"],
                         func=lambda m: m.chat.type == "private" and subsystem_manager.is_owner(cfg, m.from_user.id))
    def start(m):
        if not running.acquire(blocking=False):
            return bot.send_message(m.chat.id, "آزمایش در حال اجراست.")
        bot.send_message(m.chat.id, "در حال آزمایش…")
        threading.Thread(target=run, args=(m.chat.id,), daemon=True).start()
