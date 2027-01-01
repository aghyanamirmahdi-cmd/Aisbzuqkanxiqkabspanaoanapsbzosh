"""فرمان‌های مالک داخل گروه، از طریق ربات."""
from .. import subsystem_manager
from . import identity, persona

GROUPS = ["group", "supergroup"]
COMMANDS = ["whoami_mode", "assistant_chat", "assistant_status", "assistant_test", "assistant_auto"]
TEST_TEXT = "✅ پیام آزمایشی دستیار"


def genuine_owner(cfg, m) -> bool:
    """فرستندهٔ ناشناس، کانالی یا پیام فورواردی پذیرفته نمی‌شود."""
    if getattr(m, "sender_chat", None) or getattr(m, "forward_origin", None) or getattr(m, "forward_date", None):
        return False
    return subsystem_manager.is_owner(cfg, m.from_user.id)


def register(bot, cfg, conn, lock, account=None):
    senders = {"bot_account": lambda chat, text, reply: bot.send_message(
        chat, text, reply_to_message_id=reply).message_id}
    if account:
        senders["user_account"] = account.send

    @bot.message_handler(commands=COMMANDS, chat_types=GROUPS,
                         func=lambda m: m.chat.type in GROUPS and genuine_owner(cfg, m))
    def command(m):
        words = m.text.split()
        name, arg = words[0][1:].split("@")[0], (words[1:] or [""])[0]
        if name == "assistant_test":
            try:
                identity.send(conn, lock, senders, m.chat.id, m.message_id, TEST_TEXT)
            except identity.SendRefused as error:
                bot.send_message(m.from_user.id, f"ارسال نشد: {error}")
            return
        with lock:
            if name == "whoami_mode" and arg in identity.IDENTITIES:
                identity.change(conn, m.from_user.id, m.chat.id, identity=identity.IDENTITIES[arg])
            elif name == "assistant_chat" and arg in ("on", "off"):
                identity.change(conn, m.from_user.id, m.chat.id, enabled=arg == "on")
            elif name == "assistant_auto" and arg in ("on", "off"):
                persona.set_auto(conn, m.chat.id, arg == "on")
            elif name != "assistant_status":
                return bot.send_message(m.chat.id, "/whoami_mode user|bot|manual\n/assistant_chat on|off")
            chat = identity.settings(conn, m.chat.id)
            module = subsystem_manager.enabled(conn, "assistant")
        bot.send_message(m.chat.id, f"دستیار (کلی): {'روشن' if module else 'خاموش'}\n"
                                    f"این گروه: {'روشن' if chat['enabled'] else 'خاموش'}\n"
                                    f"پاسخ‌دهنده: {chat['identity']}\n"
                                    f"پاسخ خودکار اعضا: {'روشن' if persona.auto(conn, m.chat.id) else 'خاموش'}")

    return senders
