# AI_HANDOFF.md — Marketplace Development Record

> این سند مرجع تداوم توسعه است. هر عامل هوش مصنوعی باید پیش از تغییر کد، این سند و سپس وضعیت واقعی کد/مایگریشن/تست‌ها را بررسی کند. ادعاهای «تأییدشده» فقط با شواهد اجرای واقعی تست ثبت می‌شوند.

## A. هویت پروژه

- نام پروژه: پلتفرم ماژولار چندکاربره (نام فنی موجود در README: Platform)
- ریشه مخزن: `platform/`
- معماری: Python، FastAPI، SQLAlchemy 2، Alembic، PostgreSQL/SQLite، رابط Vanilla JavaScript با زبان فارسی و RTL.
- استقرار هدف: Render با Docker؛ پیکربندی Blueprint در `render.yaml`.
- دامنه توسعه: افزودن ماژول چندفروشندگی با کلید `marketplace`، نام نمایشی «فروشگاه‌ها»، مسیر UI برابر `/m/marketplace` و API prefix برابر `/api/m/marketplace`.
- اصل توسعه: افزایشی و سازگار با عقب؛ هیچ اپلیکیشن جداگانه‌ای ساخته نشود، هیچ ماژول نامرتبط بازنویسی/حذف نشود و هیچ داده موجود حذف یا بازسازی نشود.

## B. معماری موجود (بررسی‌شده در فاز ۱)

### Backend و ثبت Router

- `app/main.py`: ساخت FastAPI، SessionMiddleware، CSRF سراسری، middleware امنیتی، lifespan، migration در زمان شروع برای DB غیر SQLite، bootstrap و ثبت صریح routerها.
- Routerهای موجود با `app.include_router(...)` در `create_app()` ثبت می‌شوند. Router ماژول marketplace نیز باید در همین فهرست ثبت شود.
- `app/modules/impl/`: محل پیاده‌سازی ماژول‌ها. ماژول‌های موجود: `smart_screen/`، `study_space/`، `question_bank/` و فایل‌های `anki.py` و `mindtrack.py`.
- `app/modules/registry.py`: دیکشنری `IMPLEMENTATIONS` منبع ماژول‌های قابل فعال‌سازی است؛ `seed_builtin()` رکوردهای ماژول را بدون حذف داده seed می‌کند. فعال‌سازی ماژول ثبت‌نشده در کد رد می‌شود.
- `app/modules/router.py`: API فهرست ماژول‌ها و API مدیریتی مالک؛ فعال‌سازی فقط برای کلیدهای موجود در `IMPLEMENTATIONS` مجاز است.
- `app/modules/access.py`: `check_access()`، `require_module(key)`؛ دسترسی ماژول از نقش، entitlement، اشتراک و وضعیت ماژول مشتق می‌شود.

### Authentication / Authorization / CSRF

- `app/users/models.py`: نقش‌های `owner`, `admin`, `user`؛ `ROLE_RANK`؛ مدل User و دسترسی‌های ماژولی مدیریت‌شده.
- `app/core/deps.py`: `current_user` نشست را از `request.session` می‌خواند، فعال بودن کاربر و `session_version` را کنترل می‌کند؛ `require_staff` برای admin/owner و `require_owner` فقط برای owner.
- `app/main.py`: `csrf_protect` به‌صورت dependency سراسری نصب شده؛ استثناهای محدود برای مسیرهای bot-link در `app/core/deps.py` تعریف شده‌اند.
- نکته طراحی: دسترسی به ماژول باید با `require_module("marketplace")` کنترل شود، اما این دسترسی به‌هیچ‌وجه نباید معادل Vendor privilege باشد. Vendor permissions باید مدل/سرویس مستقل داشته باشند و روی تک‌تک APIهای فروشنده بررسی شوند.

### Database / Models / Migrations

- `app/core/db.py`: SQLAlchemy Declarative `Base`، sessionmaker با `autoflush=False` و `expire_on_commit=False`، `utcnow()` به‌شکل UTC naive، نرمال‌سازی URLهای PostgreSQL و پشتیبانی SQLite.
- `app/models_registry.py`: import مدل‌ها برای تکمیل metadata در Alembic.
- `migrations/env.py`: `Base.metadata` پس از import `models_registry`؛ `compare_type=True`.
- آخرین migration موجود در مخزن: `0012` (`0012_telegram_links.py` با down_revision برابر `0011`).
- Migrationهای فعلی به‌صورت زنجیره‌ای تا `0012` هستند؛ برخی migrationها جدول را با `checkfirst=True` می‌سازند و برخی ستون‌ها را با introspection به‌شکل افزایشی اضافه می‌کنند.
- `app/main.py` برای SQLite مسیر ویژه `create_all` و ALTER افزایشی دارد؛ برای DB غیر SQLite در صورت `RUN_MIGRATIONS`، `alembic upgrade head` اجرا می‌شود. از `create_all` به‌عنوان جایگزین migration تولیدی استفاده نشود.
- هر مدل جدید باید در `app/models_registry.py` import شود و migration جدید بعد از `0012` ساخته شود. پیش از اجرا، migration باید برای PostgreSQL و SQLite بررسی شود.

### Payment / Subscription

- `app/subscriptions/gateway.py`: abstraction موجود `PaymentGateway` با متدهای `create_payment(payment, callback_url)` و `verify(params)`؛ `NullGateway` تنها gateway فعلی است؛ `GATEWAYS = {"none": NullGateway}`.
- `app/core/config.py`: `PAYMENT_PROVIDER` با مقدار پیش‌فرض `none`.
- `app/subscriptions/router.py` و `service.py`: checkout اشتراک از همین abstraction استفاده می‌کند و در نبود gateway واقعی `GatewayNotConfigured` را به خطای 501 تبدیل می‌کند.
- نتیجه قطعی: در ZIP فعلی هیچ درگاه واقعی ثبت‌شده/قابل استفاده‌ای مشاهده نشد. درگاه فروشگاه نباید موفقیت ساختگی ایجاد کند. checkout تا انتخاب Provider واقعی، مستندات رسمی API، credentials و پیکربندی تأییدشده غیرفعال می‌ماند.
- درگاه انتخابی و کشور/حوزه قضایی تسویه هنوز از طرف مالک پروژه مشخص نشده‌اند (مسدودکننده ادغام واقعی پرداخت و تصمیم‌های payout).

### Audit / Notifications / Files

- `app/core/audit.py`: توابع `audit`, `activity`, `security_event`, `get_setting`؛ مدل‌های AuditLog و ActivityLog در core موجودند.
- `app/notifications/models.py` و `router.py`: مدل‌های Notification و NotificationRead و API خواندن اعلان‌ها موجود است. اعلان‌های marketplace باید از همین زیرساخت استفاده کنند و در برابر retry idempotent باشند.
- `app/files/storage.py`: `LocalStorage`, `S3Storage`, `DbStorage` و `get_storage()`؛ فایل‌های marketplace باید با adapter موجود و با بررسی نوع/حجم/مجوز فایل یکپارچه شوند. فایل‌های خصوصی فروشنده نباید با API عمومی فایل‌ها افشا شوند.

### Frontend

