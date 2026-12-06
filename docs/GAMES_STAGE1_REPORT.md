# گزارش مرحلهٔ ۱ — SDK چرخهٔ عمر، رجیستری موتورها، بازی دوم

تاریخ: ۶ دسامبر ۲۰۲۶

## فایل‌های جدید/تغییریافته
جدید: `games/registry.py`, `games/runtime.py`, `games/engines/{__init__,reaction,tictactoe}.py`, `tests/test_games_stage1.py`, این گزارش.
تغییریافته: `games/service.py`, `games/router.py`, `static/games/games.js`, `static/admin.js`, `static/app.js` (فقط نسخهٔ asset), `docs/GAMES_MODULE.md`.
مهاجرت جدید: ندارد (head = `0014`).

## تأییدهای واقعی انجام‌شده
- `python -m compileall` روی `app` و تست جدید: موفق.
- `node --check` روی `games.js`, `admin.js` و سه اسکریپت runtime (SDK، reaction، tictactoe): موفق.
- ارزیاب دوز روی **همهٔ ۲۵۵٬۱۶۸ بازی کامل ممکن** اجرا شد: بدون خطا؛ برد/باخت با بازپخش مستقل مطابق است؛ امتیازها فقط {۱۰۰، ۸۰، ۶۰، ۴۰، ۰}.
- شبیه‌سازی runtime در DOM مجازی (Node): مکث/ادامهٔ reaction چالش را درست جابه‌جا می‌کند؛ SDK پیام با منبع/nonce اشتباه را رد می‌کند؛ بازی دوز با مکث حرکت ثبت نمی‌کند؛ خروجی بازی JS توسط ارزیاب Python تأیید شد.

## تأییدنشده (باید خودتان اجرا کنید)
- **pytest اجرا نشد**: محیط این مرحله اینترنت ندارد و FastAPI/SQLAlchemy/pytest نصب نبود. تست‌های جدید (`tests/test_games_stage1.py`) و تست‌های قبلی Games پس از این تغییر اجرا نشده‌اند. دستور: `pytest -q tests/test_games.py tests/test_games_stage1.py tests/test_games_migration.py`
- شبیه‌سازی DOM مجازی جای مرورگر واقعی را نمی‌گیرد؛ E2E و دستگاه واقعی انجام نشده.
- PostgreSQL و زنجیرهٔ migration دیتابیس خالی (blocker قدیمی `0013`) همچنان بررسی نشده‌اند.

## ریسک شناخته‌شده
تست قدیمی `test_runtime_is_sandboxed_and_has_restrictive_csp` به رشته‌های `game:init` و `event.key === 'Enter'` در HTML تکیه دارد؛ هر دو در خروجی جدید وجود دارند (SDK و اسکریپت reaction)، اما تا اجرای واقعی pytest قطعی نیست.

## مرحلهٔ ۲ (الحاقی): Memory Cards
موتور `memory` (`engines/memory.py`): دسته از شناسه/زمان شروع Session ساخته می‌شود و سرور هنگام پایان همان را بازسازی و `report.flips` را بازپخش می‌کند. امتیاز = `max(100, 1000-(moves-8)*60)`. بدون مهاجرت. Snake در مرحلهٔ بعد.
تأییدشده: منطق Python با بازی کامل/ناقص/نامعتبر/سریع، و `node --check` روی JS. **pytest اجرا نشده** (مثل مرحلهٔ ۱)؛ DOM مجازی برای این بازی اجرا نشده.

## الحاقی: Number Puzzle (`engines/numpuzzle.py`)
پازل ۳×۳؛ چیدمان اولیه از شناسه/زمان Session با حرکات تصادفی از حالت حل‌شده ساخته می‌شود (همیشه قابل‌حل). سرور `report.moves` را بازپخش و حل‌شدن را بررسی می‌کند. امتیاز = `max(100, 1000-5*moves)`. بدون مهاجرت.
تأییدشده: ۳۰۰ چیدمان معتبر/غیرحل‌شده، حل با BFS و پذیرش توسط ارزیاب، رد گزارش ناقص/خالی/سریع، `node --check`. pytest اجرا نشده.

## الحاقی: Minesweeper (`engines/minesweeper.py`)
صفحهٔ ۶×۶ با ۶ مین؛ مین‌ها از شناسه/زمان Session ساخته می‌شوند. سرور `report.taps` را با flood-fill بازپخش می‌کند (حرکت تکراری/پس از پایان/ناقص رد). برد: `max(100, 1000-5*ثانیهٔ فعال)`، باخت ۰. پرچم‌گذاری فقط سمت کلاینت است و گزارش نمی‌شود. بدون مهاجرت.
تأییدشده: ۳۹ بازی برد با حل‌کنندهٔ خودکار، باخت، رد گزارش ناقص/نامعتبر/سریع، `node --check`. pytest و DOM مجازی اجرا نشده.
