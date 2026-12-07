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

## ماژول MINDTRACK (مایندتَرک)
همراه هوشمند مطالعه (برنامه‌ریزی هفتگی، مرور فاصله‌دار، تایمر، تحلیل رفتار، پیشنهادها) به‌صورت ماژول `mindtrack` اضافه شده است.
- بک‌اند: `app/modules/impl/mindtrack.py` — هر کاربر یک سند JSON دارد (`GET/PUT /api/m/mindtrack/state`)، با نسخه‌گذاری (`rev`) و پاسخ 409 برای جلوگیری از بازنویسی بی‌صدا بین دو دستگاه/تب، و سقف حجم ۲ مگابایت. مایگریشن: `0003`.
- فرانت: `app/static/mindtrack/` (`mindtrack.js` + `mindtrack.css`) داخل Shadow DOM لود می‌شود تا استایل‌ها با پلتفرم تداخل نکنند؛ با CSP سخت‌گیرانهٔ پلتفرم سازگار است (بدون اسکریپت/استایل درون‌خطی). تم روشن/تاریک از پوستهٔ پلتفرم پیروی می‌کند.
- داده‌ها دیگر در `localStorage` نگه‌داری نمی‌شوند (روی دستگاه مشترک بین کاربران نشت نمی‌کند). حساب و ورود را خود پلتفرم انجام می‌دهد.
- نسخهٔ پلتفرمی عمداً بدون اینترو، انیمیشن/افکت متحرک و داده‌های نمونه است؛ کاربر جدید با حساب خالی شروع می‌کند.
- پنل تأیید پایگاه پیشنهادها (قبلاً با `#rec-admin`) فقط برای مالک پلتفرم در صفحهٔ «پیشنهادها» نمایش داده می‌شود.

## اتصال درگاه پرداخت
کلاس جدید از `PaymentGateway` در `subscriptions/gateway.py` بسازید (`create_payment` و `verify`)، در `GATEWAYS` ثبت کنید و `PAYMENT_PROVIDER` را تنظیم کنید. تا آن زمان `/checkout` عمداً 501 می‌دهد. اعطای دستی اشتراک/دسترسی از پنل مالک کار می‌کند.

## وابستگی‌های خارجی
PostgreSQL (الزامی)، Object Storage (اختیاری، برای پلن رایگان)، درگاه پرداخت (اختیاری، هنوز متصل نیست).

## ماژول «کارت‌های حافظه» (شبیه Anki)
`app/modules/impl/anki.py` (API) + `anki_logic.py` (زمان‌بندی SM-2 و تجزیهٔ فایل) + `static/anki/anki.js` (رابط).
ورود فایل: `.apkg` (خروجی قدیمی Anki؛ فقط متن و برچسب)، `.txt/.csv/.tsv` (روی، پشت، برچسب)، `.json`، و cloze با `{{c1::پاسخ}}`.
جدول‌ها با مایگریشن `0004` ساخته می‌شوند و ماژول هنگام استارت به‌صورت خودکار ثبت می‌شود.


## ماژول SMART SCREEN (غربالگری و اولویت‌بندی مقالات علمی)

مسیر: `/m/smart_screen` · API: `/api/m/smart-screen/*` · کد: `app/modules/impl/smart_screen/` · UI: `app/static/smart-screen/`

**اصول:** خروجی فقط *پیشنهاد* است و جایگزین ارزیابی انسانی نیست؛ هیچ رکوردی خودکار و غیرقابل‌بازگشت حذف نمی‌شود؛
«امتیاز ارتباط» ≠ کیفیت علمی؛ «اطمینان تخمینی» کالیبره نشده و احتمال آماری نیست؛ نبود داده = «ناموجود» نه صفر.