- `app/static/index.html`: پوسته اصلی و بارگذاری `app.js` و `common.js`.
- `app/static/app.js`: شیء `VIEWS` برای route/hash viewها؛ صفحه ماژول از کلید `VIEWS['m:' + module_key]` ثبت می‌شود. navigation ماژول‌ها از `/api/me/dashboard` و فهرست ماژول‌ها ساخته می‌شود.
- `app/static/common.js`: توابع DOM helper، API helper، پوسته، منوی کناری/موبایل و تم. رابط موجود Vanilla JS است.
- CSS اصلی در `app/static/style.css`؛ الگوی ماژول‌های جداگانه مانند `app/static/question-bank/`، `smart-screen/` و `mindtrack/` قابل استفاده است.
- UI باید فارسی/RTL و سازگار با تم روشن/تاریک و موبایل/دسکتاپ بماند. برای marketplace باید route view ثبت و assetها به‌صورت جداگانه بارگذاری شوند، بدون تغییرات غیرضروری در navigation موجود.

### Deployment / Dependencies / Tests

- `render.yaml`: Docker web service؛ `STORAGE_BACKEND=db`؛ متغیرهای مالک و bot-link؛ Render config نباید بی‌دلیل بازنویسی شود.
- `.env.example`: `PAYMENT_PROVIDER=none` و تنظیمات فعلی؛ هیچ کلید درگاه واقعی وجود ندارد.
- `README.md`: PostgreSQL پایدار توصیه/الزام عملی برای Render؛ SQLite فایل محلی در Render رایگان پایدار نیست. Storage قابل انتخاب بین db/s3/local است.
- `requirements.txt`: FastAPI 0.115.6، SQLAlchemy 2.0.36، Alembic 1.14.0، psycopg 3.2.3، Pydantic 2.10.4، httpx 0.28.1 و سایر وابستگی‌ها. از افزودن framework فرانت‌اند خودداری شود.
- `tests/`: ۲۳ فایل تست در زمان بررسی شمارش شد؛ `tests/conftest.py` SQLite in-memory، TestClient، CSRF و fixtures مالک/کاربر را تنظیم می‌کند.
- تلاش اجرای `pytest -q` در محیط بررسی به‌دلیل محدودیت زمانی اجرای ابزار (حدود ۶۰ ثانیه) با KeyboardInterrupt متوقف شد؛ این نتیجه نه موفقیت تست است و نه شکست assertion. اجرای کامل baseline در محیط پروژه باید دوباره انجام و خروجی دقیق ثبت شود.

## C. نیازمندی‌های Marketplace

دامنه موردنیاز شامل همه موارد زیر است و صرفاً فهرست محصول کافی نیست:

1. دسترسی مستقل ماژول و Vendor privilege؛ اعطا/لغو مجوزها، تعلیق/بازگردانی فروشنده، درخواست و بررسی فروشندگی، محدودیت تعداد فروشگاه و سیاست انتشار محصول.
2. ساخت و مدیریت فروشگاه با slug یکتا، لوگو/کاور، توضیحات، دسته، اطلاعات تماس و مکان؛ وضعیت‌های draft/pending_review/approved/rejected/suspended/closed؛ فروشگاه جدید تا تأیید مالک عمومی نشود.
3. فهرست عمومی فروشگاه‌ها و محصولات تأییدشده، جست‌وجو، فیلتر، مرتب‌سازی، صفحه‌بندی، صفحات جزئیات و عدم افشای اطلاعات خصوصی فروشنده.
4. CRUD محصول، دسته‌بندی مدیریتی، انواع physical/digital/service، وضعیت moderation، قیمت‌گذاری صحیح، تخفیف، موجودی، SKU، تصاویر و اعتبارسنجی فایل.
5. سبد خرید پایدار و احراز هویت‌شده؛ محاسبه server-side؛ خرید چندفروشگاهی با یک checkout/payment و چند VendorOrder گروه‌بندی‌شده بر اساس فروشنده.
6. اتصال به gateway واقعی موجود/قابل توسعه، تأیید server-to-server مبلغ و ارز، جلوگیری از callback جعلی/replay/تکرار، idempotency و تراکنش DB؛ در نبود Provider واقعی checkout غیرفعال.
7. دفترکل مالی immutable با minor currency units، رویدادهای پرداخت/کمیسیون/درآمد/بازپرداخت/رزرو و پرداخت تسویه؛ جلوگیری از posting تکراری و اصلاح با entry جبرانی.
8. تنظیم کمیسیون سراسری/دسته/فروشگاه، fixed fee اختیاری، تاریخ اثر و تقدم روشن؛ تثبیت کمیسیون تاریخی در اقلام سفارش.
9. پروفایل تسویه خصوصی؛ رمزنگاری داده حساس در حالت سکون با کلید محیطی، نمایش ماسک‌شده، دسترسی محدود، audit و تأیید مجدد بعد از تغییر. ورود شماره حساب به‌تنهایی اثبات مالکیت نیست.
10. درخواست تسویه دستی توسط فروشنده و workflow مالک با reserve/release، کنترل همزمانی، ثبت شناسه انتقال و تأیید صریح؛ انتقال بانکی خودکار ادعا نشود.
11. سفارش، اقلام snapshot تاریخی، fulfillment فروشنده، سفارش مشتری، آدرس و حمل، tracking، تحویل دیجیتال امن و دسترسی کنترل‌شده.
12. درخواست بازپرداخت/اختلاف، بازپرداخت جزئی و کامل، gateway refund در صورت پشتیبانی، ثبت دستی مجاز و entry جبرانی؛ بازپرداخت تا تأیید واقعی موفق تلقی نشود.
13. پنل مدیریت مالک برای overview، moderation، فروشندگان، سفارش/پرداخت، مالی، گزارش و export؛ نقش admin نباید خودکار مجوز مالی مالک را بگیرد.
14. داشبورد فروشنده و تجربه خرید مشتری، فارسی-first، RTL، responsive و سازگار با تم موجود.
15. اعلان‌های فروشنده/مشتری/مالک با idempotency.
16. تست‌های دسترسی، مالکیت، پرداخت، callback، سفارش چندفروشگاهی، کمیسیون، دفترکل، رقابت payout، refund، snapshot تاریخی و APIهای owner-only.
17. مستندات Render، متغیرهای محیطی، مهاجرت و AI handoff به‌روز.

## D. طرح پایگاه داده و قواعد طراحی (طرح مبنا؛ وضعیت پیاده‌سازی در بخش S)

