# ماژول فروشگاه‌ها (Marketplace)

## وضعیت فعلی

ماژول `marketplace` در رجیستری ماژول‌ها ثبت شده و API آن با prefix زیر در برنامه موجود ادغام شده است:

- UI: `/#m:marketplace` (مسیر سازگار `/m/marketplace` به hash route هدایت می‌کند)
- API: `/api/m/marketplace`

Migration افزایشی `0013_marketplace` بعد از `0012` ایجاد شده است. این Migration فقط جدول‌های با پیشوند `mp_` را ایجاد می‌کند و جدول‌های موجود را حذف یا بازسازی نمی‌کند.

## کنترل دسترسی

- دسترسی ماژول از `require_module("marketplace")` و زیرساخت موجود ماژول‌ها استفاده می‌کند.
- Vendor privilege جدا از دسترسی ماژول است.
- کاربر ابتدا درخواست فروشندگی ثبت می‌کند؛ مالک از `PUT /api/m/marketplace/admin/vendors/{user_id}` مجوزها و سقف فروشگاه را تنظیم می‌کند.
- حتی مالک برای استفاده از APIهای vendor باید صریحاً پروفایل فروشندگی فعال داشته باشد؛ دسترسی مالک به APIهای مدیریتی جداست.
- APIهای مدیریت فروشگاه، کمیسیون، دفترکل، بازپرداخت و تسویه فقط `require_owner` دارند؛ نقش admin به‌تنهایی کافی نیست.
- مالکیت فروشگاه/سفارش در مسیرهای vendor/customer با 404 برای منبع غیرمجاز کنترل می‌شود.

## مسیرهای اصلی API

- `GET /status`
- `POST /vendor/apply`, `GET /vendor/me`
- `POST /stores`, `GET /stores`, `GET /stores/{slug}`, `GET /stores/mine`
- `POST /stores/{id}/products`, `PATCH /products/{id}`, `POST /products/{id}/archive`
- `POST /stores/{id}/images`, `GET /media/{file_name}`
- `GET /products`, `GET /products/{id}`
- `GET /cart`, `POST /cart/items`, `PATCH /cart/items/{id}`, `DELETE /cart/items/{id}`
- `GET /checkout/preview`, `POST /checkout`
- `GET /vendor/orders`, `PATCH /vendor/orders/{id}/status`, `PATCH /vendor/orders/{id}/shipping`, `GET /stores/{id}/products/mine`
- `GET /vendor/finance`, `GET/PUT /vendor/payout-profile`, `POST/GET /vendor/payouts`
- `GET /orders/mine`, `GET /orders/{id}`, `POST /orders/{id}/refunds`
- owner: `/admin/overview`, `/admin/vendors`, `/admin/stores`, `/admin/products`, `/admin/commission-rules`, `/admin/ledger`, `/admin/payouts`, `/admin/refunds`

## جدول‌های Marketplace

`mp_vendor_profiles`, `mp_store_categories`, `mp_stores`, `mp_product_categories`, `mp_products`, `mp_product_images`, `mp_carts`, `mp_cart_items`, `mp_checkouts`, `mp_vendor_orders`, `mp_order_items`, `mp_payments`, `mp_payment_events`, `mp_ledger_entries`, `mp_commission_rules`, `mp_payout_profiles`, `mp_payout_requests`, `mp_refunds`, `mp_shipping_records`.

مبالغ به‌صورت integer minor units نگهداری می‌شوند. دفترکل append-only است و reference یکتا دارد. اصلاح رزرو payout با entry جبرانی انجام می‌شود. داده‌های بانکی در یک payload رمزنگاری‌شده با Fernet ذخیره می‌شوند؛ API فقط مقدار ماسک‌شده برمی‌گرداند.

## پرداخت و تسویه

در کد موجود فقط `NullGateway` وجود دارد. حتی اگر `PAYMENT_PROVIDER` مقدار دیگری داشته باشد، تا زمانی که adapter واقعی مستند و ثبت نشده باشد، checkout با HTTP 503 بسته می‌ماند. `GET /checkout/preview` فقط محاسبه server-side انجام می‌دهد و سفارش/رزرو موجودی/پرداخت ایجاد نمی‌کند.

در نتیجه در حال حاضر هیچ پرداخت واقعی، callback verification، ایجاد سفارش چندفروشگاهی نهایی، ledger posting فروش، commission posting یا vendor earning وجود ندارد. مدل‌های domain برای این بخش‌ها ایجاد شده‌اند اما orchestration آن‌ها هنوز پیاده‌سازی نشده است.

