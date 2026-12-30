# معماری SWMC Medical Library

## ۱. وضعیت فعلی (`uploader_bot` در v192)

- Python با pyTelegramBotAPI، حالت polling، SQLite با WAL. حدود ۳۷۰۰ خط.
- اجرا: `python -m uploader_bot.main`. متغیرها: `BOT_TOKEN`, `ADMIN_IDS`, `DB_PATH`, `BACKUP_CHAT_ID`, `SUBSCRIPTION_END`, `MAIN_BOT_USERNAME`, `FORCE_RESTORE`.
- ماژول‌ها: `db` (داده و جست‌وجو)، `core` (دسترسی و ارسال)، `user_ui`، `admin_ui`، `admins_ui`، `backup`، `guide`، `promo`، `main`.
- وابستگی به ریشهٔ ربات مادر: `redact`, `jalali`, `update_gate`, `admin_alert`, `child_menu`, `promo` و به‌صورت اختیاری `group_guard`. ربات مادر آن را از `bot_factory.py` به‌عنوان ربات فرزند اجرا می‌کند.
- جدول‌ها: `users, admins, nodes, files, pending_delete, settings, state, channels, events`.
- جست‌وجو: `LIKE` روی متن نرمال‌شده (بدون FTS).
- فایل‌ها: فقط `file_id` و `unique_id` ذخیره می‌شود. دریافت فایل ادمین: `admin_ui.handle_upload`.
- بکاپ: JSON+gzip، ارسال و Pin، بازیابی فقط وقتی دیتابیس خالی است (یا `FORCE_RESTORE`).

## ۲. شکاف با سند مادر

| موضوع | فعلی | لازم |
|---|---|---|
| فایل واقعی | فقط `file_id` | دو کپی پیامی + مانیفست |
| MTProto | ندارد | Telethon، اکانت آرشیو |
| بازسازی بدون Snapshot | ناممکن | اسکن مانیفست و رویدادها |
| صف و Checkpoint | ندارد | جدول job در SQLite |
| Hash و UUID | ندارد | `sha256`, `resource_uuid` |
| Migration | `ALTER` با try | نسخه‌دار |
| جست‌وجو | LIKE | FTS5 با همان `norm()` |
| مجوز محتوا | ندارد | `rights_records` |
| Premium / API | ندارد (فقط اشتراک خود ربات) | طبق Stage 9 و 11 |
| Integrity بکاپ | فقط کنترل ساختار و حجم | checksum و نسخهٔ Schema |

## ۳. معماری پیشنهادی (Modular Monolith)

```
ادمین -> ربات (Bot API) --copyMessage--> سوپرگروه آرشیو اصلی
                                              |
                     Worker MTProto: دانلود، SHA-256، مانیفست
                                              |
                                      سوپرگروه آرشیو پشتیبان
SQLite (کاتالوگ، job، checkpoint) --Snapshot--> گروه بکاپ
کاربر <--copyMessage از آرشیو-- ربات
```

- یک Process: ربات همگام فعلی می‌ماند و Telethon (async) در یک Thread با event loop اختصاصی اجرا می‌شود. ارتباط آن دو فقط از راه جدول job است.
- کد در پکیج مستقل `swmc/` است؛ زیرپکیج‌های `archive/`, `recovery/`, `tg_user/`, `migrations/` بعداً اضافه می‌شوند. بخش‌های ۱ و ۲ فقط سابقهٔ بازرسی کد قبلی‌اند.
- تغییر نام، انتقال، حذف پوشه و تغییر دسترسی به‌صورت پیام رویداد نسخه‌دار در آرشیو ثبت می‌شود.
- مانیفست‌ها پیام یا فایل JSON جدا هستند، نه کپشن (کپشن جای محدودی دارد).

## ۴. ماژول‌های v22
`meta` (متادیتا، حقوق، نسخه)، `library` (امکانات کاربر)، `billing`، `admin`، `integrity`، `extra` (رابط ربات برای این‌ها). ربات و API از یک دیتابیس و توابع مشترک استفاده می‌کنند؛ ربات از راه HTTP به API وصل نیست.
