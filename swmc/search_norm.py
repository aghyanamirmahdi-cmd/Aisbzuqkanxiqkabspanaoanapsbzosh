"""یکسان‌سازی متن فارسی."""
_MAP = str.maketrans("يكىۀ۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "یکیه01234567890123456789", "\u200c\u0640")


def norm(text):
    return " ".join(str(text).translate(_MAP).casefold().split())
