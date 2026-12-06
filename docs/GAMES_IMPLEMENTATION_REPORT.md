# گزارش نهایی پیاده‌سازی ماژول مرکز بازی‌ها

**تاریخ:** ۶ دسامبر ۲۰۲۶  
**پروژهٔ ورودی:** `platform_marketplace_fixed.zip`  
**ماژول:** `games` — مرکز بازی‌ها  
**وضعیت نهایی:** **PARTIALLY COMPLETE**

> این گزارش فقط بر اساس تغییرات موجود در سورس و اجرای واقعی ابزارها نوشته شده است. وجود یک endpoint یا فایل به‌تنهایی به معنی تأیید کامل عملکرد مرورگر، PostgreSQL یا آمادگی تولید نیست.

## A. خط مبنای پروژه (Project Baseline)

### فایل‌ها و اجزای بررسی‌شده

فایل ZIP باز و ساختار موجود بررسی شد. تمرکز بررسی بر این موارد بود:

- `AI_HANDOFF.md`, `README.md`, `requirements.txt`, `render.yaml`, `alembic.ini` و پیکربندی تست.
- `app/main.py`, `app/models_registry.py`, `app/core/{db,deps,security,audit}.py`.
- `app/modules/{registry,models,access,router}.py` و پیاده‌سازی ماژول‌های Marketplace و Study Space برای الگوهای یکپارچه‌سازی.
- مدل کاربر و ادمین: `app/users/models.py`, `app/admin/router.py`, `app/admin/user_management.py`.
- رابط SPA و پنل مدیریت: `app/static/{app.js,common.js,admin.js,index.html,admin.html,style.css}`.
- `migrations/env.py` و زنجیرهٔ migrationها از `0001` تا `0013_marketplace.py`.
- `tests/conftest.py` و فایل‌های تست موجود.

### معماری موجود

- Backend: FastAPI با Routerهای صریح در `app/main.py`.
- ORM: SQLAlchemy 2 و Base موجود در `app/core/db.py`.
- Authentication: نشست Starlette و وابستگی‌های `current_user` و `require_owner`.
- Security: محافظ CSRF سراسری و rate limit موجود در پروژه.
- Module access: رجیستری `app/modules/registry.py` و `require_module`/`check_access` مرکزی.
- Frontend: Vanilla JavaScript SPA؛ viewهای ماژول در `app/static/app.js` و پنل مالک در `app/static/admin.js`.
- Database migrations: Alembic؛ head پیش از تغییر `0013` بوده است.
- Deployment: Docker/Render و پیکربندی فعلی Environment Variables.

### وضعیت واقعی baseline

فرمان اولیه: `pytest -q -x`  
نتیجه: **66 passed, 1 skipped, 1 failed in 22.26s**.

شکست موجود پیش از شروع این تغییر:

`tests/test_marketplace.py::test_image_upload_is_public_only_after_product_approval`

درخواست تصویر محصول تأییدنشده پاسخ HTTP 200 داده است، درحالی‌که تست 404 انتظار دارد. این شکست در کد Marketplace خارج از محدودهٔ Games بود و برای جلوگیری از تغییر نامرتبط دست‌کاری نشد.

اجرای اولیهٔ کل `pytest -q` در محدودهٔ زمانی محیط timeout شد. جزئیات baseline در `docs/GAMES_BASELINE.md` آمده است.

### محدودیت پایه‌ای کشف‌شده

اجرای `alembic upgrade head` روی SQLite کاملاً خالی با PYTHONPATH درست، قبل از رسیدن به migration جدید، در `0013_marketplace.py` شکست خورد: جدول `mp_vendor_profiles` قبلاً با metadata فعلی در `0001_initial.py` ساخته شده و revision `0013` دوباره آن را ایجاد می‌کند. خطا دقیقاً `sqlite3.OperationalError: table mp_vendor_profiles already exists` است. این مشکل قبل از تغییر Games وجود دارد و زنجیرهٔ قبلی در این کار اصلاح نشد.

## B. تغییرات پیاده‌سازی‌شده و فایل‌ها

