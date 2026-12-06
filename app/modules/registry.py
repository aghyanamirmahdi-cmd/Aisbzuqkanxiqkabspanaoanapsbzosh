"""Module Registry: فقط ماژول‌هایی که پیاده‌سازی واقعی در کد دارند قابل فعال‌سازی‌اند.
افزودن ماژول جدید = نوشتن پکیج در app/modules/impl + افزودن کلید به IMPLEMENTATIONS.
هیچ کد دلخواه یا eval اجرا نمی‌شود."""
from sqlalchemy import select
from sqlalchemy.orm import Session
from .models import Module

REMOVED_BUILTIN_KEYS = {"study", "tools"}

IMPLEMENTATIONS = {
    "mindtrack": dict(name="مایندتَرک", icon="🧠", category="education",
                      description="همراه هوشمند مطالعه: برنامه‌ریزی هفتگی، مرور فاصله‌دار، تایمر مطالعه و تحلیل رفتار", route="/m/mindtrack", is_paid=False),
    "anki": dict(name="کارت‌های حافظه", icon="🗂️", category="education",
                 description="مثل Anki: فایل کارت (apkg، txt، csv) وارد کنید و با مرور فاصله‌دار حفظ کنید", route="/m/anki", is_paid=False),
    "smart_screen": dict(name="SMART SCREEN", icon="🔬", category="research",
                         description="غربالگری و اولویت‌بندی مقالات علمی برای مرورهای روایتی و نظام‌مند با پشتیبانی AI (تصمیم نهایی با پژوهشگر)",
                         route="/m/smart_screen", is_paid=False),
    "study_space": dict(name="StudySpace | فضای مطالعه", icon="📚", category="education",
                        description="اتاق‌های مطالعه‌ی انفرادی و گروهی، کتابخانه‌ی مشترک، تایمر تمرکز و آمار مطالعه",
                        route="/m/study_space", is_paid=False),
    "question_bank": dict(name="بانک تست و آزمون‌ساز", icon="📝", category="education",
                          description="بانک مرکزی سؤال، مدیریت و بازبینی سؤال‌ها، ساخت آزمون و تحلیل نتایج",
                          route="/m/question_bank", is_paid=False),
    "marketplace": dict(name="فروشگاه‌ها", icon="🛍️", category="commerce",
                        description="بازار چندفروشندگی، مدیریت فروشگاه و محصولات و سبد خرید", route="/m/marketplace", is_paid=False),
    "games": dict(name="مرکز بازی‌ها", icon="🎮", category="entertainment",
                   description="کتابخانهٔ بازی‌های مستقل با دسترسی و آمار اختصاصی", route="/m/games", is_paid=False),
}


def seed_builtin(db: Session) -> None:
    for key, meta in IMPLEMENTATIONS.items():
        if not db.scalar(select(Module.id).where(Module.key == key)):
            db.add(Module(key=key, is_active=True, **meta))
    # رکوردهای قدیمی این دو ماژول را بدون حذف داده‌های دیتابیس غیرفعال می‌کنیم.
    for key in REMOVED_BUILTIN_KEYS:
        legacy = db.scalar(select(Module).where(Module.key == key))
        if legacy and legacy.is_active:
            legacy.is_active = False
    db.commit()
