# API نسخهٔ ۱

روشن کردن: `API_PORT=8000` در `.env`. فقط روی `127.0.0.1`؛ برای دسترسی از بیرون reverse proxy با HTTPS لازم است.

کلید: `/apiclient نام` (فقط خواندن) یا با دسترسی‌های بیشتر: `/apiclient نام deliver copy admin`. لغو: `/apirevoke شماره`.
هدر: `Authorization: Bearer <key>`. توضیح ماشینی: `GET /api/v1/openapi.json`.

| مسیر | دسترسی |
|---|---|
| `GET /api/v1/catalog/folders?parent=` | read |
| `GET /api/v1/resources?q=&folder=&kind=&page=` | read |
| `GET /api/v1/resources/{id}` | read |
| `POST /api/v1/resources/{id}/deliveries` با `{"user_id": 1}` | deliver |
| `POST /api/v1/resources/{id}/report` با `{"user_id": 1, "message": ""}` | deliver |
| `POST /api/v1/resources/{id}/locations` با `{"user_id": 1}` | copy |
| `GET /api/v1/catalog/disciplines` و `/courses` | read |
| `GET /api/v1/jobs/{id}` | admin |
| `GET /api/v1/admin/storage/health` | admin |
| `POST /api/v1/admin/resources/{id}/approve` با `{"rights_status": "open_license"}` | admin |

فیلترهای فهرست: `author, university, year, language, resource_type`.

محدودیت‌ها
- `deliveries` با ربات اصلی می‌فرستد (کاربر باید start کرده باشد). ربات جایگزین از `locations` استفاده می‌کند، باید عضو آرشیو باشد و خودش `copyMessage` بزند.
- کلاینت دارای deliver یا copy دربارهٔ user_id مورد اعتماد است.
- کلاینت‌ها در Snapshot هستند ولی `rebuild` آن‌ها را برنمی‌گرداند.
- ربات اصلی هنوز مستقیم از دیتابیس می‌خواند.
