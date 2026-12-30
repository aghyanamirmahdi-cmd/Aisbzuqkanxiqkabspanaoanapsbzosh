"""روی کامپیوتر خودتان (نه سرور) یک بار اجرا کنید:

    pip install telethon
    python make_session.py
"""
from telethon.sessions import StringSession
from telethon.sync import TelegramClient

with TelegramClient(StringSession(), int(input("API_ID: ")), input("API_HASH: ").strip()) as client:
    print("\nSESSION_STRING (مثل رمز اکانت است؛ فقط در Environment رندر بگذارید):\n")
    print(client.session.save())