### فایل‌های جدید

| فایل | تغییر و دلیل | قابلیت وابسته |
|---|---|---|
| `app/modules/impl/games/__init__.py` | ایجاد package ماژول | import و ثبت Games |
| `app/modules/impl/games/models.py` | شش مدل مستقل و قیود DB | رجیستری، مجوز، Session، آمار و علاقه‌مندی |
| `app/modules/impl/games/service.py` | منطق seed، access gate، allowlist و DTO | کنترل دسترسی سمت سرور و رجیستری بازی |
| `app/modules/impl/games/router.py` | API کاربر و مالک و runtime ایزوله | تمام endpointهای Games |
| `app/static/games/games.js` | رابط کاربر فارسی RTL و پل اجرای بازی | کتابخانه، جست‌وجو، بازی، favorites و نتیجه |
| `app/static/games/games.css` | استایل واکنش‌گرا | نمایش موبایل/تبلت/دسکتاپ |
| `migrations/versions/0014_games.py` | migration جدید بعد از `0013` | ایجاد شش جدول Games |
| `tests/test_games.py` | تست‌های دسترسی، مالکیت، آمار، اجرا و محدودسازی | regression برای Games |
| `tests/test_games_migration.py` | تست migration افزایشی روی SQLite | اطمینان از `0013 → 0014` |
| `docs/GAMES_BASELINE.md` | ثبت معماری و وضعیت تست پیش از تغییر | traceability و baseline |
| `docs/GAMES_MODULE.md` | مستند طراحی و قرارداد API/امنیت | نگهداری و توسعه بعدی |
| `docs/GAMES_IMPLEMENTATION_REPORT.md` | همین گزارش تحویل | ثبت وضعیت نهایی |

### فایل‌های موجود ویرایش‌شده

| فایل | تغییر و دلیل | قابلیت وابسته |
|---|---|---|
| `app/modules/registry.py` | ثبت `games` با عنوان «مرکز بازی‌ها» | مدیریت ماژول از پنل موجود |
| `app/models_registry.py` | import مدل‌های Games | تکمیل metadata برای ORM/Alembic/create_all |
| `app/main.py` | ثبت Router، seed کاتالوگ و route رابط | بالا آمدن ماژول در برنامه موجود |
| `app/static/app.js` | route view و بارگذاری CSS/JS Games | دسترسی از SPA |
| `app/static/admin.js` | منوی مالک و رابط مدیریت Games | ایجاد/ویرایش/وضعیت/دسترسی/آمار |
| `README.md` | افزودن خلاصه و محدودیت‌های Games | راهنمای سطح پروژه |
| `AI_HANDOFF.md` | ثبت checkpoint، نتایج تست و قدم‌های بعد | handoff برای توسعه‌دهنده بعدی |

هیچ‌یک از فایل‌ها یا ماژول‌های نامرتبط به‌صورت عمدی حذف یا بازنویسی نشدند. migrationهای قبلی تغییر نکردند.

## C. تغییرات پایگاه داده (Database Changes)

### جدول‌های جدید

1. `game_categories`
2. `games`
3. `game_access_grants`
4. `game_sessions`
5. `game_statistics`
6. `game_favorites`

### روابط، indexها و constraints

- جدول بازی دارای slug یکتا و CheckConstraint برای `publication_status`, `availability_mode`, `package_type`, `score_direction` است.
- جدول مجوز دارای unique constraint روی `(game_id, user_id)` و indexهای user/game و وضعیت فعال است.
- Session به کاربر FK با `CASCADE` و به بازی FK با `RESTRICT` دارد؛ وضعیت Session با CheckConstraint محدود شده و index تاریخچه/بازی دارد.
- آمار و علاقه‌مندی هر کاربر/بازی unique هستند.
- دسته‌بندی بازی با `ON DELETE SET NULL` به بازی متصل است.
- حذف بازی فقط بدون Session و آمار مجاز است؛ در نتیجه اطلاعات تاریخچه به حذف تصادفی وابسته نیست.

### Migration