### معماری
- **وب (FastAPI):** احراز هویت، پروژه/پروتکل، آپلود، ساخت و مدیریت job، نتایج، export. هیچ inference یا دانلود مدلی در وب انجام نمی‌شود.
- **Worker:** `python -m app.modules.impl.smart_screen.worker` — jobها را از جدول `screening_jobs` (صف پایدار در DB) برمی‌دارد، batch به batch پردازش می‌کند، heartbeat می‌زند و پس از restart از آخرین cursor ادامه می‌دهد.
  - **مستقل (`standalone`)**: مدل E5/SPECTER2 را بارگذاری و اجرا می‌کند. روی کامپیوتر خودتان یا سرویس دارای RAM کافی.
  - **جاسازی‌شده (`embedded`)**: با `SMART_SCREEN_WORKER_ENABLED=1` داخل پردازش وب یک thread سبک اجرا می‌شود؛ **فقط** jobهای import و `lexical_only` را برمی‌دارد و هرگز مدل بارگذاری نمی‌کند.
- ارتباط worker با وب: اتصال مستقیم به **همان دیتابیس** (`DATABASE_URL`). secretها فقط از Environment خوانده می‌شوند. فایل‌ها از `STORAGE_BACKEND` خوانده می‌شوند؛ پس برای worker روی ماشین دیگر از `db` یا `s3` استفاده کنید (`local` فقط روی یک ماشین).
- روش‌های تحلیل (`SMART_SCREEN_MODEL_BACKEND` یا تنظیم هر پروژه): `e5_local` (پیش‌فرض: `intfloat/multilingual-e5-small`، پیشوند `query: `/`passage: `)، `specter2_local` (تجربی، راستی‌آزمایی نشده)، `lexical_only` (بدون مدل؛ هرگز به‌عنوان اجرای مدل AI گزارش نمی‌شود). `remote_worker` رزرو شده و هنوز پیاده‌سازی نشده.
- اگر مدل در دسترس نباشد job با وضعیت `model_unavailable` متوقف می‌شود. جایگزین واژگانی فقط اگر در تنظیم پروژه «allow_fallback» را آگاهانه روشن کرده باشید اجرا می‌شود و با برچسب `lexical_fallback` ثبت می‌گردد.

### نصب و اجرای محلی
```bash
pip install -r requirements.txt                 # وب (شامل openpyxl برای XLSX)
export SECRET_KEY=$(python -c "import secrets;print(secrets.token_hex(32))")
export DATABASE_URL=postgresql://...            # یا خالی برای SQLite محلی
export RUN_MIGRATIONS=1                          # روی PostgreSQL: alembic upgrade head  (migration 0005 جدول‌های screening_* را می‌سازد)
uvicorn app.main:app --reload

# Worker با مدل (در محیط جدا/همان محیط):
pip install -r requirements-worker.txt           # sentence-transformers + torch (حجیم: چند گیگابایت)
export HF_HOME=$HOME/.cache/hf   # یا SMART_SCREEN_MODEL_CACHE_DIR
python -m app.modules.impl.smart_screen.worker --warmup   # دانلود/گرم‌کردن مدل از Hugging Face و شروع پردازش
python -m app.modules.impl.smart_screen.worker --once     # یک دور و خروج
python -m app.modules.impl.smart_screen.worker --no-models  # فقط import و lexical_only
```
غیرفعال‌کردن مدل: `SMART_SCREEN_MODEL_BACKEND=lexical_only` یا انتخاب backend در تنظیمات پروژه. مدل هرگز در Git commit نمی‌شود.

### Environment
`SMART_SCREEN_ENABLED`, `SMART_SCREEN_MODEL_BACKEND`, `SMART_SCREEN_EMBEDDING_MODEL`, `SMART_SCREEN_MODEL_CACHE_DIR`, `SMART_SCREEN_BATCH_SIZE`,
`SMART_SCREEN_MAX_IMPORT_RECORDS` (۱۰۰۰۰)، `SMART_SCREEN_MAX_FILE_MB` (۱۰)، `SMART_SCREEN_USER_QUOTA_MB` (۱۰۰)، `SMART_SCREEN_WORKER_ENABLED` (۰)،
`SMART_SCREEN_WORKER_POLL_SECONDS`, `SMART_SCREEN_MAX_CONCURRENT_JOBS`, `SMART_SCREEN_MODEL_TIMEOUT_SECONDS`, `SMART_SCREEN_MODEL_LOAD_TIMEOUT_SECONDS`,
`SMART_SCREEN_ALLOW_FALLBACK` (۰)، `SMART_SCREEN_STALE_JOB_SECONDS`, `SMART_SCREEN_PDF_ENABLED`/`SMART_SCREEN_OCR_ENABLED` (فاز ۲؛ هنوز اثری ندارند).
محدودیت فایل و سهمیهٔ SMART SCREEN مستقل از `MAX_UPLOAD_MB`/`USER_QUOTA_MB` سایر ماژول‌هاست و آن‌ها را تغییر نمی‌دهد.
فایل‌های import پس از پردازش موفق از storage پاک می‌شوند (رکورد خام در `raw_record` می‌ماند).