تسویه فقط پس از ایجاد موجودی واقعی در دفترکل و تأیید پروفایل قابل درخواست است. درخواست payout رزرو منفی ایجاد می‌کند؛ رد/ناموفق‌شدن entry جبرانی آزادسازی ایجاد می‌کند؛ تکمیل فقط با تأیید صریح مالک و transfer reference ثبت می‌شود. این سیستم انتقال بانکی خودکار نیست.

## تنظیمات محیطی

- `DATABASE_URL`: PostgreSQL پایدار برای استقرار تجاری/مالی در Render ضروری است. مقدار را از دیتابیس مدیریت‌شده تهیه کنید.
- `PAYMENT_PROVIDER`: فعلاً `none`؛ مقدار غیر `none` به‌تنهایی درگاه ایجاد نمی‌کند.
- `MARKETPLACE_PAYOUT_ENCRYPTION_KEY`: کلید Fernet URL-safe base64؛ با دستور زیر تولید کنید و فقط در secret environment قرار دهید:

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

- `MARKETPLACE_MAX_IMAGE_MB`: حداکثر حجم تصویر (پیش‌فرض 5، سقف قابل قبول 10).

**کلید رمزنگاری را گم نکنید:** داده‌های payout بدون همان کلید قابل رمزگشایی نخواهند بود. کلید را در backup کد یا `AI_HANDOFF.md` ننویسید.

## محدودیت‌ها و کارهای باقی‌مانده

1. انتخاب درگاه واقعی، دریافت مستندات رسمی و پیاده‌سازی adapter/callback verification/idempotency.
2. ساخت orchestration واقعی checkout چندفروشگاهی، قفل/رزرو موجودی، ایجاد snapshot سفارش و ledger postings در تراکنش اتمیک.
3. نهایی‌سازی کمیسیون روی order items، شامل fixed fee و snapshot در زمان سفارش.
4. تعیین jurisdiction/ارز/مدارک قانونی؛ بررسی payout profile فعلی فقط attestation دستی مالک با reference است و جایگزین KYC/تأیید بانکی قانونی نیست.
5. تکمیل دیجیتال delivery خصوصی، حمل و آدرس کامل، پاسخ فروشنده به refund، dispute، refund gateway و workflow بازپرداخت کامل.
6. تکمیل UI مدیریت فروشندگان/محصولات/تسویه/گزارش‌ها و داشبورد مالی فروشنده؛ UI فعلی MVP پایه است.
7. تکمیل pagination metadata، گزارش‌های مالی، export و review/reputation.
8. اجرای تست‌ها روی PostgreSQL واقعی و بررسی concurrency واقعی؛ SQLite `FOR UPDATE` را مانند PostgreSQL اعمال نمی‌کند.
9. بررسی پایداری storage؛ در Render، فایل‌های محصول با backend انتخاب‌شده ذخیره می‌شوند. برای داده‌های تجاری از PostgreSQL و برای تصاویر پرتعداد S3/R2 پایدار توصیه می‌شود.

## تست و مهاجرت

- `python -m compileall -q app migrations/versions/0013_marketplace.py`
- `pytest -q tests/test_marketplace.py tests/test_access.py tests/test_auth.py`
- `PYTHONPATH=. DATABASE_URL=sqlite+pysqlite:///... alembic upgrade head`
- migration در محیط SQLite محلی تا revision `0013` اجرا و 19 جدول `mp_` را ایجاد کرده است.
- PostgreSQL در این محیط در دسترس نبود؛ سازگاری PostgreSQL هنوز به تست integration واقعی نیاز دارد.

## اصلاحات غیرمرتبط با پرداخت (این نسخه)
- `review_store`: commit و پاسخ حتی وقتی وضعیت تغییر نکرده باشد انجام می‌شود (قبلاً در این حالت `null` برمی‌گشت و تغییر ذخیره نمی‌شد).
- تصویر محصول فقط با کلیدی پذیرفته می‌شود که همان فروشگاه آپلود کرده است (جدول جدید `mp_uploaded_images`)؛ استفاده از تصویر فروشگاه دیگر یا کلید ساختگی خطای 422 می‌دهد.
- فروشنده صاحب تصویر و مالک پلتفرم می‌توانند تصویر هنوز-منتشرنشده را پیش‌نمایش کنند (`Cache-Control: private, no-store`)؛ برای بقیه 404 است.
- فروشگاه معلق یا بسته‌شده نمی‌تواند خودش را دوباره برای بررسی ارسال کند.
- Migration `0013` اکنون schema را صریحاً تعریف می‌کند و دیگر از مدل‌های زنده ساخته نمی‌شود؛ هر تغییر بعدی مدل باید Migration جدید داشته باشد. جدول `mp_uploaded_images` به همین Migration اضافه شد (۲۰ جدول).
- پنل فروشنده تصویر کوچک محصول را نشان می‌دهد.