- فایل: `migrations/versions/0014_games.py`
- revision: `0014`
- down_revision: `0013`
- اجرای SQLite از دیتابیسی که `alembic_version = 0013` داشت: **موفق**؛ head برابر `0014` و تمام شش جدول حاضر بودند.
- اجرای کامل از دیتابیس کاملاً خالی: **مسدود** در migration قبلی `0013_marketplace.py`، قبل از اجرای `0014`، به علت تکرار ایجاد `mp_vendor_profiles`.
- اجرای PostgreSQL: **انجام نشده**؛ PostgreSQL در محیط اجرا در دسترس نبود.
- اجرای downgrade/rollback: **انجام نشده**؛ downgrade جدول‌های ماژول Games را حذف می‌کند و پیش از آن backup لازم است.

در این checkpoint هیچ دیتابیس واقعی کاربر reset یا recreate نشده است؛ migration آزمایشی روی فایل SQLite موقت انجام شد.

## D. تغییرات Backend

### Endpointهای کاربر

تمام endpointها زیر `/api/m/games` هستند:

- `GET /status`
- `GET /library`
- `GET /games`
- `GET /games/{slug}`
- `POST /games/{game_id}/sessions`
- `PATCH /sessions/{session_id}`
- `POST /sessions/{session_id}/finish`
- `GET /history`
- `GET /statistics`
- `GET /favorites`
- `POST /favorites/{game_id}`
- `DELETE /favorites/{game_id}`
- `GET /runtime/{slug}?session_id=...`

### Endpointهای مالک

- `GET /admin/games`
- `POST /admin/games`
- `PATCH /admin/games/{id}`
- `POST /admin/games/{id}/publish`
- `POST /admin/games/{id}/unpublish`
- `POST /admin/games/{id}/activate`
- `POST /admin/games/{id}/disable`
- `POST /admin/games/{id}/archive`
- `DELETE /admin/games/{id}`
- `POST /admin/games/{id}/access`
- `GET /admin/games/{id}/access`
- `DELETE /admin/games/{id}/access/{user_id}`
- `GET /admin/statistics`
- `GET /admin/users/{user_id}/activity`

### احراز هویت و مجوز

- درخواست‌های کاربر به `current_user` و `require_module("games")` متکی هستند؛ `GET /status` برای نمایش علت عدم دسترسی، فقط احراز هویت را الزام می‌کند.
- تمام endpointهای مدیریتی Games با `require_owner` محافظت شده‌اند.
- middleware سراسری CSRF برای POST/PATCH/DELETE استفاده می‌شود.
- شرط انتشار، فعال‌بودن و مجوز تک‌بازی در سرویس سمت سرور بررسی می‌شود؛ `availability_mode=selected` به grant فعال و منقضی‌نشده نیاز دارد.
- endpoint grant شناسه‌های کاربر را اعتبارسنجی می‌کند، کاربر غیرفعال یا ناموجود را نمی‌پذیرد و تاریخ انقضای گذشته را رد می‌کند.
- دسترسی کاربر به Session دیگران با 404 رد می‌شود.

### اعتبارسنجی و امتیاز

- Pydantic ورودی‌ها را محدود می‌کند؛ `extra="forbid"` برای مدل‌های اصلی.
- slug الگوی محدود دارد؛ thumbnail فقط HTTPS یا مسیر داخلی `/static/` می‌پذیرد.
- entry point فقط از allowlist `reaction` پذیرفته می‌شود.
- score از body مرورگر دریافت نمی‌شود. نتیجه Reaction با زمان آماده‌شدن چالش ثبت‌شده در DB و زمان سرور محاسبه می‌شود.
- Rate limit در سطح Session start و تغییرات Session و favorite اعمال می‌شود.
- قفل ردیف User/Statistics برای serialize کردن به‌روزرسانی aggregate در PostgreSQL در کد موجود است؛ اما PostgreSQL در این محیط اجرایی تست نشده است.

## E. تغییرات Frontend

### رابط کاربر

