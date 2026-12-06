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

