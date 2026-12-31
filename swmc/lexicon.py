"""واژه‌نامهٔ مترادف‌ها و ترکیب‌ها. هر خط یک مفهوم است؛ اولین واژه نام آن."""
import functools
import re
from pathlib import Path

from . import catalog
from .search_norm import norm

BASE = """
آناتومی|تشریح|anatomy|anatomical
فیزیولوژی|physiology|فیزیو|فیزیولوژیک
بیوشیمی|biochemistry|متابولیسم|metabolism
بافت شناسی|هیستولوژی|histology
جنین شناسی|رویان شناسی|امبریولوژی|embryology
پاتولوژی|آسیب شناسی|pathology
فارماکولوژی|داروشناسی|pharmacology|فارما
میکروب شناسی|میکروبیولوژی|microbiology|باکتری شناسی|باکتری|bacteria
ویروس شناسی|virology|ویروس|virus
انگل شناسی|parasitology|انگل|parasite
قارچ شناسی|mycology|قارچ|fungus
ایمنی شناسی|ایمونولوژی|immunology|immune
ژنتیک|genetics|ژنومیک
آمار|اپیدمیولوژی|epidemiology|biostatistics
قلب|قلبی|قلب و عروق|قلبی عروقی|cardiology|cardiac|cardiovascular|heart|cvs|ecg|نوار قلب
تنفس|تنفسی|ریه|ریوی|respiratory|lung|pulmonary
گوارش|گوارشی|gastrointestinal|digestive|کبد|liver|روده
کلیه|کلیوی|renal|kidney|نفرون|nephron|گلومرول|مجاری ادراری|urinary
اعصاب|عصبی|نورولوژی|neurology|neuroscience|مغز|brain|نخاع|neuron|نورون
غدد|اندوکرین|endocrine|endocrinology|هورمون|hormone|دیابت|diabetes
خون|خونی|هماتولوژی|hematology|blood
اندام|اسکلتی عضلانی|musculoskeletal|استخوان|bone|عضله|muscle|مفصل|ارتوپدی
سر و گردن|head and neck
تولیدمثل|تناسلی|reproductive|زنان|مامایی|gynecology|obstetrics
کودکان|اطفال|pediatrics
داخلی|internal medicine
جراحی|surgery
روانپزشکی|psychiatry|روان
پوست|dermatology|skin
چشم|ophthalmology|eye
گوش و حلق و بینی|ent
رادیولوژی|radiology|تصویربرداری|imaging
عفونی|infectious|عفونت|infection
اخلاق پزشکی|medical ethics
زیست سلولی|سلول شناسی|سیتولوژی|cell biology
آزمایشگاه|علوم آزمایشگاهی|laboratory
دندانپزشکی|دندان|دنتیستری|dentistry
پرستاری|نرسینگ|nursing
بیهوشی|هوشبری|anesthesia
توانبخشی|بازتوانی|rehabilitation
بهداشت|بهداشت عمومی|public health
"""
# واژه‌نامهٔ بزرگ: همان قالب BASE؛ خط «@درس» درسِ خط‌های بعدی است («@-» یعنی هیچ‌کدام)
GLOSSARY = (Path(__file__).with_name("glossary.txt")).read_text(encoding="utf-8")
# این واژه‌ها داخل ترکیب معنای دیگری دارند («سطح داخلی» طب داخلی نیست)
NOT_PART = {"داخلی", "روان", "اندام"}
NOT_PART_IN = {"غدد بزاقی"}  # «غدد» اینجا غدد درون‌ریز نیست
SKIP = {"LAST", "حذف", "ترک", "کره"}  # واژه‌هایی که در متن عادی معنای دیگری هم دارند


def _stem(word):
    for suffix in ("هایی", "های", "ها"):
        if word.endswith(suffix) and len(word) > len(suffix) + 2:
            return word[:-len(suffix)]
    if word.isascii() and len(word) > 4 and word.endswith("s") and not word.endswith(("ss", "is", "us")):
        return word[:-1]
    return word


def tokens(text) -> list:
    spaced = str(text).replace("_", " ").replace("\u200c", " ")
    return [_stem(t) for t in re.findall(r"[^\W_]+", norm(spaced))]


def key(phrase) -> str:
    """«سلول‌شناسی» و «سلول شناسی» یک کلید دارند."""
    return "".join(tokens(phrase))


def _segments(words, names, own):
    """(شروع، طول، کلید) برای اجزای شناخته‌شدهٔ ترکیب own، بدون خود آن."""
    i = 0
    while i < len(words):
        for size in range(len(words) - i, 0, -1):
            joined = "".join(words[i:i + size])
            if joined not in names and joined.startswith("و") and size == 1:
                joined = joined[1:]
            if names.get(joined, own) != own:
                yield i, size, joined
                i += size
                break
        else:
            i += 1


