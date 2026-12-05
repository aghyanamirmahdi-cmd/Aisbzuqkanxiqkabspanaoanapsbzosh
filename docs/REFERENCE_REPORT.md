# گزارش پروژه مرجع (Swmcupload)

## ساختار
۵ فایل: `bot.py` (۵٬۹۹۰ خط، ربات تلگرام با pyTelegramBotAPI)، `database.py` (۱٬۱۳۷ خط)، `requirements.txt` (pyTelegramBotAPI, python-dotenv, flask 2.3.3)، `.env`.
- Flask فقط برای `/health` و Keep-Alive است؛ در Thread جداگانه با `PORT` محیطی روی `0.0.0.0` اجرا می‌شود و ربات با `infinity_polling` در Thread اصلی.
- داده‌ها در فایل‌های JSON داخل `DATA_DIR` ذخیره می‌شوند (ذخیره اتمی با فایل موقت).

## مشکلات امنیتی و استقراری
1. **توکن ربات و OWNER_ID واقعی به‌صورت مقدار پیش‌فرض در `bot.py` (خطوط ۲۳ و ۲۷) هاردکد شده‌اند.** توکن باید فوراً از BotFather revoke/rotate شود، چون در تاریخچه گیت می‌ماند.
2. فایل `.env` داخل ZIP/ریپو است؛ باید در `.gitignore` باشد و فقط `.env.example` commit شود.
3. ذخیره‌سازی JSON روی دیسک: روی Render بدون Persistent Disk با هر Deploy/Restart از بین می‌رود؛ همزمانی چندپردازشی و تراکنش ندارد.
4. نسخه‌های pinned قدیمی (flask 2.3.3 و ...) و نبود Dockerfile/render.yaml.
5. Flask ‌dev-server (`app.run`) برای production مناسب نیست؛ Keep-Alive هم Sleep سرویس رایگان را تضمین‌شده حل نمی‌کند.
6. فایل ۶٬۰۰۰ خطی یکپارچه (`bot.py`)؛ نگهداری و تست‌پذیری پایین.

## تصمیم
کد ربات دست‌نخورده ماند. هیچ توکن/ID/داده‌ای از آن وارد پروژه جدید نشد. الگوی `PORT` + `0.0.0.0` + `/health` استفاده شد.
