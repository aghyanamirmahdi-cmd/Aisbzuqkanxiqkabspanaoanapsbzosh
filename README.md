# پلتفرم چندکاربره ماژولار (FastAPI + PostgreSQL)

## ساختار
```
app/
  core/           config, db, security (scrypt, rate-limit), deps (session/CSRF/RBAC), audit, لاگ‌ها
  auth/           ثبت‌نام، ورود، خروج، تغییر رمز
  users/          مدل کاربر، داشبورد شخصی، یادداشت‌ها، تنظیمات
  modules/        Module Registry، منطق دسترسی (نقش + مجوز اختصاصی + اشتراک)، impl/ (ماژول‌های واقعی)
  subscriptions/  پلن، اشتراک، کوپن، پرداخت، Adapter درگاه، دوره آزمایشی
  files/          فایل خصوصی + Storage Adapter (local disk / S3 سازگار)
  notifications/  اعلان همگانی و هدفمند
  admin/          API پنل سازنده (آمار، کاربران، پلن‌ها، لاگ‌ها، تنظیمات)
  static/         رابط RTL: index.html (کاربر)، admin.html (مالک)
migrations/       Alembic          tests/   pytest
```

## اجرای محلی
```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
pytest                                   # تست‌ها (SQLite درون‌حافظه)
export SECRET_KEY=$(python -c "import secrets;print(secrets.token_urlsafe(48))")
export DATABASE_URL=postgresql://user:pass@localhost:5432/platform STORAGE_BACKEND=db
export OWNER_EMAIL=you@example.com OWNER_PASSWORD='یک-رمز-قوی-حداقل-۱۲-کاراکتر'
export RUN_MIGRATIONS=1 FILES_DIR=./data/files
uvicorn app.main:app --reload
```
مالک پس از اولین استارت ساخته می‌شود (فقط اگر هنوز مالکی نباشد). بعد از آن `OWNER_PASSWORD` را از Environment حذف کنید.
پنل سازنده: `/admin` (برای غیرمالک 404 برمی‌گرداند و API هم مستقل از آن محافظت می‌شود).

## ⚠️ حالت بدون دیتابیس خارجی
اگر `DATABASE_URL` تنظیم نشود، برنامه از فایل SQLite در `DATA_DIR` استفاده می‌کند. روی Render رایگان این فایل با هر Restart، Sleep یا Deploy پاک می‌شود (کاربران، فایل‌ها و یادداشت‌ها). برای ماندگاری `DATABASE_URL` را به PostgreSQL وصل کنید.

## استقرار روی Render (پلن رایگان)
1. پروژه را در GitHub بگذارید (`.env` هرگز commit نشود).
2. Render → **New → Blueprint** → ریپو را انتخاب کنید؛ `render.yaml` سرویس وب Docker و PostgreSQL رایگان را می‌سازد.
3. در Environment سرویس، `OWNER_EMAIL` و `OWNER_PASSWORD` (حداقل ۱۲ کاراکتر) را دستی وارد کنید.
4. پس از Deploy، `/health` باید `{"status":"ok"}` بدهد؛ Migration هنگام استارت اجرا می‌شود.
5. با حساب مالک وارد شوید، رمز را عوض کنید و `OWNER_PASSWORD` را از Environment حذف کنید.

**محدودیت‌های پلن رایگان (شرایط فعلی را در داشبورد Render چک کنید):**
- سرویس پس از مدتی بی‌کاری Sleep می‌شود و اولین درخواست بعدی چند ده ثانیه طول می‌کشد. `/health` جلوی Sleep را نمی‌گیرد.
- دیتابیس رایگان محدودیت حجم و عمر دارد؛ از آن بکاپ بگیرید (`pg_dump`) یا به پلن پولی ارتقا دهید.
- فایل‌ها با `STORAGE_BACKEND=db` داخل همان دیتابیس ذخیره می‌شوند (سقف ۱۰MB هر فایل و ۵۰MB هر کاربر)؛ دیسک موقت استفاده نمی‌شود. برای حجم بیشتر `STORAGE_BACKEND=s3` با `S3_*`.
- Rate limit درون‌پردازشی است و با چند instance باید به Redis منتقل شود.

## افزودن ماژول جدید
1. پکیج/فایل در `app/modules/impl/` با router و مدل‌های خودش (و `require_module("key")` روی همه endpointها).
2. router را در `main.py` include و مدل را در `models_registry.py` import کنید؛ `alembic revision --autogenerate`.
3. کلید را در `registry.IMPLEMENTATIONS` اضافه کنید و نمای UI را در `app.js` ثبت کنید.
ثبت ماژول از پنل بدون مرحله ۱ فقط یک رکورد غیرفعال می‌سازد.

## اتصال درگاه پرداخت
کلاس جدید از `PaymentGateway` در `subscriptions/gateway.py` بسازید (`create_payment` و `verify`)، در `GATEWAYS` ثبت کنید و `PAYMENT_PROVIDER` را تنظیم کنید. تا آن زمان `/checkout` عمداً 501 می‌دهد. اعطای دستی اشتراک/دسترسی از پنل مالک کار می‌کند.

## وابستگی‌های خارجی
PostgreSQL (الزامی)، Object Storage (اختیاری، برای پلن رایگان)، درگاه پرداخت (اختیاری، هنوز متصل نیست).