- مدل‌های پیشنهادی: `VendorProfile`, `VendorPermission`, `Store`, `StoreCategory`, `Product`, `ProductImage`, `ProductCategory`, `Cart`, `CartItem`, `Checkout`, `VendorOrder`, `OrderItem`, `Payment`, `PaymentEvent`, `LedgerEntry`, `CommissionRule`, `PayoutProfile`, `PayoutRequest`, `Refund`, `ShippingRecord`, `ProductReview`, `MarketplaceAudit`.
- قبل از ایجاد هر مدل باید بررسی شود آیا مدل معادل در `users`, `subscriptions`, `notifications`, `core`, `files` موجود است؛ User/Payment/Notification/Audit تکراری ساخته نشود. Payment اختصاصی Marketplace فقط در صورت نیاز مدل domain مجزا با FK/ارتباط روشن به gateway موجود باشد.
- پول با integer minor units و currency code ذخیره شود؛ از float استفاده نشود. نرخ کمیسیون به‌صورت decimal دقیق یا basis points تعریف شود و مقدار/rate snapshot هر order item ذخیره گردد.
- Ledger immutable و append-only؛ reference یکتا برای idempotency؛ balance از جمع entryهای معتبر محاسبه شود، نه cache فرانت‌اند.
- سفارش چندفروشگاهی: یک Checkout parent، یک Payment، چند VendorOrder و OrderItemهای snapshot شده؛ فقط پس از تأیید درگاه و تراکنش اتمیک فعال شوند.
- موجودی با UPDATE شرطی/قفل ردیف و تراکنش DB کنترل شود؛ SQLite/PostgreSQL رفتارها جداگانه تست شوند.
- Payout reserve باید با قفل/کنترل اتمیک و unique/idempotency مناسب مانع overspend شود؛ آزادسازی رزرو در fail/cancel و completion دقیقاً یک‌بار ثبت شود.
- وضعیت‌های سفارش، پرداخت، بازپرداخت و payout باید transitionهای مجاز مشخص داشته باشند؛ تغییر مستقیم وضعیت از ورودی کاربر ممنوع.
- حساسیت داده بانکی و jurisdiction باید پیش از انتخاب schema/رمزنگاری/retention مشخص شود.

## E. امکانات پیاده‌سازی‌شده (وضعیت به‌روزشده 2026-12-06)

- ماژول `marketplace` در `IMPLEMENTATIONS` ثبت و در `main.py` router آن ثبت شده است؛ `/m/marketplace` به hash route موجود هدایت می‌شود.
- Vendor profile/application، مجوزهای مستقل فروشنده، grant/revoke/suspend/restore و سقف فروشگاه پیاده‌سازی شده‌اند.
- Store CRUD پایه، moderation مالک، public directory، دسته‌بندی فروشگاه و محصول، جست‌وجو و جزئیات عمومی پیاده‌سازی شده‌اند.
- Product CRUD پایه، moderation، archive، featured، محدودیت قیمت/تخفیف/موجودی، upload تصاویر با بررسی signature و نمایش تصویر فقط برای محصول منتشرشده پیاده‌سازی شده‌اند.
- Cart پایدار authenticated، server-side cart totals و checkout preview گروه‌بندی‌شده بر اساس فروشنده پیاده‌سازی شده‌اند.
- Checkout واقعی عمداً disabled است و هیچ Checkout/Order/Payment نهایی ساخته نمی‌شود تا gateway واقعی نصب نشود.
- مدل‌های Checkout/VendorOrder/OrderItem/MarketplacePayment/PaymentEvent/Ledger/Commission/Payout/Refund/Shipping وجود دارند؛ اما بخشی از orchestration مالی هنوز ناتمام است.
- Payout profile با Fernet encryption در یک فیلد رمزنگاری‌شده ذخیره می‌شود؛ API اطلاعات را mask می‌کند. درخواست payout، reservation ledger، workflow دستی owner، transfer reference و entryهای release/completion پایه پیاده‌سازی شده‌اند.
- Refund request و ثبت بازپرداخت دستی توسط owner با reference و ledger adjustment پایه وجود دارد؛ gateway refund ندارد.
- ShippingRecord و API ثبت carrier/tracking/status وجود دارند؛ order creation واقعی هنوز disabled است.
- UI فارسی RTL MVP برای محصولات، فروشگاه‌ها، سبد، درخواست فروشندگی، ایجاد فروشگاه و moderation پایه مالک اضافه شده است.

## F. امکانات تأییدشده

- 14 تست Marketplace در `tests/test_marketplace.py` در آخرین اجرا PASS شدند.
- سناریوهای تست‌شده: جلوگیری از ایجاد Store بدون vendor privilege، عمومی‌نشدن Store قبل از moderation، عدم دسترسی Vendor A به Product فروشنده B، server-side cart price، checkout fail-closed، owner-only API، mask/encryption payout profile، payout reserve/completion idempotency و preview خرید چندفروشگاهی.
- تست‌های موجود پروژه در دسته‌های جداگانه اجرا شدند؛ مجموع 252 تست Python در batchهای موفق PASS شدند (جزئیات دقیق در بخش N). اجرای یکپارچه کل pytest در محدودیت زمانی محیط timeout شد.
- Node testهای `tests/live-core.test.js`: 7 passed.
- Migration روی SQLite از revision 0012 تا 0013 اجرا شد و 19 جدول `mp_` ایجاد شدند.
- PostgreSQL واقعی، payment provider واقعی و concurrency واقعی روی PostgreSQL هنوز تست نشده‌اند.

## G. کارهای ناتمام

- Phase 2 تا حد زیادی پیاده‌سازی شده اما هنوز production-verified نیست؛ Phase 3 MVP است؛ Phase 4 فقط cart/preview دارد و order creation نهایی ندارد؛ Phase 5 payment verification پیاده‌سازی نشده؛ Phase 6 تا حدی مدل/helper دارد اما ledger posting از پرداخت/کمیسیون/earning وصل نشده؛ Phase 7 manual payout پایه دارد؛ Phase 8 refund/shipping پایه و ناقص است؛ Phase 9 UI MVP است؛ Phase 10 کامل نیست.
- انتخاب Provider پرداخت واقعی و مستندات رسمی آن، sandbox/production credentials و callback semantics.
- تعیین کشور/حوزه قضایی تسویه، ارزها و الزامات قانونی KYC/account ownership.
- ساخت orchestration واقعی multi-vendor checkout و vendor order creation در تراکنش اتمیک.
- پیاده‌سازی adapter واقعی، callback/webhook server verification، amount/currency matching، replay protection و PaymentEvent idempotency.
- پیاده‌سازی inventory reservation/decrement و locking فقط در مسیر verified payment.
- اتصال commission precedence/fixed fee به OrderItem snapshot و postingهای ledger واقعی.
- Digital product secure delivery، shipping address snapshot، vendor response به refund، disputes و gateway refund.
- تکمیل admin/vendor/customer UI، pagination metadata، reports/export و notifications idempotency.
- تست integration PostgreSQL و deployment/backup/restore روی Render.
- baseline/full pytest در یک اجرای واحد به دلیل محدودیت زمانی محیط تکمیل نشد؛ batch tests اجرا شدند.

## H. باگ‌های شناخته‌شده و محدودیت‌ها

- Gateway فعلی NullGateway است؛ پرداخت واقعی در پروژه موجود نیست و marketplace checkout همیشه 503 برمی‌گرداند.
- Checkout preview فقط قیمت و grouping را محاسبه می‌کند؛ سفارش، پرداخت، stock reservation و ledger earning نمی‌سازد.
- در `app/main.py` مسیر SQLite در lifespan از `create_all` و ALTERهای افزایشی استفاده می‌کند؛ migration رسمی برای DB غیر SQLite مسیر جدا دارد.
- Render با `STORAGE_BACKEND=db` فایل‌ها را در DB نگه می‌دارد؛ برای تصویرهای پرتعداد S3/R2 مناسب‌تر است.
- Rate limit فعلی درون‌پردازشی است و برای چند instance نیاز به backend مشترک دارد.
- SQLite از `SELECT FOR UPDATE` واقعی پشتیبانی نمی‌کند؛ payout concurrency فقط باید روی PostgreSQL نهایی شود.
- payout profile manual verification فقط با reference/method توسط owner است و KYC یا اثبات حقوقی مالکیت حساب نیست.
- دیجیتال delivery خصوصی، shipping address snapshot، order orchestration و vendor response به refund هنوز کامل نیستند.
- اجرای کامل pytest در یک invocation به محدودیت زمان محیط برخورد کرد؛ batchهای مجزا موفق شدند.