- کتابخانهٔ بازی‌ها، دسته‌ها، recently played و favorites.
- جست‌وجوی عنوان/توضیح/دسته، کارت بازی، راهنما و دکمهٔ شروع.
- نمایش رکورد و آمار مختصر.
- پیام خالی/خطا و retry.
- اجرای Runtime در iframe sandboxed.
- کنترل خروج با تأیید، نتیجه، بازگشت و شروع دوباره.
- CSS واکنش‌گرا با متن فارسی و RTL.

### رابط مالک

- منوی «مرکز بازی‌ها» در admin.
- فرم ایجاد بازی داخلی در حالت draft.
- ویرایش نام، slug، توضیح، راهنما، دسته، تصویر، نسخه، ترتیب و دستگاه‌های پشتیبانی‌شده.
- جست‌وجو و فیلتر وضعیت؛ تفکیک وضعیت انتشار از فعال/غیرفعال.
- انتشار/لغو انتشار، فعال‌سازی/غیرفعال‌سازی، بایگانی و حذف امن با تأیید.
- تعیین دسترسی همهٔ کاربران واجد شرایط یا کاربران منتخب، انقضای اختیاری و نمایش/لغو grant.
- آمار کلی و به‌ازای بازی، به‌همراه فعالیت یک کاربر با شناسه.

### محدودیت تأیید رابط

Syntax فایل‌های JS بررسی شده، ولی مرورگر E2E، بررسی دیداری و اجرای واقعی روی دستگاه Android/iOS/Desktop در این محیط انجام نشده است. فرم تخصیص کاربر فعلاً حداکثر ۱۰۰ کاربر صفحهٔ نخست API مدیریت را بارگذاری می‌کند.

## F. قابلیت‌های کامل‌شده

موارد زیر در محدودهٔ پیاده‌سازی فعلی به کد و تست متکی‌اند:

- ثبت ماژول Games در Module Registry موجود.
- استفاده از سیستم auth، CSRF، Owner RBAC و Module Access موجود.
- جداسازی فعال‌سازی ماژول از وضعیت فعال/انتشار هر بازی.
- رجیستری مرکزی بازی‌ها و seed امن بازی اولیه به‌صورت draft/disabled.
- ایجاد و ویرایش metadata بازی داخلی از پنل مالک.
- انتشار، لغو انتشار، فعال‌سازی، غیرفعال‌سازی و بایگانی.
- تخصیص دسترسی دائمی یا دارای تاریخ انقضا به یک/چند کاربر، mode همه/منتخب و لغو مجوز.
- بررسی مجوز بازی در backend؛ مخفی‌سازی بازی غیرمجاز.
- کتابخانهٔ کاربر، جست‌وجو، دسته، اخیراً بازی‌شده، favorites و رکوردهای شخصی.
- ایجاد Session، کنترل مالکیت، پایان و ثبت آمار.
- جداسازی آمار و علاقه‌مندی بین کاربران.
- جلوگیری از پذیرش score مستقیم از مرورگر برای بازی Reaction.
- iframe sandbox، bridge با allowlist و CSP محدود.
- محدودسازی نرخ در مسیرهای منتخب.
- migration افزایشی SQLite از head `0013` و تست آن.
- مستندات `GAMES_MODULE.md`, `GAMES_BASELINE.md`, `README.md`, `AI_HANDOFF.md` و این گزارش.

## G. قابلیت‌های نیمه‌کامل