@functools.lru_cache(maxsize=None)
def _base():
    """(کلید → نام مفهوم، نام مفهوم → مجموعهٔ مفاهیم، بلندترین ترکیب، نام مفهوم → درسِ بخش)."""
    names, longest = {}, 1
    for line in BASE.strip().split("\n"):
        terms = line.split("|")
        names.update({key(t): terms[0] for t in terms})
        longest = max(longest, *(len(tokens(t)) for t in terms))
    core = set(names.values())
    section, sections = None, {}
    for line in GLOSSARY.split("\n"):
        if line.startswith("@"):
            section = None if line == "@-" else line[1:].strip()
            continue
        terms = [t for t in line.strip().split("|") if t and t not in SKIP]
        if not terms:
            continue
        # اگر یکی از واژه‌ها از قبل شناخته شده، خط به همان مفهوم می‌پیوندد
        name = next((names[key(t)] for t in terms if key(t) in names), terms[0])
        if section and name not in core:
            sections.setdefault(name, section)
        for term in terms:
            names.setdefault(key(term), name)
            longest = max(longest, len(tokens(term)))

    meanings = {}

    def meaning(name):
        """ترکیب، مفهوم اجزایش را هم دارد: «آناتومی سطحی» زیر «آناتومی» هم پیدا می‌شود.
        اگر همهٔ واژه‌ها شناخته‌شده باشند («فیزیولوژی کلیه») همان اجزا کافی است."""
        if name not in meanings:
            meanings[name] = {name}
            words, parts, covered = tokens(name), set(), 0
            if name not in core and name not in NOT_PART_IN and len(words) > 1:
                for i, size, joined in _segments(words, names, name):
                    if size == 1 and words[i] in NOT_PART:
                        continue
                    parts |= meaning(names[joined])
                    covered += size
                if parts:
                    meanings[name] = parts if covered == len(words) else parts | {name}
        return meanings[name]

    for name in set(names.values()):
        meaning(name)
    return names, meanings, longest, sections


def index(conn=None) -> dict:
    """{کلید واژه: مجموعهٔ مفاهیم}. واژه‌های مدیر بر واژه‌نامه مقدم‌اند."""
    names, meanings = _base()[:2]
    table = {term: meanings[name] for term, name in names.items()}
    if conn is not None:
        for term, concept in conn.execute("SELECT term,concept FROM synonyms"):
            table[term] = meanings.get(concept, {concept})
    return table


def _spans(words, table):
    """(کلید، شروع، طول) با تکرار؛ بلندترین ترکیب اول تطبیق داده می‌شود."""
    i, longest = 0, _base()[2]
    while i < len(words):
        for size in range(min(longest, len(words) - i), 0, -1):
            joined = "".join(words[i:i + size])
            if joined not in table and joined.startswith("و") and size == 1:
                joined = joined[1:]
            if joined in table:
                yield joined, i, size
                i += size
                break
        else:
            i += 1


def _matches(text, table):
    """کلیدهای پیداشده، با تکرار."""
    return (term for term, _, _ in _spans(tokens(text), table))


def phrases(text, table) -> list:
    """واژه‌های پیداشده با فاصلهٔ اصلی‌شان، با تکرار."""
    words = tokens(text)
    return [term if size == 1 else " ".join(words[start:start + size])
            for term, start, size in _spans(words, table)]


def concepts(text, table) -> set:
    return set().union(*(table[t] for t in _matches(text, table)))


def chances(parts, table) -> dict:
    """{درس: درصد} از [(متن، وزن)]. هر واژهٔ پیداشده، با هر بار تکرار، به درس‌هایش رأی می‌دهد."""
    names, _, _, sections = _base()
    subjects = {line.split("|")[0] for line in BASE.strip().split("\n")}
    votes = {}
    for text, weight in parts:
        for term in _matches(text, table):
            found = table[term] & subjects
            section = sections.get(names.get(term))
            if section:
                found = found | {section}
            for subject in found:
                votes[subject] = votes.get(subject, 0) + weight
    total = sum(votes.values())
    ranked = sorted(votes.items(), key=lambda x: (-x[1], x[0]))
    return {subject: 100 * score / total for subject, score in ranked}


def add(conn, actor, term, like):
    """term از این پس هم‌معنی like است."""
    name, other = key(term), key(like)
    if not name or not other:
        raise ValueError("واژه خالی است")
    custom = conn.execute("SELECT concept FROM synonyms WHERE term=?", (other,)).fetchone()
    concept = custom[0] if custom else _base()[0].get(other, " ".join(like.split()))
    with conn:
        conn.execute("INSERT OR REPLACE INTO synonyms VALUES(?,?)", (name, concept))
        conn.execute("INSERT OR IGNORE INTO synonyms VALUES(?,?)", (other, concept))
        catalog._audit(conn, actor, "lexicon.add", name, concept=concept, other=other)


def remove(conn, actor, term):
    with conn:
        if not conn.execute("DELETE FROM synonyms WHERE term=?", (key(term),)).rowcount:
            raise LookupError("این واژه را شما اضافه نکرده‌اید")
        catalog._audit(conn, actor, "lexicon.remove", key(term))


def listing(conn) -> str:
    rows = conn.execute("SELECT term,concept FROM synonyms ORDER BY concept LIMIT 80").fetchall()
    return "\n".join(f"{t} = {c}" for t, c in rows) or "واژه‌ای اضافه نکرده‌اید (واژه‌نامهٔ پایه فعال است)."
