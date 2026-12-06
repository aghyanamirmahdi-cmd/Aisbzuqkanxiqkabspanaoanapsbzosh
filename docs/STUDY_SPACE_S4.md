# StudySpace — S4: مطالعه و تایمر زنده

## API (پیشوند `/api/m/study-space`، همه نیازمند ورود و عضویت فعال)
| مسیر | کار |
|---|---|
| `POST /rooms/{id}/presence` | heartbeat هر ~۱۵ث: `{state: reading|break|away, page?, file_id?}`؛ جلسه‌ی مطالعه را سرور حساب می‌کند |
| `PATCH /rooms/{id}/me` | رضایت‌ها: `share_page`, `following`, `timer_joined`, `share_live` |
| `PUT /rooms/{id}/host-page`, `POST /rooms/{id}/group` | میزبان صفحه را نشان می‌دهد / مطالعه‌ی گروهی را پیشنهاد می‌کند (مجوز `group.offer`) |
| `GET /rooms/{id}/poll?cursor=&v=` | رویدادهای جدید + حاضرین + تایمر؛ `cursor` خالی = شروع، `resync` = رویداد از دست رفته |
| `GET/POST /rooms/{id}/timer` | تایمر گروهی (کنترل: `timer.control`) |
| `GET/POST /study/timer` | تایمر شخصی روی ساعت سرور |
| `GET /time` | ساعت سرور برای هم‌ساز کردن مرورگر |
| `GET /study/stats`, `GET /rooms/{id}/stats` | آمار من / آمار گروهی (میزبان؛ فقط مطالعه‌ی داخل همان اتاق) |
| `POST /rooms/{id}/live/watch`, `GET /rooms/{id}/live/{uid}[/view]`, `PUT /rooms/{id}/live/snap` | نگاه زنده |
| `POST /rooms/{id}/live/result`, `GET /rooms/{id}/results` | نتیجه‌ی تست HTML |
| `GET /library/blob/{token}?bridge=1` | سرو HTML ایزوله با پل نگاه زنده |

## تصمیم‌ها
- **دقیقه‌ی مطالعه فقط از سرور**: جلسه با heartbeat `reading` باز و با break/away، تغییر کتاب، قطع ارتباط (>۹۰ث؛ پایان = آخرین دیده‌شدن)، خروج/اخراج/پایان اتاق بسته می‌شود. زیر ۱ دقیقه ثبت نمی‌شود، سقف ۷۲۰ دقیقه.
- **تایمر**: وضعیت «محاسبه» می‌شود نه ذخیره؛ بعد از دور آخر استراحت نیست؛ استراحت بلند بعد از هر ۴ تمرکز. در تایمر شخصی فقط تمرکزِ کامل‌شده (یا نیمه‌کاره‌ی رهاشده با skip/reset، ≥۱ دقیقه) ثبت می‌شود؛ ثبت اتمی با قفل ردیف.
- **رضایت**: صفحه‌ی دیگران فقط با `share_page` خودشان و اگر اتاق اجازه دهد؛ سرور هرگز صفحه‌ی کسی را عوض نمی‌کند.
- **نگاه زنده (تفاوت با نمونه)**: پیش‌فرض **خاموش** (opt-in)، با کلید سراسری `peek_enabled` برای ادمین. فرستنده فقط وقتی عکس می‌فرستد که کسی تماشا می‌کند و نام تماشاگران را می‌بیند. عکس لحظه‌ای دوباره پاک‌سازی می‌شود و فقط با CSP+sandbox سرو می‌شود؛ هر خواندن عضویت/رضایت/ثبت‌نام تماشاگر (TTL ۱۵ث) را دوباره بررسی می‌کند.
- **bridge.js**: پروتکل `{ss: ...}`؛ `rrReport` و `postMessage({f1:'result'})` برای فایل‌های تست قدیمی کار می‌کنند. والد باید با `SSLive.fromFrame(e, iframe.contentWindow)` پیام‌ها را اعتبارسنجی کند.
- **رویدادها** فقط نوع و شناسه دارند؛ `member.request` فقط برای کسانی که حق تأیید دارند ارسال می‌شود.

## اجرا
```
pytest tests/test_study_space*.py
node --test tests/live-core.test.js
```
Migration: `0008` (ستون‌ها فقط در صورت نبودن اضافه می‌شوند؛ جدول‌های `ss_personal_timers` و `ss_test_results` با checkfirst).