## به‌روزرسانی ۲۰۲۶-۱۲-۰۷: فروش واقعی، مدیریت محصول و آمار

**Migration `0016`** (افزایشی، idempotent): `auto_publish`، `delivery_info`، فیلدهای snapshot سفارش، `expires_at/paid_at`.

### پرداخت و سفارش
- `MARKETPLACE_PAYMENT_PROVIDER` = `none` | `zarinpal` | `sandbox_test`. زرین‌پال: `ZARINPAL_MERCHANT_ID` و (اختیاری) `ZARINPAL_SANDBOX=1`. مبلغ به ریال (IRR).
- `POST /checkout`: سبد → یک Checkout + یک VendorOrder برای هر فروشنده + OrderItem snapshot (قیمت، تخفیف، کمیسیون) + رزرو موجودی اتمیک؛ سپس ریدایرکت به درگاه.
- `GET /payment/callback`: فقط verify سرور‑به‑سرور تعیین‌کننده است؛ idempotent. پس از پرداخت: سفارش `paid`، ثبت `vendor_earning` (فروش منهای کمیسیون) و `platform_commission` در دفترکل، حذف از سبد.
- پرداخت ناموفق/لغو/انقضای ۳۰ دقیقه‌ای: رزرو موجودی آزاد می‌شود. پرداخت بعد از انقضا با موجودی ناکافی → وضعیت `refund_required` و اعلان مالک.
- `sandbox_test` فقط برای توسعه است و در `APP_ENV=production` غیرفعال می‌شود.

### مجوز فروشنده
مالک از تب «مدیریت بازار ← فروشندگان» کاربر را جست‌وجو و مجوزها را تیک می‌زند: ساخت فروشگاه، ثبت محصول، سفارش‌ها، آمار مالی، تسویه، سقف فروشگاه/محصول و «انتشار خودکار». ویرایش قیمت/تخفیف/موجودی نیاز به بازبینی ندارد؛ ویرایش محتوا (نام، توضیح، تصویر…) برای فروشندهٔ غیرمطمئن دوباره بازبینی می‌شود.

### محصول
قیمت، تخفیف (مبلغی یا درصدی در UI)، موجودی، SKU، دسته، چند تصویر، نوع physical/digital/service، `delivery_info` خصوصی (فقط پس از پرداخت به خریدار).

### آمار
- فروشنده: `GET /vendor/stats`, `/vendor/stats/products`, `/vendor/stats/products/{id}`, `/vendor/stats/products.csv`
- مالک: `GET /admin/stats`, `/admin/stats/vendors`, `/admin/stats/products`, `/admin/stats/products.csv`, `/admin/orders`
- فروش = سفارش پرداخت‌شده که لغو/کاملاً بازپرداخت‌شده/نیازمند بازپرداخت نیست. فروشنده بدون مجوز مالی کمیسیون و سهم خالص را نمی‌بیند.

### هنوز انجام نشده
تست روی PostgreSQL و درگاه واقعی، ارسال پیامک/اعلان بیرونی، بازپرداخت از طریق درگاه، بازگردانی موجودی هنگام بازپرداخت. (تخفیف زمان‌دار و نظرات/امتیاز در «Migration 0018» پیاده‌سازی شد.)

## کیف پول و شارژ کارت‌به‌کارت (Migration `0017`)
- مالک از «مدیریت بازار ← شارژ کیف پول» شماره کارت، نام صاحب کارت، بانک و حداقل/حداکثر مبلغ را تنظیم و فعال می‌کند.
- کاربر در تب «کیف پول» شماره کارت را می‌بیند، واریز می‌کند و مبلغ + شمارهٔ پیگیری (و اختیاری ۴ رقم آخر کارت خودش) را ثبت می‌کند. شماره کامل کارت/رمز/CVV دریافت نمی‌شود.
- موجودی فقط پس از تأیید دستی مالک (با امکان اصلاح مبلغ) اضافه می‌شود؛ تأیید دوباره 409 می‌دهد و دفترکل (`mp_wallet_entries`) با reference یکتا idempotent است.
- پرداخت سفارش با `method: "wallet"` در `POST /checkout` بدون نیاز به درگاه انجام می‌شود (کسر اتمیک + ثبت فروش و درآمد فروشنده).
- مالک می‌تواند موجودی را دستی اصلاح کند (`/admin/wallet/adjust`، با دلیل و audit).
- بازپرداخت سفارش به کیف پول هنوز خودکار نیست.

## تخفیف زمان‌دار و نظرات/امتیاز (Migration `0018`، ۲۰۲۶-۱۲-۰۷)

