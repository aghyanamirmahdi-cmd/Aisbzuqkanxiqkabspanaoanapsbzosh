# راهنمای نصب و اولین آزمایش (لینوکس)

## آماده‌سازی در تلگرام
1. از @BotFather توکن ربات بگیرید.
2. از my.telegram.org برای اکانت آرشیو `API_ID` و `API_HASH` بگیرید.
3. سه سوپرگروه **خصوصی** جدا بسازید: آرشیو اصلی، آرشیو پشتیبان، بکاپ.
4. اکانت آرشیو را عضو هر سه و ربات را مدیر دو گروه آرشیو کنید.

## نصب
کد را در `/opt/swmc` باز کنید.

```bash
cd /opt/swmc
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env && chmod 600 .env   # مقدارها را پر کنید
python -m swmc.tg_user login
python -m swmc.doctor                    # همه باید ✅ باشند
python -m swmc.main
```

## اولین آزمایش
1. `/selftest`
2. `/addfolder آزمایش` و ارسال یک PDF با کپشن `شمارهٔ‌پوشه عنوان`
3. `/jobs` تا `VERIFIED`، سپس `/pending`، ثبت مجوز و انتشار
4. با اکانت دیگر: دریافت فایل، پیش‌نمایش، جست‌وجو
5. بازیابی آزمایشی در یک مسیر جدا (دیتابیس اصلی دست نمی‌خورد). ربات را خاموش کنید و پس از دست‌کم یک Snapshot:
   `DB_PATH=/tmp/restore-test.db python -m swmc.backup restore`

## تنظیمات اختیاری
- `FREE_DAILY_LIMIT`: سقف دریافت روزانهٔ کاربر رایگان.
- `PAYMENT_NOTE`: راهنمای واریز. طرح را با `/setplan m1 30 100000 یک‌ماهه` بسازید.

## ارتقا از v21
ربات خاموش، از `data/` کپی بگیرید، کد را جایگزین کنید. Schema خودکار به 13 می‌رود. بازگشت به v21 فقط با کپی قبلی ممکن است.

## اجرای دائمی
فایل `/etc/systemd/system/swmc.service`:

```ini
[Unit]
After=network-online.target
Wants=network-online.target

[Service]
User=swmc
WorkingDirectory=/opt/swmc
ExecStart=/opt/swmc/.venv/bin/python -m swmc.main
Restart=on-failure
RestartSec=10
UMask=0077

[Install]
WantedBy=multi-user.target
```

```bash
sudo useradd --system swmc && sudo chown -R swmc: /opt/swmc
sudo systemctl enable --now swmc
journalctl -u swmc -f
```
