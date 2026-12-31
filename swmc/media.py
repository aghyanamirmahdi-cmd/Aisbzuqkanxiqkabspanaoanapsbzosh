"""تشخیص ویدئو. فعلاً ابزار تشخیص محتوای ویدئو نداریم، پس ویدئو وارد و پردازش نمی‌شود."""

VIDEO_EXT = (".mp4", ".mkv", ".mov", ".avi", ".webm", ".wmv", ".flv", ".m4v", ".mpg", ".mpeg", ".3gp")
AUDIO_EXT = (".ogg", ".oga", ".opus", ".mp3", ".m4a", ".m4b", ".aac", ".wav", ".flac", ".amr", ".wma",
             ".aif", ".aiff", ".3ga", ".caf", ".mka", ".ac3", ".weba")
REFUSED = "ویدئو فعلاً پشتیبانی نمی‌شود و ثبت نشد."

# همان قاعدهٔ is_video برای پرس‌وجوی جدول resources
SQL = ("(lower(COALESCE(mime_type,'')) LIKE 'video/%' OR (lower(COALESCE(mime_type,'')) NOT LIKE 'audio/%' AND ("
       + " OR ".join(f"lower(file_name) LIKE '%{e}'" for e in VIDEO_EXT) + ")))")


def is_video(mime, name="") -> bool:
    mime = str(mime or "").lower()
    if mime.startswith("video/"):
        return True
    # «.webm» و «.mp4» گاهی فقط صدا هستند؛ نوع اعلام‌شده مقدم است
    return not mime.startswith("audio/") and str(name or "").lower().endswith(VIDEO_EXT)