| قابلیت | وضعیت فعلی | آنچه باقی مانده |
|---|---|---|
| افزودن بازی جدید بدون تغییر کد | فقط رکورد جدید برای entry point موجود | قرارداد/SDK ثبت چند بازی داخلی یا بستهٔ تأییدشده لازم است |
| چرخهٔ عمومی بازی | Session دارای start/pause/resume/finish/abandon است | SDK مستقل Initialize/Pause/Resume/Restart/Destroy برای بازی‌های چندگانه |
| پشتیبانی device | فیلد metadata و تنظیم admin موجود است؛ UI واکنش‌گراست | تست عملی و input adapter صفحه‌کلید/لمس برای بازی‌های آینده |
| دسترسی گروهی | endpoint تا ۲۰۰ شناسه و UI multi-select موجود | جست‌وجو و صفحه‌بندی کاربران در UI (اکنون ۱۰۰ کاربر نخست) |
| آمار | total sessions/time، رکورد و activity موجود | تحلیل پیشرفته، export و retention policy |
| خطای اجرای بازی | iframe تا حدی از crash بازی جدا است | مانیتورینگ، timeout و بازسازی خودکار برای بازی‌های complex |
| امنیت امتیاز | browser score نادیده گرفته می‌شود؛ زمان سرور مرجع است | ضدautomation/anti-cheat قوی برای رقابت آنلاین |
| مهاجرت | `0014` از DB head `0013` موفق است | اصلاح chain قبلی برای دیتابیس کاملاً تازه و تست PostgreSQL |

## H. قابلیت‌های پیاده‌سازی‌نشده

- Snake، Memory Cards، Tic-Tac-Toe، Minesweeper، Number Puzzle، Sudoku و سایر بازی‌های پیشنهادی.
- سیستم upload بستهٔ HTML/JS با quarantine، validation، manifest، hashing و origin جدا.
- هر نوع اجرای فایل Python یا executable upload؛ عمداً وجود ندارد.
- SDK/manifest برای بازی‌های packaged، workflow تأیید و نسخه‌بندی بسته‌ها.
- continue/resume وضعیت بازی‌های stateful (برای Reaction کاربرد ندارد).
- کنترل‌های Pause/Resume در UI کاربر.
- جست‌وجوی کاربر و صفحه‌بندی مستقیم در modal تخصیص.
- E2E تست واقعی مرورگر و تست دستگاه‌های فیزیکی.
- اجرای آزمون migration روی PostgreSQL و rollout staging.

دلیل: اولویت داده‌شده به دسترسی امن و یک بازی کامل بود؛ اجرای کد/HTML بارگذاری‌شده بدون طراحی sandbox و origin جدا ایمن نیست. قابلیت‌های فوق نباید به‌صورت نمایشی یا با ادعای تکمیل معرفی شوند.

## I. تست‌ها و نتایج واقعی

### تست‌های Python اجراشده در batchها

| گروه/فرمان | نتیجه |
|---|---|
| `pytest -q tests/test_games.py tests/test_games_migration.py tests/test_access.py tests/test_auth.py tests/test_isolation.py tests/test_pwa.py` | **35 passed** (اجرای نهایی پس از تغییرات UI مجوز) |
| `pytest -q tests/test_marketplace.py -k 'not image_upload_is_public_only_after_product_approval'` | **17 passed, 1 deselected** |
| `pytest -q tests/test_anki.py tests/test_anki_logic.py tests/test_mindtrack.py tests/test_bot_link.py` | **50 passed** |
| `pytest -q tests/test_question_bank.py tests/test_smart_screen_api.py tests/test_smart_screen_engine.py tests/test_smart_screen_parsers.py` | **79 passed** |
| `pytest -q tests/test_study_space.py tests/test_study_space_library.py tests/test_study_space_live.py tests/test_study_space_rooms.py tests/test_study_space_timer.py` | **57 passed** |
| `pytest -q tests/test_telegram_storage.py tests/test_user_management.py` | **30 passed** |
| `pytest -q tests/test_smart_screen_real_model.py` | **1 skipped**؛ چون تنها تست این فایل skip شد، pytest code 5 داد؛ PASS محسوب نمی‌شود |

جمع batchهای Python که pass شدند: **268 passed**. یک تست Marketplace که در baseline شکست داشت، از batch Marketplace deselect شد؛ این تست به‌عنوان PASS شمرده نشده است. یک تست real-model هم skipped است.

### JavaScript و Compile

- `node --test tests/live-core.test.js`: **7 passed, 0 failed**.
- `node --check app/static/admin.js`: موفق.
- `node --check app/static/games/games.js`: موفق.
- `node --check app/static/app.js`: موفق.
- `python -m compileall -q app migrations/versions/0014_games.py`: موفق.

