"""تلگرام ساختگی برای اجرای واقعی دستگیره‌های ربات، به ترتیب ثبت (مثل کتابخانهٔ اصلی)."""
from types import SimpleNamespace as NS
from unittest.mock import MagicMock


class Bot:
    def __init__(self, token=None):
        self.messages, self.callbacks, self.sent, self.copied, self.alerts = [], [], [], [], []

    def message_handler(self, commands=None, content_types=None, chat_types=None, func=None):
        def add(handler):
            self.messages.append((commands, content_types or ["text"], func, handler))
            return handler
        return add

    def callback_query_handler(self, func):
        def add(handler):
            self.callbacks.append((func, handler))
            return handler
        return add

    def send_message(self, chat, text, reply_markup=None, **_):
        self.sent.append((chat, text, reply_markup))
        return NS(message_id=len(self.sent))

    def edit_message_text(self, text, chat, message_id, reply_markup=None):
        self.sent.append((chat, text, reply_markup))

    def copy_message(self, user, chat, message_id, caption=None, reply_markup=None):
        self.copied.append((user, chat, message_id, caption, reply_markup))
        return NS(message_id=1)

    def answer_callback_query(self, call_id, text=None, show_alert=False):
        self.alerts.append(text)

    def delete_message(self, chat, message_id):
        self.deleted = getattr(self, "deleted", []) + [message_id]

    def delete_my_commands(self, scope=None):
        pass

    def set_my_commands(self, commands, scope=None):
        pass

    # --- ورودی‌ها
    def say(self, user, text):
        m = NS(text=text, content_type="text", from_user=NS(id=user), chat=NS(id=user, type="private"),
               message_id=1, caption=None)
        for commands, types, func, handler in self.messages:
            if "text" not in types:
                continue
            if commands and not (text.startswith("/") and text.split()[0][1:] in commands):
                continue
            if func and not func(m):
                continue
            handler(m)
            return self.sent[-1][1] if self.sent else None
        return None

    def press(self, user, data):
        c = NS(id="1", data=data, from_user=NS(id=user),
               message=NS(message_id=1, chat=NS(id=user, type="private")))
        for func, handler in self.callbacks:
            if func(c):
                handler(c)
                return self.alerts[-1]
        raise AssertionError("دکمه دستگیره ندارد: " + data)


def module():
    fake = MagicMock()
    fake.TeleBot = Bot
    fake.types.InlineKeyboardButton = lambda text, callback_data, style=None: (text, callback_data)

    class Markup(list):
        def __init__(self, row_width=1, **_):
            super().__init__()

        def add(self, *buttons):
            self.extend(buttons)

        row = add

    fake.types.InlineKeyboardMarkup = Markup
    fake.types.ReplyKeyboardMarkup = Markup
    fake.types.KeyboardButton = lambda text: text
    return fake