## I. وضعیت درگاه پرداخت

- Provider: هیچ Provider واقعی در کد ثبت نشده؛ `PAYMENT_PROVIDER` پیش‌فرض `none` است.
- Adapter موجود: `app/subscriptions/gateway.py`، interface برابر `PaymentGateway` و implementation موجود `NullGateway`.
- روش verification موجود در abstraction: `verify(params) -> (provider_ref, paid)`؛ این interface فعلی به‌تنهایی برای تأیید amount/currency/transaction id و statusهای richer ممکن است کافی نباشد و باید بدون شکستن subscription checkout با backward compatibility توسعه یابد.
- Credentials: ارائه نشده‌اند؛ هیچ secret در این فایل ثبت نشود.
- وضعیت: پرداخت Marketplace باید disabled بماند تا Provider و API رسمی و credentials ارائه شوند.
- تصمیم لازم از مالک: نام Provider و محیط عملیاتی/sandbox، مستندات رسمی API، ارز، callback/webhook semantics، امکان refund و نیازهای امضای درخواست.

## J. سیستم مالی

- مدل‌های `LedgerEntry`, `CommissionRule`, `PayoutProfile`, `PayoutRequest`, `Refund`, `MarketplacePayment`, `PaymentEvent` پیاده‌سازی شده‌اند.
- مبالغ integer minor units هستند؛ ledger reference یکتا است؛ API عمومی برای update/delete ledger وجود ندارد؛ اصلاحات payout با compensating entries انجام می‌شود.
- کمیسیون helper precedence برابر store > category > global است؛ نرخ پیش‌فرض 0 bps. Fixed fee و snapshot کمیسیون در OrderItem هنوز به checkout واقعی متصل نشده‌اند.
- payout reserve در ledger منفی است؛ reject/failed با entry مثبت release می‌شود؛ paid با owner confirmation و transfer reference و entry صفر-مقدار `payout_completed` trace می‌شود.
- payout profile تمام holder/bank/account details را داخل یک JSON رمزنگاری‌شده با Fernet ذخیره می‌کند؛ API فقط masked response می‌دهد.
- Owner verification نیازمند verification_reference و verification_method است اما همچنان manual attestation است؛ jurisdiction/KYC نامشخص است.
- Refund request و manual_refunded owner action با transfer reference و ledger adjustment وجود دارد؛ gateway refund ندارد.
- تا اتصال gateway، هیچ earning/payment/commission posting واقعی تولید نمی‌شود؛ vendor balance واقعی از فروش ایجاد نمی‌شود.


## K. امنیت

### کنترل‌های Marketplace پیاده‌سازی‌شده

- module access با `require_module("marketplace")` مستقل از vendor privilege است.
- هر vendor API به `VendorProfile.status == active` و permission مربوط نیاز دارد؛ owner نیز برای vendor APIs به‌طور خودکار vendor محسوب نمی‌شود.
- `store_for_vendor` و مسیرهای محصول/سفارش ownership را بررسی می‌کنند و برای منبع غیرمجاز 404 می‌دهند.
- owner-only برای moderation، vendor grant/revoke/suspend/restore، commission، ledger، refund decision و payout admin؛ نقش admin معمولی کافی نیست.
- CSRF سراسری پروژه برای mutationهای session-based برقرار است.
- ورودی‌ها با Pydantic/Query و ORM parameterization کنترل می‌شوند؛ UI از DOM helper امن `h()` استفاده می‌کند، نه innerHTML.
- تصویرها allowlist JPEG/PNG/WebP، signature validation، محدودیت حجم و کلید تصادفی دارند؛ media فقط به محصول published در Store approved متصل است.
- payout data با Fernet environment key رمزنگاری و در API mask می‌شود؛ audit metadata اطلاعات بانکی خام را ثبت نمی‌کند.
- rate limit برای application/store/product/cart/payout/refund اضافه شده است.
- payout request از lock ردیف VendorProfile و unique ledger reference استفاده می‌کند؛ این حفاظت روی PostgreSQL باید integration-test شود.

### ریسک‌ها و کنترل‌های ناتمام

- callback signature/server verification، amount/currency binding، replay protection و idempotency payment هنوز وجود ندارد چون provider انتخاب نشده است.
- موجودی/سفارش/ledger transaction locking هنوز در checkout نهایی نیست؛ checkout بسته است.
- rate limiter in-memory است؛ در چند instance باید Redis/shared backend جایگزین شود.
- اثبات مالکیت حساب و KYC نیازمند jurisdiction/provider/legal policy است.
- Digital download ACL، فایل‌های خصوصی، CSRF threat review کامل، XSS review نهایی، SQL injection review و penetration test رسمی باقی مانده‌اند.
- PostgreSQL concurrency، race tests و disaster recovery باید قبل از production انجام شوند.


## L. فایل‌های تغییرکرده

### ایجادشده
- `app/modules/impl/marketplace/__init__.py`
- `app/modules/impl/marketplace/models.py`
- `app/modules/impl/marketplace/permissions.py`
- `app/modules/impl/marketplace/service.py`
- `app/modules/impl/marketplace/router.py`
- `app/static/marketplace/marketplace.js`
- `app/static/marketplace/marketplace.css`
- `migrations/versions/0013_marketplace.py`
- `tests/test_marketplace.py`
- `docs/MARKETPLACE.md`

### اصلاح‌شده
- `app/main.py`, `app/modules/registry.py`, `app/models_registry.py`, `app/static/app.js`, `.env.example`, `render.yaml`, `requirements.txt`, `AI_HANDOFF.md`.

هیچ فایل موجودی حذف نشده است. فهرست دقیق فایل‌ها را با `git status --short` در مخزن واقعی بازبینی کنید؛ ZIP اولیه metadata گیت را ارائه نمی‌کرد.


## M. وضعیت Migration

- آخرین revision فعلی: `0013`، `down_revision="0012"`.
- Migration جدید `0013_marketplace.py` فقط 19 جدول با prefix `mp_` را ایجاد می‌کند؛ جداول موجود را دستکاری نمی‌کند.
- اجرای `PYTHONPATH=. DATABASE_URL=sqlite+pysqlite:///... alembic upgrade head` روی SQLite temp DB موفق بود؛ `alembic current` برابر `0013 (head)` و 19 جدول Marketplace دیده شدند.
- PostgreSQL واقعی در محیط در دسترس نبود؛ PostgreSQL migration/integration هنوز verify نشده است.
- downgrade حذف‌کننده جداول Marketplace است؛ backup قبل از rollback الزامی است.


## N. نتایج تست