### محدودیت اجرای کل suite

تلاش اجرای کامل `pytest -q` در baseline timeout شد و اجرای وسیع پس از تغییرات (`pytest -q --ignore=tests/test_marketplace.py`) نیز در محدودیت زمانی محیط timeout شد. بنابراین یک اجرای واحد از کل suite با نتیجهٔ نهایی موفق در دسترس نیست. تست‌ها به‌صورت batch مستقل اجرا و خروجی واقعی هر batch ثبت شدند.

## J. بازبینی امنیت (Security Audit)

### حفاظت‌های تأییدشده در کد و تست

- Authentication از نشست موجود پلتفرم.
- Owner RBAC روی تمام endpointهای admin Games.
- Module Access و game-level authorization مستقل.
- مجوزهای منتخب و expiry سمت سرور بررسی می‌شود.
- IDOR در Session با مقایسهٔ user_id و پاسخ 404 رد می‌شود.
- statistics/history/favorites user-scoped هستند و تست جداسازی دارند.
- CSRF middleware موجود برای مسیرهای تغییردهنده فعال است؛ درخواست‌ها از helper API موجود فرانت استفاده می‌کنند.
- ورودی‌ها با Pydantic و SQLAlchemy پارامتری مدیریت می‌شوند.
- هیچ eval/exec یا dynamic import برای بازی اجرا نمی‌شود.
- iframe بدون `allow-same-origin`، با nonce bridge و CSP `connect-src 'none'` ارائه می‌شود.
- score از ورودی مرورگر پذیرفته نمی‌شود.
- rate limit برای شروع Session و سایر عملیات محدود اعمال شده است.

### حفاظت‌هایی که فقط بخشی از آن تأیید شده است

- CSP در تست endpoint بررسی شده، ولی سیاست CSP کل سایت در browser E2E با ماژول تازه آزموده نشده است.
- XSS از طریق مسیرهای فعلی عمدتاً با DOM helper/text content کاهش یافته، اما تست امنیت پویا/فازینگ اجرا نشده است.
- PostgreSQL row locking در کد لحاظ شده، ولی race/concurrency روی PostgreSQL واقعی تست نشده است.
- Runtime تنها بازی داخلی static را اجرا می‌کند؛ طراحی امنیت upload package هنوز وجود ندارد.

### ریسک‌ها و آسیب‌پذیری‌های باقیمانده

- rate limiter درون‌پردازشی است و برای چند instance قابل اتکا نیست؛ Redis/shared backend لازم است.
- زمان واکنش server-timestamp ضد جعل مستقیم score است، اما در برابر bot/automation یا شبکهٔ کم‌تأخیر anti-cheat قطعی نیست.
- Sessionهای نیمه‌کاره cleanup scheduler یا expiration job ندارند.
- بسته‌های HTML/JS بارگذاری‌شده هنوز پشتیبانی نمی‌شوند و نباید دستی داخل storage قرار گیرند و به‌عنوان بازی منتشر شوند.
- مسیر thumbnail خارجی HTTPS می‌پذیرد؛ اگر policy سازمانی منع remote image لازم دارد، باید allowlist دامنهٔ thumbnail افزوده شود.

## K. آمادگی استقرار (Deployment Readiness)

| بخش | وضعیت |
|---|---|
| سازگاری ساختاری با FastAPI/Render | Router و فایل‌های static در برنامهٔ موجود وصل شده‌اند؛ deploy واقعی انجام نشده |
| متغیر محیطی جدید Games | مورد جدیدی اضافه نشده |
| DATABASE_URL | برای دادهٔ پایدار باید PostgreSQL موجود پروژه باشد |
| Migration | `0014` از head `0013` روی SQLite تست شده؛ fresh DB به‌علت migration قدیمی blocked است |
| PostgreSQL migration | تست نشده؛ سرور PostgreSQL در دسترس نبود |
| Storage | برای Reaction به storage فایل نیاز نیست؛ بسته‌های آپلودی هنوز پیاده نشده‌اند |
| CSP/iframe | endpoint test شده؛ تست مرورگر/Render واقعی لازم است |
| Rollback | downgrade آزمایش نشده؛ backup پیش از rollback لازم است |
| Production readiness | تأیید نشده |

