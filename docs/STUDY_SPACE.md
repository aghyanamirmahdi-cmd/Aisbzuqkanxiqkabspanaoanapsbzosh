# StudySpace | فضای مطالعه — گزارش معماری و تحویل

ماژول رسمی و یکپارچه‌ی پلتفرم. از احراز هویت، نقش‌ها و پایگاه‌داده‌ی خود سایت استفاده می‌کند؛ مسیر پنهان یا کلید مشترک ندارد.

## معماری
- **Backend**: `app/modules/impl/study_space/` (FastAPI + SQLAlchemy + Alembic). ماژول با `require_module("study_space")` ثبت می‌شود. مهاجرت‌ها: `0009_study_space_admin.py` (و قبلی‌ها).
- **Frontend**: `app/static/study-space/` (ES module، بدون inline style/script به‌دلیل CSP). نقطه‌ی ورود `study-space.js` → `mount(box, ctx)`؛ داخل SPA با `VIEWS['m:study_space']`.
- **مسیرها**: `/study-space[/...]` سمت سرور `index.html` برمی‌گرداند و `app.js` آن را به `#m:study_space/...` نگاشت می‌کند.
  `home`، `rooms`، `room/{id}`، `join/{token}`، `library`، `dashboard`، `admin`.

## نگاشت نمونه‌ی well-known → ماژول جدید
| نمونه | ماژول رسمی |
|---|---|
| اتاق پنهان با کلید | اتاق عادی (عمومی/خصوصی/فهرست‌نشده) با احراز هویت سایت |
| چیدمان و ظاهر اتاق | `ss-room.js` + `ss.css` (حالت immersive، کشوی پایین در موبایل) |
| ساعت/تایمر | تایمر گروهی روی ساعت سرور (`timer.py`, `live-core.js`) |
| نمایش HTML | iframe ایزوله با `sandbox` بدون `allow-same-origin` + `bridge.js` |

## API (پیشوند `/api/m/study-space`)
- کاربر: `me`, `time`, `rooms`, `rooms/{id}`, `rooms/{id}/poll`, اعضا/نقش‌ها، دعوت‌ها، چت، تایمر، `study/*` (آمار، تایمر شخصی)، `library/*`، `rooms/{id}/cover`.
- مدیریت (همگی `require_staff`): `admin/overview|rooms|reports|users|activity`، `admin/rooms/{id}` (PATCH/end-session/delete)، `admin/users/{id}/limits|revoke`، `admin/retention/run`، `admin/health`.

## امنیت
- همه‌ی مجوزها سمت سرور با `need(db,user,rid,action)`؛ رابط فقط نمایش می‌دهد.
- اشتراک صفحه‌ی مطالعه و peek زنده فقط با رضایت صریح؛ دنبال‌کردن میزبان اختیاری است.
- فایل‌های کتابخانه مستقیم دانلود نمی‌شوند؛ لینک امضاشده و زمان‌دار. HTML در sandbox.
- توکن دعوت تصادفی و فقط به‌صورت هش ذخیره می‌شود؛ لینک خام یک‌بار نمایش داده می‌شود.
- Rate limit، audit log، جلوگیری از XSS (بدون innerHTML)، تصویر کاور با بررسی magic bytes و حداکثر ۱MB.
- داده‌ی آزمایشی با `is_test` و کاربران `@health.studyspace.invalid` جدا و قابل پاک‌سازی است.

## نگهداشت (Retention)
`retention.sweep` اتاق‌های بیش از ۱۴ روز بی‌فعالیت را حداکثر هر ۳۰ دقیقه (فرصت‌طلبانه هنگام `GET /rooms`) می‌بندد؛ مدیر می‌تواند دستی اجرا کند.

## تست سلامت
`POST admin/health/run` شانزده بررسی (ساخت اتاق، عضویت عمومی/خصوصی، دعوت، چت، تایمر، آپلود، ACL کتابخانه، نقش‌ها، اخراج/مسدودی، API، زنده) را با داده‌ی مصنوعی اجرا و همیشه پاک‌سازی می‌کند.

## وضعیت راستی‌آزمایی
- **اجرا و تأییدشده**: ۱۵ تست Node (توابع خالص + هسته‌ی زنده)، تست دودی مرورگر (Chromium + سرور mock) برای خانه، اتاق‌ها، اتاق (دسکتاپ/موبایل)، کتابخانه، داشبورد، ادمین، فرم ساخت، چت، نشانک، peek، خواندن PDF؛ `py_compile` روی همه‌ی فایل‌های پایتون.
- **اجرانشده**: تست‌های pytest، مهاجرت، و ۱۶ بررسی سلامت (fastapi/sqlalchemy نصب نبود و شبکه بسته است). یک بازبینی ایستا یک باگ قطعی (امضای `set_host_page` در `health.py`) پیدا و رفع کرد. ممکن است اجرای اول مشکلات کوچک دیگری نشان دهد.

## محدودیت‌های شناخته‌شده
- رابط رفع مسدودی ندارد (API اعضا مسدودها را برنمی‌گرداند).
- مهمان پشتیبانی نمی‌شود.
- نشانک‌ها محلی و per-device هستند.
- آمار هرگز عمومی نیست (گزینه‌ی «آمار عمومی» عملاً همیشه خاموش است).
- ردیف‌های `SSTestResult` اتاق حذف‌شده به `ON DELETE SET NULL` وابسته‌اند (در SQLite بدون pragma اعمال نمی‌شود).
- اجرای سلامت می‌تواند `maybe_sweep` را راه بیندازد و اتاق‌های واقعی بی‌فعالیت را ببندد.

## گام بعدی پیشنهادی
در محیطی با وابستگی‌ها: `pip install -r requirements.txt && pytest tests/test_study_space_admin.py`، سپس `alembic upgrade head` و اجرای «تست سلامت» از پنل ادمین.