- Marketplace/Auth/Access آخرین اجرا: `pytest -q tests/test_marketplace.py tests/test_access.py tests/test_auth.py` → 27 passed (14 Marketplace + تست‌های auth/access).
- Anki/Mindtrack/PWA: 34 passed.
- Question Bank/Isolation/User management: 44 passed.
- StudySpace: 57 passed.
- `pytest -q tests/test_telegram_storage.py`: 16 passed؛ `pytest -q tests/test_marketplace.py tests/test_access.py tests/test_auth.py`: 27 passed.
- Smart Screen parser/engine/API: 55 passed.
- Bot Link: 19 passed.
- مجموع تست‌های Python اجراشده در batchهای موفق مستقل: 252 passed؛ تمام 252 تست جمع‌آوری‌شده در گروه‌های جداگانه اجرا و پاس شدند. اجرای یکپارچه یک invocation timeout شد.
- `node --test tests/live-core.test.js`: 7 passed.
- `pytest -q tests/test_smart_screen_real_model.py`: یک skip در سطح ماژول به‌دلیل پیش‌نیاز/تنظیم مدل؛ PASS نیست.
- اجرای یکپارچه `pytest -q` و batchهای بسیار بزرگ در محدودیت زمانی محیط timeout شدند؛ full-suite یک invocation تأیید نشده است.
- `python -m compileall -q app migrations/versions/0013_marketplace.py`: موفق.
- `node --check app/static/marketplace/marketplace.js` و `node --check app/static/app.js`: موفق.
- `render.yaml` با PyYAML parse شد.


## O. وضعیت استقرار

- Render blueprint اصلاح شد تا `DATABASE_URL` (دستی)، `MARKETPLACE_PAYOUT_ENCRYPTION_KEY` (دستی) و `MARKETPLACE_MAX_IMAGE_MB=5` تعریف شوند؛ دیتابیس managed PostgreSQL باید توسط مالک provision شود.
- `.env.example` دارای توضیح تولید Fernet key است؛ هیچ secret واقعی ثبت نشده است.
- پرداخت همچنان غیرفعال است؛ Render deployment انجام نشده و production readiness ادعا نمی‌شود.
- پیش از deployment: PostgreSQL پایدار، backup/restore، migration 0013، Fernet key امن و durable storage لازم‌اند.


## P. فاز جاری

- فاز جاری: **Phase 5 — Payment adapter and verified checkout**؛ مسدود به‌علت نبود Payment Provider و jurisdiction تسویه.
- Phase 2–3 به‌صورت MVP اجرا شده؛ Phase 4 فقط cart و checkout preview دارد؛ Phase 5 adapter ندارد؛ Phase 6 financial posting ناقص؛ Phase 7 payout manual پایه؛ Phase 8 refund/shipping پایه؛ Phase 9 UI MVP؛ Phase 10 integration/security/deployment نهایی نشده است.


## Q. اقدامات بعدی (اولویت‌بندی‌شده)

1. دریافت نام Provider، مستندات رسمی، sandbox credentials و callback/webhook semantics.
2. تعیین کشور/حوزه قضایی تسویه، ارزها، minor units و KYC/ownership requirements.
3. توسعه gateway adapter واقعی با verify response شامل transaction id/status/amount/currency؛ حفظ backward compatibility اشتراک.
4. پیاده‌سازی verified checkout transaction: stock locking/reservation، یک Checkout، Payment، split VendorOrder، OrderItem historical snapshot، commission و ledger postings idempotent.
5. افزودن callback forgery/replay/duplicate/amount mismatch/currency mismatch tests.
6. تکمیل دیجیتال delivery خصوصی، shipping address، refund/vendor response/dispute و gateway refund.
7. تکمیل vendor/admin/customer UI، pagination/report/export و notifications idempotency.
8. اجرای test suite کامل در CI، PostgreSQL concurrency tests، security review و Render staging.


## R. آخرین به‌روزرسانی

- تاریخ: 2026-12-06
- شرح: پیاده‌سازی افزایشی Marketplace MVP، افزودن migration 0013 و 19 جدول، APIها، UI پایه، تست‌های اختصاصی و مستندات. پرداخت واقعی همچنان به انتخاب Provider و jurisdiction وابسته است. جزئیات کامل در بخش S ثبت شده است.

## تاریخچه پیشرفت (Append-only)

- 2026-12-06 — Phase 1 شروع شد. ZIP شامل ۱۶۳ entry بررسی فهرست شد؛ فایل‌های کلیدی معماری و زیرساخت بررسی شدند. Provider واقعی پرداخت یافت نشد؛ `NullGateway` تنها implementation فعلی است. دو تلاش `pytest -q` به محدودیت زمانی ۶۰ ثانیه‌ای محیط خوردند؛ اجرای دوم تا حدود ۳۰٪ progress گزارش کرد اما summary نهایی دریافت نشد. `AI_HANDOFF.md` ایجاد شد. هیچ فایل اجرایی موجود تغییر نکرد.


## S. به‌روزرسانی اجرایی Phase 2–9 (2026-12-06)

### پیاده‌سازی و فایل‌ها

فایل‌های جدید:
- `app/modules/impl/marketplace/__init__.py`
- `app/modules/impl/marketplace/models.py`
- `app/modules/impl/marketplace/permissions.py`
- `app/modules/impl/marketplace/service.py`
- `app/modules/impl/marketplace/router.py`
- `app/static/marketplace/marketplace.js`
- `app/static/marketplace/marketplace.css`
- `migrations/versions/0013_marketplace.py`
- `tests/test_marketplace.py`
- `docs/MARKETPLACE.md`

فایل‌های موجود اصلاح‌شده:
- `app/main.py`: ثبت marketplace router و redirect برای `/m/marketplace`.
- `app/modules/registry.py`: ثبت built-in module با key=`marketplace`.
- `app/models_registry.py`: import مدل‌های Marketplace برای metadata/Alembic.
- `app/static/app.js`: ثبت view و dynamic import فرانت‌اند.
- `.env.example`: متغیرهای encryption/image size.
- `render.yaml`: متغیرهای صریح `DATABASE_URL`, `MARKETPLACE_PAYOUT_ENCRYPTION_KEY`, `MARKETPLACE_MAX_IMAGE_MB` با مقادیر دستی/اختیاری.
- `requirements.txt`: افزودن `cryptography==46.0.0`.
- `AI_HANDOFF.md`: به‌روزرسانی این سند.

هیچ فایل موجودی حذف نشده و هیچ ماژول نامرتبط عمداً بازنویسی نشده است.

### جداول

19 جدول با پیشوند `mp_`: `mp_vendor_profiles`, `mp_store_categories`, `mp_stores`, `mp_product_categories`, `mp_products`, `mp_product_images`, `mp_carts`, `mp_cart_items`, `mp_checkouts`, `mp_vendor_orders`, `mp_order_items`, `mp_payments`, `mp_payment_events`, `mp_ledger_entries`, `mp_commission_rules`, `mp_payout_profiles`, `mp_payout_requests`, `mp_refunds`, `mp_shipping_records`.

Migration: `0013`، `down_revision=0012`؛ روی SQLite temp DB با `alembic upgrade head` موفق و `alembic current` برابر `0013 (head)` مشاهده شد. 19 جدول Marketplace وجود داشتند. PostgreSQL در محیط اجرا موجود نبود. Downgrade به‌دلیل حذف جداول جدید destructive است؛ backup قبل از rollback لازم است.