در Render باید `DATABASE_URL` پایدار و `RUN_MIGRATIONS=1` مطابق سازوکار فعلی تنظیم شود. اگر برنامه در Render روی SQLite ephemeral اجرا شود، داده‌ها در Restart/Deploy پایدار فرض نمی‌شوند.

**مسدودکنندهٔ اصلی دیتابیس تازه:** chain قدیمی Alembic از صفر در `0013_marketplace.py` با تکرار `mp_vendor_profiles` متوقف می‌شود. migration `0014` بعد از رفع آن از head مناسب اجرا شود. برای جلوگیری از تغییر ناخواسته در ماژول Marketplace، این اصلاح در محدوده Games اعمال نشده است.

## L. محدودیت‌های شناخته‌شده

1. یک بازی داخلی آماده است و بازی‌های دیگر ساخته نشده‌اند.
2. فقط entry point `reaction` در registry امن فعال است.
3. HTML package upload/validation/runtime و جداسازی origin آن وجود ندارد.
4. SDK یکپارچه برای lifecycle عمومی بازی‌ها وجود ندارد.
5. UI کاربر pause/resume ندارد.
6. تخصیص کاربر در UI حداکثر ۱۰۰ کاربر صفحهٔ اول را نمایش می‌دهد.
7. rate limit چند-instance-safe نیست.
8. Browser E2E/mobile device test انجام نشده است.
9. PostgreSQL migration/concurrency test انجام نشده است.
10. اجرای کامل pytest suite یکپارچه به‌دلیل timeout قابل گزارش نیست.
11. fresh Alembic chain دارای blocker قدیمی در `0013` است.

## M. قدم‌های بعدی به ترتیب اولویت

1. **قبل از deployment:** اصلاح migration chain قدیمی در یک تغییر جداگانه با تست از DB تازه، سپس اجرای همه migrations روی SQLite و PostgreSQL.
2. اجرای Games روی staging با PostgreSQL؛ بررسی seed، فعال/غیرفعال‌سازی ماژول، انتصاب مجوزها و migration rollback plan.
3. Browser E2E برای SPA، CSRF، iframe bridge، CSP، خروج/بازگشت و خطاهای runtime؛ تست روی Android/iOS/Desktop.
4. ساخت SDK قرارداد lifecycle و اضافه‌کردن بازی دوم (مثلاً Tic-Tac-Toe) به‌عنوان نمونهٔ دوم معماری چندبازی.
5. تکمیل search/pagination کاربران در modal دسترسی و امکان تخصیص/لغو در مقیاس بیشتر.
6. افزودن Session expiration/cleanup و ابزار پایش crash و خطای runtime.
7. جایگزینی in-memory rate limit با Redis برای استقرار چندنمونه‌ای.
8. تعریف anti-cheat اختصاصی و محدودیت‌های امتیاز برای بازی‌های leaderboard.
9. تنها پس از threat model: طراحی package HTML استاتیک با manifest امضاشده، validation، quarantine، object storage immutable، origin جدا و iframe sandbox محدود. اجرای فایل Python همچنان ممنوع بماند.
10. افزودن تست load/concurrency و regression کامل suite.

## N. وضعیت نهایی

**PARTIALLY COMPLETE**

**دلیل:** پایهٔ یکپارچه‌شدهٔ ماژول Games، کنترل دسترسی دو‌سطحی، مدیریت مالک، مدل‌ها، migration افزایشی از head موجود، رابط کاربر و یک بازی داخلی به‌همراه تست‌های batch اجرا شده‌اند. با این حال بازی‌های بیشتر، بسته‌های تأییدشده، SDK عمومی، E2E، تست PostgreSQL و حل migration قدیمی دیتابیس تازه هنوز انجام نشده‌اند. بنابراین وضعیت را نمی‌توان COMPLETE یا Production Ready اعلام کرد.