### محدودیت‌های واقعی Render رایگان
- نمونهٔ رایگان RAM/CPU کافی برای مدل Transformer ندارد؛ پردازش ۵٬۰۰۰–۱۰٬۰۰۰ مقاله با E5 روی آن **سریع یا تضمین‌شده نیست**. «مدل رایگان است» ≠ «اجرای آن بدون هزینه سخت‌افزار است».
- سرویس رایگان ممکن است Sleep/Restart شود و فایل‌سیستم پایدار ندارد؛ cache مدل را پایدار فرض نکنید. job در DB می‌ماند و پس از برگشت از cursor ادامه می‌یابد.
- روی Render رایگان با `SMART_SCREEN_WORKER_ENABLED=1` فقط import، dedup و غربالگری `lexical_only` کار می‌کند. برای E5: worker را روی کامپیوتر خودتان (با `DATABASE_URL` یک Postgres قابل‌دسترس) یا سرویس worker پولی (نمونهٔ کامنت‌شده در `render.yaml`، `Dockerfile.worker`) اجرا کنید. اگر worker متصل نباشد job در صف می‌ماند و UI پیام روشن می‌دهد.
- `STORAGE_BACKEND=db` فایل‌ها را در PostgreSQL نگه می‌دارد؛ حجم‌های بزرگ‌تر → S3.

### بکاپ و بازیابی
از دیتابیس `pg_dump` بگیرید (جدول‌های `screening_*` شامل مقالات، تصمیم‌ها، تاریخچهٔ بازبینی و embeddingها). embeddingها قابل بازتولیدند و می‌توان حذفشان کرد. خروجی JSON پروژه (Export Center) برای backup منطقی کافی است.

### تست‌ها
```bash
pytest -q                                              # همه (نیازمند requirements-dev)
pytest -q tests/test_smart_screen_parsers.py tests/test_smart_screen_engine.py   # هستهٔ بدون وابستگی به DB/فریم‌ورک
SMART_SCREEN_RUN_REAL_MODEL=1 pytest -s tests/test_smart_screen_real_model.py     # مدل واقعی E5 (نیازمند اینترنت و sentence-transformers)
```
در تست‌های `test_smart_screen_api.py` و `_engine.py` encoder یک **mock** است و فقط منطق job/worker/ModelManager را می‌آزماید؛ تست مدل واقعی جداست.

### رفع خطاهای متداول
- job در صف می‌ماند → worker مناسب اجرا نیست (پنل «وضعیت worker»)؛ یا backend پروژه مدل‌محور است ولی فقط worker جاسازی‌شده فعال است.
- `model_unavailable` → اتصال به Hugging Face/RAM/نصب `requirements-worker.txt` را بررسی و job را «ادامه» دهید.
- خطای `encoding` در import → فایل را با UTF-8 ذخیره کنید. فایل‌های XML با تعریف entity رد می‌شوند.
- Excel شناسهٔ PMID را عوض می‌کند → از XLSX استفاده کنید (متنی ذخیره می‌شود) یا CSV را با Import Data باز کنید.

### وضعیت فازها
فاز ۱ (MVP) پیاده‌سازی شده است. **پیاده‌سازی نشده:** فاز ۲ (PDF/OCR/متن کامل)، اتصال به PubMed/Europe PMC/Crossref، ONNX/quantization، backend `remote_worker`، اعتبارسنجی با داده برچسب‌خورده (precision/recall/Brier/ECE)، فاز ۳. SPECTER2 کد دارد ولی روی مدل واقعی راستی‌آزمایی نشده.

## ماژول «بانک تست و آزمون‌ساز»