### قواعد و محدودیت‌های مالی فعلی

- مبلغ‌ها integer minor units هستند.
- Ledger reference یکتا و posting helper idempotent است؛ API عمومی برای update/delete ledger وجود ندارد.
- Commission precedence helper: store > category > global؛ default نرخ 0 bps تا تنظیم مالک. Fixed fee هنوز به order posting وصل نشده.
- Payout reserve منفی balance ایجاد می‌کند؛ reject/failed با entry جبرانی balance را آزاد می‌کند؛ paid با owner confirmation و transfer reference و `payout_completed` صفر-مقدار trace ثبت می‌کند.
- payout profile فقط در `encrypted_details` با Fernet رمزنگاری می‌شود؛ پاسخ API account را mask می‌کند. کلید گم‌شده یعنی عدم امکان decrypt.
- Owner verification فعلاً manual attestation با `verification_reference` و `verification_method` است؛ KYC/تأیید بانکی قانونی نیست و jurisdiction باید مشخص شود.
- چون checkout واقعی disabled است، هیچ `customer_payment`, `vendor_earning`, `platform_commission` یا order snapshot واقعی به ledger اضافه نمی‌شود. Balance واقعی فروشنده تا اتصال پرداخت صفر/غیرقابل ایجاد است.
- Manual refund endpoint فقط با owner action و transfer reference می‌تواند refund را `manual_refunded` کند؛ درگاه refund ندارد.

### امنیت و محدودیت‌های مهم

- module access و vendor privileges مستقل‌اند.
- همه APIهای vendor نیازمند profile فعال و permission مشخص‌اند؛ vendor ownership بررسی می‌شود.
- admin endpoints مالی/moderation با `require_owner` محافظت شده‌اند.
- CSRF سراسری پروژه اعمال می‌شود.
- upload تصویر با allowlist JPEG/PNG/WebP، signature validation و size cap انجام می‌شود؛ media فقط وقتی سرو می‌شود که تصویر به محصول published در Store approved متصل باشد.
- rate limit برای vendor application، store/product creation، cart add، payout و refund افزوده شده؛ محدودساز موجود in-memory است و برای multi-instance نیازمند Redis/shared store است.
- SQLite `FOR UPDATE` واقعی مانند PostgreSQL ندارد؛ overspend/concurrency باید روی PostgreSQL تست شود.
- checkout و stock reservation واقعی پیاده نشده‌اند؛ به همین دلیل overselling از مسیر checkout فعلاً ممکن نیست چون checkout fail-closed است.

### تست‌ها و نتایج

- `pytest -q tests/test_marketplace.py tests/test_access.py tests/test_auth.py`: 27 passed در آخرین اجرای این batch.
- `pytest -q tests/test_anki.py tests/test_anki_logic.py tests/test_mindtrack.py tests/test_pwa.py`: 34 passed.
- `pytest -q tests/test_question_bank.py tests/test_isolation.py tests/test_user_management.py`: 44 passed.
- `pytest -q tests/test_study_space.py tests/test_study_space_library.py tests/test_study_space_live.py tests/test_study_space_rooms.py tests/test_study_space_timer.py`: 57 passed.
- `pytest -q tests/test_telegram_storage.py`: 16 passed؛ `pytest -q tests/test_marketplace.py tests/test_access.py tests/test_auth.py`: 27 passed.
- `pytest -q tests/test_smart_screen_parsers.py tests/test_smart_screen_engine.py tests/test_smart_screen_api.py`: 55 passed.
- `pytest -q tests/test_bot_link.py`: 19 passed.
- `node --test tests/live-core.test.js`: 7 passed.
- `pytest -q tests/test_smart_screen_real_model.py`: یک skip در سطح ماژول به‌دلیل نبود پیش‌نیاز/فعال‌نشدن اجرای مدل؛ pytest برای تنها skip کد خروجی 5 داد. این تست PASS نیست.
- دو تلاش اجرای کل `pytest -q` یا batchهای بزرگ در محیط با محدودیت زمانی حدود 60 ثانیه timeout شدند؛ خروجی نهایی کامل نداریم. جمع batchهای مستقل موفق 252 تست Python است، اما full-suite یکپارچه تأیید نشده.
- `python -m compileall -q app migrations/versions/0013_marketplace.py`: موفق.
- `node --check app/static/marketplace/marketplace.js` و `node --check app/static/app.js`: موفق.
- `render.yaml` با PyYAML parse شد.
- SQLite Alembic upgrade به `0013` موفق.

### فاز فعلی و شروع بعدی

فاز جاری: Phase 5 — Payment adapter/verification، ولی متوقف به‌علت تصمیم ضروری مالک.

اقدام‌های بعدی به‌ترتیب:
1. مالک باید Payment Provider واقعی، مستندات رسمی و sandbox credentials را تعیین کند.
2. مالک باید کشور/حوزه قضایی تسویه، currency code/minor units و الزامات KYC/ownership را تعیین کند.
3. پس از تصمیم‌ها، gateway interface بدون شکستن subscription checkout توسعه یابد؛ create/verify باید provider transaction id، status، amount و currency را برگرداند.
4. فقط پس از server-side verification، checkout paid شود؛ سپس در یک DB transaction موجودی lock/reserve، vendor orders split، OrderItem snapshots، commission و ledger entries idempotent ثبت شوند.
5. تست‌های callback forgery/replay/duplicate، amount mismatch، currency mismatch، rollback و concurrent inventory روی PostgreSQL اضافه شوند.
6. UI vendor/admin برای تمام مسیرهای مدیریت و گزارش تکمیل شود.
7. deployment فقط پس از PostgreSQL backup/restore، encryption key setup، migration verification و provider sandbox/production review انجام شود.

آخرین تغییر این سند: 2026-12-06 — ثبت وضعیت اجرایی Marketplace، migration، تست‌ها و مسدودکننده‌های پرداخت/تسویه.

## به‌روزرسانی: اصلاحات غیرپرداختی
- جدول جدید `mp_uploaded_images` (مدل `MarketplaceUpload`) مالکیت تصاویر آپلودشده را نگه می‌دارد؛ Migration 0013 اکنون ۲۰ جدول را صریح و ثابت می‌سازد (نه از `Base.metadata`).
- باگ commit در `review_store` رفع شد؛ فروشگاه suspended/closed نمی‌تواند `submit` کند؛ تصویر محصول باید از همان فروشگاه آپلود شده باشد؛ پیش‌نمایش خصوصی تصویر برای فروشنده/مالک اضافه شد.
- ۴ تست جدید در `tests/test_marketplace.py` اضافه شد (اجرا نشده؛ محیط نگارش این تغییرات fastapi/pytest نداشت). قبل از ادامه حتماً `pytest tests/test_marketplace.py` و `alembic upgrade head` (روی SQLite و PostgreSQL) را اجرا کنید.
- هنوز باز است: کمیسیون، دفترکل فروش، سفارش، پرداخت، تحویل دیجیتال و گزارش‌ها (وابسته به درگاه).


---

