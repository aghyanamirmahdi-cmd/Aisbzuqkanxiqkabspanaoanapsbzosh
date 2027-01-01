"""عنوان فایل‌های منتشرشدهٔ مرتبط. با کتابخانهٔ خاموش چیزی خوانده نمی‌شود."""
from .. import lexicon, search, subsystem_manager

STOP = set("سلام ممنون لطفا برای درباره چیست چیه است هست دارید داریم کسی فایل جزوه کتاب منبع میشه "
           "می‌شه بفرستید که این آن یک رو را از به با در و یا من ما شما".split())


def titles(conn, question, limit=3) -> list:
    if not subsystem_manager.enabled(conn, "library"):
        return []
    words = [w for w in dict.fromkeys(lexicon.tokens(question)) if len(w) > 2 and w not in STOP][:8]
    score, names = {}, {}
    for word in words:  # جست‌وجوی هر واژه جدا؛ یک جملهٔ کامل با AND چیزی پیدا نمی‌کند
        for rid, title in search.find(conn, word, limit=10):
            score[rid] = score.get(rid, 0) + 1
            names[rid] = title
    return [names[i] for i in sorted(score, key=lambda i: (-score[i], -i))[:limit]]
