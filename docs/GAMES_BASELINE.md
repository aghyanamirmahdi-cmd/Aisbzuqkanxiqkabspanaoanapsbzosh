# گزارش خط مبنای ماژول مرکز بازی‌ها

تاریخ بررسی: 2026-12-06
منبع: بستهٔ `platform_marketplace_fixed.zip`

## معماری موجود

- Backend: FastAPI با `create_app()` و ثبت صریح Routerها در `app/main.py`.
- احراز هویت: نشست Starlette با کوکی `sid`؛ وابستگی‌های `current_user`، `require_owner` و محافظ CSRF در `app/core/deps.py`.
- دسترسی ماژول: رجیستری `app/modules/registry.py` و تابع مرکزی `check_access` در `app/modules/access.py`؛ مجوز ماژول از `Module.is_active` و Entitlement/Subscription محاسبه می‌شود.
- ORM: SQLAlchemy 2، مدل پایه در `app/core/db.py` و ثبت مدل‌ها از طریق `app/models_registry.py`.
- مهاجرت: Alembic؛ زنجیرهٔ خطی موجود از `0001` تا `0013` است و head پیش از تغییر `0013` (Marketplace) است.
- Frontend: برنامهٔ تک‌صفحه‌ای Vanilla JavaScript؛ مسیرهای ماژول در `app/static/app.js`، ارتباط API و CSRF در `app/static/common.js`، رابط مالک در `app/static/admin.js` و CSS مشترک در `app/static/style.css`.
- Storage: زیرساخت فایل پلتفرم موجود است؛ بستهٔ بازی آپلودشده در این مرحله فعال نمی‌شود.
- Deployment: Docker/Render؛ متغیرهای محیطی و `RUN_MIGRATIONS` در پیکربندی فعلی تعریف شده‌اند.

## فایل‌ها و قراردادهای کلیدی بررسی‌شده

- `AI_HANDOFF.md`، `README.md`، `requirements.txt`، `render.yaml`، `alembic.ini`.
- `app/main.py`، `app/models_registry.py`، `app/core/{db,deps,security,audit}.py`.
- `app/modules/{registry,models,access,router}.py` و پیاده‌سازی‌های `marketplace` و `study_space` برای الگوهای ماژول و جداسازی.
- `app/users/models.py`، `app/admin/router.py`، `app/admin/user_management.py`.
- `app/static/{app.js,common.js,admin.js,index.html,admin.html,style.css}` و UI ماژول Marketplace.
- `migrations/env.py` و تمام revisionها تا `0013_marketplace.py`.
- پیکربندی تست `tests/conftest.py` و ساختار تست‌های موجود.

## وضعیت تست پایه

فرمان: `pytest -q -x`

نتیجهٔ واقعی: `66 passed, 1 skipped, 1 failed in 22.26s`.

شکست موجود پیش از شروع پیاده‌سازی Games:
`tests/test_marketplace.py::test_image_upload_is_public_only_after_product_approval`
درخواست رسانهٔ محصول تأییدنشده پاسخ `200` می‌دهد، در حالی که تست انتظار `404` دارد. این شکست خارج از محدودهٔ ماژول Games است و در این تغییر اصلاح نمی‌شود.

اجرای اولیهٔ `pytest -q` بدون `-x` در محدودیت زمانی محیط timeout شد؛ بنابراین نتیجهٔ کامل یکپارچهٔ baseline در دسترس نبود. تست real-model در گزارش‌های موجود پروژه به‌صورت skip ثبت شده است و PASS محسوب نمی‌شود.

## ملاحظات طراحی برای Games

- Gate سطح ماژول باید از `require_module("games")` پیروی کند.
- Gate سطح بازی، مستقل از دسترسی ماژول، در سرویس Games بررسی می‌شود.
- مهاجرت بعدی باید `down_revision = "0013"` داشته باشد.
- Middleware فعلی CSP پیش‌فرض `default-src 'self'` و `frame-ancestors 'none'` دارد؛ اجرای بازی باید از مسیر محدود با sandbox و CSP مستقل و nonce انجام شود.
- Rate limit فعلی درون‌پردازشی است؛ در چند instance، به Redis یا محدودساز اشتراکی نیاز خواهد بود.