## Checkpoint اجرایی: ماژول Games (2026-12-06)

### وضعیت فعلی

ماژول `games` به همان پلتفرم موجود اضافه شد (اپ جداگانه ساخته نشده است). مسیر UI برابر `/m/games` و API برابر `/api/m/games` است. ماژول در `app/modules/registry.py` ثبت شده، Router در `app/main.py` درج و مدل‌ها در `app/models_registry.py` ثبت شده‌اند.

پیاده‌سازی فعلی شامل شش مدل (`GameCategory`, `Game`, `GameAccessGrant`, `GameSession`, `GameStatistics`, `GameFavorite`)، migration افزایشی `0014_games.py` با `down_revision="0013"`، API کاربران/مالک، رابط فارسی RTL، جست‌وجو و فیلتر پنل مالک، تغییر وضعیت بازی، انتخاب دستگاه‌ها، grant چندکاربره، مشاهده و لغو مجوزها، علاقه‌مندی، تاریخچه، آمار و یک Runtime ایزوله برای بازی واکنش است.

کاتالوگ اولیه با slug `reaction-challenge` در وضعیت draft، غیرفعال و selected seed می‌شود. هیچ بازی بدون اقدام صریح مالک منتشر/فعال نمی‌شود. تنها entry point تأییدشده `reaction` است؛ هیچ `eval`، `exec`، import پویا یا اجرای فایل Python آپلودی وجود ندارد.

### فایل‌های Games

- `app/modules/impl/games/__init__.py`
- `app/modules/impl/games/models.py`
- `app/modules/impl/games/service.py`
- `app/modules/impl/games/router.py`
- `app/static/games/games.js`
- `app/static/games/games.css`
- `migrations/versions/0014_games.py`
- `tests/test_games.py`
- `tests/test_games_migration.py`
- `docs/GAMES_BASELINE.md`
- `docs/GAMES_MODULE.md`
- `docs/GAMES_IMPLEMENTATION_REPORT.md`

فایل‌های یکپارچه‌سازی تغییرکرده: `app/main.py`, `app/modules/registry.py`, `app/models_registry.py`, `app/static/app.js`, `app/static/admin.js`, `README.md`, `AI_HANDOFF.md`.

### قرارداد دسترسی

- در API کاربر، `require_module("games")` به‌همراه `current_user` استفاده می‌شود.
- سطح بازی مستقل است: انتشار، فعال‌سازی، و mode دسترسی (`all` یا `selected`) باید بررسی شوند.
- حالت selected به grant فعال و منقضی‌نشده نیاز دارد؛ owner مسیرهای مدیریت را از `require_owner` می‌گیرد.
- مالکیت Session با 404 محافظت می‌شود؛ عملیات abandon فقط برای بستن Session خود کاربر حتی پس از revoke/module disable مجاز است؛ pause/resume و پایان امتیازدار مجوز جاری می‌خواهند. آمار و علاقه‌مندی‌ها بر اساس user فعلی جدا هستند.
- حذف بازی فقط بدون Session و Statistics مجاز است؛ در غیر این صورت 409 و پیشنهاد archive/disable بازگردانده می‌شود.
- iframe با `sandbox="allow-scripts"` و بدون `allow-same-origin`، nonce bridge، CSP محدود و `connect-src 'none'` ارائه می‌شود.
- امتیاز Reaction از timestamp سرور محاسبه می‌شود؛ فیلد score ارسالی مرورگر نادیده گرفته می‌شود، اما این روش ضدتقلب رقابتی/اثبات انسانی نیست.

### شواهد تست در checkpoint

Baseline پیش از تغییر: `pytest -q -x` → `66 passed, 1 skipped, 1 failed`. شکست خارج از محدوده: `tests/test_marketplace.py::test_image_upload_is_public_only_after_product_approval` (پاسخ endpoint رسانه 200 در برابر انتظار 404). این موضوع در `docs/GAMES_BASELINE.md` ثبت شده است.

پس از پیاده‌سازی، تست‌ها در batchهای مستقل اجرا شدند:

- Games + migration + access + auth + isolation + PWA: 35 passed.
- Marketplace، به‌جز تست شکست‌خوردهٔ baseline: 17 passed، 1 deselected.
- Anki + Anki logic + MindTrack + Bot link: 50 passed.
- Question Bank + Smart Screen API/Engine/Parsers: 79 passed.
- Study Space و زیرماژول‌های آن: 57 passed.
- Telegram storage + User management: 30 passed.
- در مجموع این batchهای Python: 268 passed، یک تست قدیمی Marketplace عمداً deselect و تست real-model یک skip.
- `node --test tests/live-core.test.js`: 7 passed.
- `python -m compileall -q app migrations/versions/0014_games.py`: موفق.
- `node --check` برای `app/static/admin.js`, `app/static/games/games.js`, `app/static/app.js`: موفق.
- migration SQLite از دیتابیس با `alembic_version=0013` به head `0014`: موفق.

اجرای کامل `pytest -q` یا یک batch یکپارچه در محیط محدودیت زمانی timeout شد؛ پس کل suite به‌صورت یک اجرای واحد PASS نشده است. تست `test_smart_screen_real_model.py` تنها skip شد (PASS نیست). PostgreSQL و مرورگر واقعی/دستگاه فیزیکی در این محیط تست نشده‌اند.

### مانع مهاجرت دیتابیس تازه

اجرای `alembic upgrade head` روی SQLite کاملاً خالی قبل از رسیدن به `0014` در migration قدیمی `0013_marketplace.py` شکست می‌خورد: `mp_vendor_profiles` قبلاً توسط `0001_initial.py` با metadata فعلی ایجاد شده و `0013` دوباره آن را می‌سازد. این ایراد با Games ایجاد نشده است و برای رعایت اصل عدم بازنویسی migrationهای نامرتبط، در این checkpoint دستکاری نشده. برای DB موجود در head `0013`، migration `0014` جداگانه موفق بوده. پیش از deploy fresh DB باید chain قبلی مستقل اصلاح و دوباره تست شود.

### محدودیت‌ها / قدم بعدی

1. رفع و بازبینی مستقل زنجیره migration قدیمی برای fresh DB؛ سپس اجرای زنجیره روی SQLite و PostgreSQL.
2. اجرای Browser E2E و تست touch/fullscreen روی Android/iOS/Desktop.
3. ساخت SDK قرارداد lifecycle مشترک و بازی دوم، با تست crash isolation.
4. طراحی upload کنترل‌شده برای package HTML استاتیک، امضای manifest، بررسی فایل/حجم/MIME، storage key تصادفی، origin جدا و sandbox جداگانه؛ تا قبل از این بررسی هر نوع package execution ممنوع بماند.
5. افزودن جست‌وجوی کاربر و صفحه‌بندی انتخاب کاربر در پنل دسترسی (اکنون UI فقط ۱۰۰ کاربر صفحهٔ اول را می‌آورد؛ API در هر grant تا ۲۰۰ شناسه را می‌پذیرد).
6. جایگزینی in-memory rate limit با Redis/shared store برای deployment چند instance.
7. برای رقابت واقعی، مدل امتیازدهی server-authoritative اختصاصی‌تر و ارزیابی ضد automation اضافه شود.
8. پایان خودکار Sessionهای رهاشده و پشتیبانی continue فقط برای بازی‌های stateful آینده طراحی شود.

