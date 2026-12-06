# بانک تست و آزمون‌ساز

این ماژول با FastAPI و SQLAlchemy در پروژه اصلی ادغام شده و کلید ماژول آن `question_bank` است.

## راه‌اندازی

- SQLite: جداول جدید هنگام startup از طریق `Base.metadata.create_all` ساخته می‌شوند.
- PostgreSQL: مهاجرت Alembic با revision `0009` اجرا می‌شود (در صورت فعال بودن `RUN_MIGRATIONS`).
- هیچ درس، دسته‌بندی یا سطح دشواری نمونه‌ای در نصب اولیه ایجاد نمی‌شود.
- برای نمایش نمونه، مدیر کل می‌تواند از پنل ماژول یک بسته آزمایشی مستقل بسازد و همان بسته را پاکسازی کند.

## نقش‌ها و دسترسی

- `manager`: مدیریت بانک و ساختار در محدوده مجاز، بازبینی و مدیریت آزمون‌های خودش.
- `author`: ثبت و ویرایش سؤال‌های خودش و ارسال برای بازبینی.
- `participant`: مشاهده آزمون‌های منتشرشده‌ای که به آن‌ها دسترسی دارد و مشاهده نتایج خودش.
- مدیر کل پلتفرم (`owner`) دسترسی کامل دارد.

دسترسی ماژول در `qb_user_access` و محدوده درس/دسته‌بندی در `qb_user_scopes` نگهداری می‌شود. دسترسی به دسته‌بندی با `include_descendants` قابل محدودسازی است. بررسی مجوز و محدوده در سمت سرور انجام می‌شود.

## API اصلی

Base path: `/api/question-bank`

- `GET /bootstrap`, `GET /dashboard`
- `GET/POST /subjects`, `PATCH /subjects/{id}`
- `GET/POST /categories`, `PATCH /categories/{id}`
- `GET/POST /questions`, `GET/PATCH/DELETE /questions/{id}`
- `POST /questions/{id}/media`, `GET /media/{media_id}`
- `GET /reviews`, `POST /reviews/{id}/{approve|reject|revision}`
- `GET /reviews/submissions`, `POST /reviews/submissions/{id}/{approve|reject|revision}`
- `POST /imports/file`, `POST /imports/preview`, `POST /imports/{id}/commit`
- `POST /exams`, `POST /exams/build-random`, `POST /exams/{id}/versions`, `POST /exams/{id}/publish`, `POST /exams/{id}/unpublish`
- مدیریت آزمون خصوصی: `GET /exam-users`, `GET /exams/{id}/access`, `PUT /exams/{id}/access`؛ فهرست کاربران فقط حساب‌های فعال با دسترسی فعال بانک سؤال را برمی‌گرداند.
- `POST /exams/{id}/attempts`, `GET /attempts/{id}`, `PUT /attempts/{id}/answers/{version_question_id}`, `POST /attempts/{id}/submit`
- `GET /attempts/{id}/review`, `POST /attempts/{id}/grade-essay`
- `GET /results`, `GET /results/all`
- مدیریت مالک: `/admin/users`, `/admin/users/{id}/access`, `/admin/demo`

## امنیت و رفتار آزمون

- پاسخ صحیح و توضیحات پاسخ از payload آزمون فعال حذف شده‌اند؛ پاسخ‌نامه فقط پس از نمره‌دهی نهایی در مسیر review ارائه می‌شود.
- هر آزمون به نسخه immutable متصل است. تغییر انتخاب سؤال‌ها نسخه جدید می‌سازد و تلاش‌های قبلی را تغییر نمی‌دهد.
- زمان پایان در سرور کنترل می‌شود. ذخیره پاسخ با `expected_revision` و به‌روزرسانی اتمیک revision انجام می‌شود.
- ثبت نهایی idempotent است. پاسخ‌های تشریحی تا نمره‌دهی انسانی در وضعیت `grading` باقی می‌مانند.
- تصاویر فقط با امضای واقعی JPEG/PNG/WebP پذیرفته می‌شوند؛ SVG و فایل‌های اجرایی مجاز نیستند.
- ورود گروهی CSV/JSON مرحله پیش‌نمایش دارد و batch دارای خطا قابل ثبت نیست؛ commit همه ردیف‌ها را با هم انجام می‌دهد.
- پاکسازی داده آزمایشی اگر داده واقعی به زنجیره آن متصل شده باشد، متوقف می‌شود.

## قالب ورود گروهی (JSON / CSV)

راهنمای زنده و نمونهٔ آمادهٔ دانلود در همان تب «ورود گروهی» است (`GET /imports/guide`). فایل می‌تواند آرایه‌ای از سؤال‌ها یا شیئی با کلید `questions` / `rows` باشد.

```json
[
  {"subject": "زیست‌شناسی", "category": "سلول", "difficulty": "آسان", "question_type": "single_choice",
   "text": "واحد حیات چیست؟", "options": ["بافت", "سلول", "اندام"], "correct": 2,
   "explanation": "…", "source": "…"},
  {"subject": "زیست‌شناسی", "question_type": "multiple_choice", "text": "…", "options": ["…", "…", "…"], "correct": [1, 3]},
  {"subject": "زیست‌شناسی", "question_type": "true_false", "text": "…", "correct": false},
  {"subject": "زیست‌شناسی", "question_type": "essay", "text": "…"}
]
```

- درس/مبحث/سطح را می‌توان با عنوان (`subject`, `category`, `difficulty`) یا شناسه (`subject_id`, …) نوشت؛ مبحث تودرتو: `"والد > فرزند"`.
- `correct` همیشه **از ۱** شماره‌گذاری می‌شود (یا حرف A/B یا متن دقیق گزینه). برای درست/نادرست: `true/false` یا «درست/نادرست».
- `question_type` اگر نیامده باشد از روی `options` و `correct` حدس زده می‌شود (essay باید صریح نوشته شود).
- CSV: سطر عنوان لازم است؛ جداکنندهٔ `,` یا `;` یا Tab، ذخیره با UTF-8. گزینه‌ها در ستون‌های `option_1 … option_N` (یا `a … l`) و چندپاسخی در `correct` مثل `1,3`.
- قالب قدیمی (`options:[{"body":…}]` و `answer_key:{"correct":[اندیس از ۰]}` یا `{"value":true}`) هم‌چنان پذیرفته می‌شود.
- خطاها برای هر ردیف با پیام فارسی مشخص (شمارهٔ ردیف و متن کوتاه سؤال) گزارش می‌شوند؛ ثبت فقط با معتبر بودن همهٔ ردیف‌هاست.

## محدودیت‌های نسخه فعلی

- رابط کاربری مدیریت آزمون اکنون شامل تخصیص دسترسی آزمون خصوصی به کاربران مجاز، ساخت نسخه جدید، انتشار و لغو انتشار کنترل‌شده است. مشاهده تلاش‌ها و نمره‌دهی تشریحی از سطح دسترسی نتایج مدیر کل پیروی می‌کند.
- سازوکار rate limit فعلی همان محدودساز درون‌پردازشی پروژه است؛ برای چند instance باید به Redis یا ذخیره‌ساز مشترک منتقل شود.
- اعتبارسنجی فایل تصویری بر اساس امضای فرمت است؛ برای محیط production بهتر است پردازش/بازرمزگذاری تصویر و محدودیت‌های بیشتر ابعاد نیز اضافه شود.
- هیچ قابلیت PDF یا استخراج سؤال از PDF در این ماژول وجود ندارد.