مسیر: `/m/question_bank` · API: `/api/question-bank/*` · کد: `app/modules/impl/question_bank/` · UI: `app/static/question-bank/`

- بانک سؤال با چهار نوع اولیه (تک‌گزینه‌ای، چندگزینه‌ای، درست/نادرست و تشریحی)، درس و دسته‌بندی درختی، سطوح دشواری، رسانه امن و گردش بازبینی.
- ورود گروهی CSV/JSON با پیش‌نمایش، تشخیص تکراری و ثبت یکپارچه؛ استخراج سؤال از PDF در این ماژول وجود ندارد.
- ساخت آزمون دستی یا تصادفی، ترکیب دشواری، جلوگیری از تکرار سؤال‌های قبلی، نسخه‌بندی Snapshot، پاسخ‌گویی با ذخیره خودکار و کنترل زمان سمت سرور.
- نقش‌های اختصاصی `manager`، `author` و `participant` همراه با محدوده دسترسی درس/دسته‌بندی؛ این نقش‌ها مستقل از نقش مرکزی پلتفرم هستند. مدیر کل از نقش `owner` موجود استفاده می‌کند.
- مایگریشن PostgreSQL: `0009_question_bank.py`. در SQLite جدول‌ها هنگام startup ساخته می‌شوند.
- راهنمای کامل API، مجوزها، پاکسازی داده نمونه و محدودیت‌های نسخه فعلی: `docs/QUESTION_BANK.md`.

## مدیریت کاربران و دسترسی اختصاصی

راهنمای راه‌اندازی، APIها، مدل دسترسی، Migration و نکات عملیاتی در [`docs/USER_MANAGEMENT.md`](docs/USER_MANAGEMENT.md) قرار دارد.

## ماژول «مرکز بازی‌ها»

ماژول مستقل `games` از مسیر `/m/games` و API با پیشوند `/api/m/games` در برنامه ثبت شده است. این ماژول از نشست، RBAC، CSRF، ماژول‌اکسس و پایگاه دادهٔ خود پلتفرم استفاده می‌کند. مالک از پنل مدیریت می‌تواند بازی‌های داخلی را ثبت/ویرایش، منتشر یا از انتشار خارج، فعال/غیرفعال و بایگانی کند؛ دسترسی را برای همهٔ کاربران واجد شرایط یا کاربران منتخب (با انقضای اختیاری) تنظیم و مجوز کاربران را لغو کند.

- مدل‌ها در `app/modules/impl/games/models.py` و migration در `migrations/versions/0014_games.py` (پس از head موجود `0013`).
- رابط کاربر در `app/static/games/` و رابط مدیریت در بخش «مرکز بازی‌ها» در `app/static/admin.js` قرار دارد.
- بازی نخست «آزمون سرعت واکنش» است. چالش و امتیاز آن با ساعت سرور محاسبه می‌شود و runtime در iframe با sandbox و CSP محدود اجرا می‌شود.
- بازی اولیه به‌صورت draft و غیرفعال seed می‌شود؛ مالک باید آن را منتشر و فعال کند.
- در این checkpoint فقط entry point داخلی `reaction` فعال است. آپلود/اجرای بسته‌های HTML، اجرای فایل Python، و بازی‌های Snake/Memory/Tic-Tac-Toe/Minesweeper/Sudoku هنوز پشتیبانی نمی‌شوند.
- پیش از استقرار، گزارش `docs/GAMES_MODULE.md` و `docs/GAMES_IMPLEMENTATION_REPORT.md` را ببینید. به‌ویژه زنجیرهٔ قدیمی Alembic از دیتابیس کاملاً خالی در `0013_marketplace` خطا دارد؛ migration جدید `0014` از head `0013` در SQLite تست شده، اما PostgreSQL در این محیط در دسترس نبوده است.

## بک‌آپ خودکار در گروه تلگرام

هر ۱ دقیقه یک zip کامل از همهٔ داده‌ها در گروه تلگرام ارسال و پین می‌شود؛ اگر دیتابیس خالی بالا بیاید، پیام پین‌شده با داده‌های فعلی ادغام می‌شود. راه‌اندازی، متغیرها و محدودیت‌ها: [`docs/BACKUP.md`](docs/BACKUP.md).