جزئیات کامل‌تر در `docs/GAMES_MODULE.md` و `docs/GAMES_IMPLEMENTATION_REPORT.md` قرار دارد. وضعیت کلی این checkpoint: **PARTIALLY COMPLETE**؛ برای تولید/استقرار نهایی تأیید نشده است.

## Games — Stage 1 checkpoint (2026-12-06)
Engine registry + shared SDK + Tic-Tac-Toe + pause/resume UI + stale-session cleanup added; no migration.
pytest was NOT run in this stage (no network in the sandbox) — run `pytest -q tests/test_games.py tests/test_games_stage1.py` first.
See docs/GAMES_STAGE1_REPORT.md. Next planned: Stage 2 = Memory Cards + Snake engines.


## Bot link rewrite (2026-12-06)
بازنویسی اتصال سایت ↔ ربات؛ بدون migration و بدون تغییر قرارداد API/امضا (ربات/سایت قدیمی همچنان سازگارند).
- ریشه‌ها (روی کد قبلی بازتولید شد): کلید با whitespace/گیومه ← ۴۰۱ دائمی؛ redirect (POST→GET در urllib، ۳xx=شکست در سمت سایت)؛ ۵۰۳ پروکسی هنگام خواب Render به‌عنوان «کلید اشتباه» رها می‌شد؛ UA پیش‌فرض؛ شکست‌ها بی‌دلیل.
- فایل‌ها: `app/botlink/protocol.py` (جدید، فقط stdlib: پاک‌سازی، امضا، کد دلیل، `diagnose`)، `service.py` (بدون httpx؛ redirect با امضای تازه؛ `record_auth_failure`)، `router.py` (هدر `X-Bot-Link-Code`/`-Server-Time`؛ status با `fingerprint` و `hints`)، `app/core/config.py` (پاک‌سازی env + `config_errors`)، `bot/bot_link.py` و `bot/telegram_bot.py` (کلاینت مشترک `SiteClient`)، `app/static/admin.js` (نمایش hints/اثر انگشت)، `docs/BOT_LINK.md` (جدول عیب‌یابی).
- تست: `tests/test_bot_link_client.py` و `tests/test_bot_link_protocol.py` (stdlib؛ بدون fastapi اجرا می‌شوند؛ ۲۱ تست PASS در sandbox). تست‌های FastAPI جدید در انتهای `tests/test_bot_link.py` اضافه شد ولی **اجرا نشده** (در sandbox نصب fastapi ممکن نبود) — اول `pytest -q tests/test_bot_link.py` را اجرا کنید.
- تست واقعی روی Render/ربات واقعی انجام نشده؛ بعد از Deploy پنل مالک ← «اتصال ربات ↔ سایت» ← «تست همین حالا» و بخش «چرا وصل نیست» را ببینید.

## Marketplace: تخفیف زمان‌دار + نظرات و امتیاز (۲۰۲۶-۱۲-۰۷)
- فایل‌های جدید: `app/modules/impl/marketplace/pricing.py`، `reviews.py`، `migrations/versions/0018_marketplace_sales_reviews.py`، `tests/test_marketplace_sales_reviews.py`.
- فایل‌های تغییرکرده: `models.py` (ستون‌های فروش ویژه/امتیاز روی Product + مدل `ProductReview`)، `service.py` (`public_product`, `cart_view`)، `orders.py` (تخفیف مؤثر یک‌بار با `disc` محاسبه و snapshot)، `router.py` (`ProductIn`، فیلتر/مرتب‌سازی، preview، mount شدن reviews router)، `stats.py`، `static/marketplace/marketplace.js|css`، `static/app.js` (نسخهٔ کش → `20261207-3`)، `docs/MARKETPLACE.md`.
- قاعدهٔ مهم: هر جایی که قیمت نهایی لازم است باید از `pricing.effective_discount/price_fields` (یا `final_price_sql` در SQL) استفاده کند، نه `price_minor - discount_minor`.
- **اجرا نشده:** در sandbox نگارش fastapi/sqlalchemy/pytest نبود. اجرا شده: `compileall`، `node --check marketplace.js`، تست منطق خالص `pricing.py`. قبل از ادامه: `pytest -q tests/test_marketplace_sales_reviews.py tests/test_marketplace_commerce.py tests/test_marketplace.py` و `alembic upgrade head` (روی DB موجود در head `0017`).
- هشدار قبلی همچنان برقرار است: زنجیرهٔ migration روی DB کاملاً خالی (0001 ↔ 0013) مستقل از این تغییر مشکل دارد.


## Backup (Telegram) — added after stage 14

- `app/backup/`: `codec.py` (pure encode/caption/part logic), `archive.py` (consistent snapshot → zip of ALL tables + local files), `restore.py` (merge = insert-missing only), `telegram.py` (Bot API client), `service.py` (loop, pin/unpin, startup restore), `router.py` (`/api/admin/backup/*`, owner only).
- Wiring in `app/main.py`: `startup_restore()` runs BEFORE `bootstrap()`; loop started after bot-link; final backup on shutdown.
- No new tables/migrations: state lives in `settings` key `backup_state` (excluded from the archive). New models are picked up automatically via `Base.metadata`.
- Not verified here: the full pytest suite (dependencies were not installable offline); only `codec.py` was executed. Run `pytest tests/test_backup.py` first.
- Docs: `docs/BACKUP.md`.

## Games — Stage 16: «حافظهٔ تصویری» (memory_images) — 2026-12-07

- موتور جدید `app/modules/impl/games/engines/memory_images.py` (key `memory_images`, slug `memory-image-match`) در رجیستری موجود ثبت شد؛ مثل سایر بازی‌ها draft/غیرفعال seed می‌شود و فقط با publish/activate/grant مالک دیده می‌شود.
- تصاویر: جدول جدید `game_assets` (migration `0019`)، بایت‌ها در `get_storage()` مشترک. ۸ جایگاه؛ جایگاه بدون تصویر سفارشی از `games/defaults/memory_images/NN.webp` استفاده می‌کند (جایگزین‌شدنی از پنل مالک: مدیریت ← مرکز بازی‌ها ← «تصاویر بازی»).
- اعتبارسنجی تصویر در `games/assets.py` (signature واقعی JPEG/PNG/WebP، حداکثر ۳MB، ابعاد ۶۴–۴۰۹۶، بدون Pillow). کاهش حجم/thumbnail سمت مرورگر ادمین (canvas → WebP) انجام می‌شود.
- iframe بازی sandboxed و بدون کوکی است؛ تصاویر با URL امضاشدهٔ HMAC وابسته به Session فعال (`/runtime-asset/{session}/{slot}?t=`) تحویل می‌شوند. فقط موتورهای با `asset_slots>0` در CSP خود `img-src 'self'` دارند.
- نتیجه: فقط `{flips:[...]}` یک‌بار ارسال می‌شود؛ سرور دسته را از شناسه/زمان شروع Session بازسازی و بازپخش می‌کند. امتیاز = max(100, 1000 − 50×اشتباه).
- تست‌ها: `tests/test_games_memory_images.py` (+ `tests/js_memory_images_harness.js`).