Migration `0018_marketplace_sales_reviews` افزایشی و idempotent است: ستون‌های جدید `mp_products` (`sale_discount_minor`, `sale_starts_at`, `sale_ends_at`, `rating_count`, `rating_sum`) و جدول `mp_product_reviews` فقط در صورت نبودن ساخته می‌شوند. downgrade عمداً غیرمخرب است.

### تخفیف زمان‌دار (فروش ویژه)
- منطق در `pricing.py` است و همهٔ مسیرها (لیست/جزئیات، سبد، preview، checkout، آمار) از همان استفاده می‌کنند.
- فعال بودن با ساعت سرور و در لحظهٔ محاسبه تعیین می‌شود؛ job زمان‌بندی لازم نیست: `sale_starts_at ≤ now < sale_ends_at` (شروع خالی = از همین حالا؛ پایان اجباری).
- اگر هم تخفیف عادی و هم زمان‌دار وجود داشته باشد، **بزرگ‌تر** اعمال می‌شود (جمع نمی‌شوند). در پاسخ API فیلدهای `discount_minor` و `final_price_minor` همیشه مقدار مؤثر هستند؛ `on_sale` و `sale_ends_at` (ISO با Z) فقط وقتی فروش ویژه واقعاً مؤثر است برمی‌گردند و برای فروش زمان‌بندی‌شده `upcoming_sale` می‌آید.
- قیمت در checkout دوباره با ساعت سرور محاسبه و در `OrderItem` (قیمت، تخفیف مؤثر) snapshot می‌شود؛ اگر تخفیف بین افزودن به سبد و پرداخت تمام شود، مبلغ عادی دریافت می‌شود.
- اعتبارسنجی: تخفیف ≤ قیمت، پایان الزامی و بعد از شروع، پایان در آینده (هنگام ثبت/تغییر)، حداکثر ۳۶۵ روز. ورودی بدون منطقهٔ زمانی UTC فرض می‌شود.
- `PATCH /products/{id}` اگر هیچ‌کدام از سه فیلد فروش ویژه را نفرستد، فروش فعلی را حفظ می‌کند؛ ارسال `sale_discount_minor: 0` آن را پاک می‌کند. تغییر فروش ویژه در audit ثبت می‌شود و نیاز به بازبینی مجدد ندارد (مثل قیمت).
- `GET /products` پارامترهای جدید: `on_sale=true`، `min_rating`، و مقادیر `sort=discount|rating` را دارد؛ فیلتر/مرتب‌سازی قیمت اکنون روی قیمت نهایی مؤثر است.

### نظرات و امتیاز
- جدول `mp_product_reviews` با یکتایی `(product_id, user_id)` و `CHECK 1..5`. امتیاز: ۱ تا ۵؛ متن اختیاری تا ۲۰۰۰ نویسه (به‌صورت متن ساده ذخیره و با `textContent` نمایش داده می‌شود).
- فقط خریدار واقعی: سفارش `payment_status=paid` برای همان محصول؛ کالای فیزیکی از وضعیت «ارسال‌شده» به بعد، دیجیتال/خدمت از لحظهٔ پرداخت.
- API: `GET /products/{id}/reviews` (خلاصه، توزیع، فهرست، `can_review`، `my_review`)، `PUT/DELETE /products/{id}/reviews/mine`، فروشنده: `GET /vendor/reviews`, `POST/DELETE /reviews/{id}/reply`، مالک: `GET /admin/reviews`, `POST /admin/reviews/{id}/moderate` (`hide|publish`).
- میانگین فقط از نظرات `published` روی خود محصول (`rating_sum/rating_count`) نگه‌داری و با هر ثبت/حذف/مخفی‌سازی بازمحاسبه می‌شود. ویرایش نویسنده، نظر مخفی‌شده را دوباره منتشر نمی‌کند.
- اعلان: به فروشنده با نظر جدید، و به نویسنده با اولین پاسخ فروشنده.

### هنوز انجام نشده
گزارش تخلف نظر توسط کاربران، تصویر در نظر، رأی «مفید بود»، صفحه‌بندی نظرات در UI (فعلاً ۳۰ نظر اول)، امتیاز سطح فروشگاه، تخفیف زمان‌دار سراسری/کدتخفیف.

### تست
`pytest -q tests/test_marketplace_sales_reviews.py tests/test_marketplace_commerce.py tests/test_marketplace.py` — فایل جدید ۱۶ تست دارد. **در محیط نگارش fastapi/pytest نصب نبود**: فقط `compileall`، `node --check` و تست منطق خالص `pricing.py` اجرا شد؛ تست‌های API اجرا نشده‌اند.
