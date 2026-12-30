# Schema دیتابیس (نسخهٔ 13)

منبع حقیقت: `swmc/db.py`. Migrationها فقط افزوده می‌شوند. پیش از ارتقا کپی `*.v<N>.bak` ساخته می‌شود.

| جدول | کاربرد | در rebuild برمی‌گردد؟ |
|---|---|---|
| nodes | درخت پوشه‌ها (حذف نرم، عمق ۸) | بله |
| resources | منبع، مجوز، انتشار، هش، هشتگ، استاد، دانشگاه، سال، زبان، نوع، نسخهٔ قبلی | بله (نیازمند مانیفست) |
| archive_objects | یک ردیف برای هر آرشیو: پیام فایل، مانیفست، وضعیت | بله |
| ingestion_jobs | صف و وضعیت انتقال | از نو ساخته می‌شود |
| rights_records | منشأ، اجازهٔ بازنشر، انقضا؛ آخرین ردیف معتبر است | بله |
| folder_admins, tag_rules, synonyms, entitlements, plans | تنظیمات | بله |
| audit_logs, event_outbox | تاریخچه و پیام‌های رویداد | بله |
| sources, source_checkpoints, skips | منابع ورودی | خیر |
| users, favorites, deliveries, reports, payments | دادهٔ کاربر | خیر (فقط Snapshot) |
| api_clients, settings, checks, previews, backup_runs | عملیاتی | خیر |
| search_fts, search_dirty, search_meta | نمایهٔ جست‌وجو | خودکار ساخته می‌شود |
