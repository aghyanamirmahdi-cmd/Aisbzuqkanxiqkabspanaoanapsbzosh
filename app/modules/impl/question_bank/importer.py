"""نرمال‌سازی ردیف‌های ورود گروهی بانک سؤال.

ورودی می‌تواند «قالب ساده» (توصیه‌شده) یا «قالب قدیمی» (answer_key با اندیس صفرمبنا) باشد.
خروجی همیشه قالب استاندارد داخلی است که validate_question می‌پذیرد:

    {subject_id, category_id, difficulty_id, question_type, text,
     options: [{body}], answer_key, explanation, source}

این ماژول وابسته به FastAPI یا دیتابیس نیست؛ جست‌وجوی عنوان درس/مبحث/سطح از طریق
شیء Lookup تزریق می‌شود و همهٔ خطاها با ValueError و پیام فارسی گزارش می‌شوند.
"""
import json
import re

MAX_OPTIONS = 12

_FA_DIGITS = str.maketrans('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩', '01234567890123456789')

TYPE_ALIASES = {
    'single_choice': 'single_choice', 'single': 'single_choice', 'mcq': 'single_choice', 'choice': 'single_choice',
    'تک‌گزینه‌ای': 'single_choice', 'تکگزینه‌ای': 'single_choice', 'تک گزینه ای': 'single_choice',
    'تک‌گزینه‌ایی': 'single_choice', 'چهارگزینه‌ای': 'single_choice', 'چهارگزینه ای': 'single_choice',
    'multiple_choice': 'multiple_choice', 'multiple': 'multiple_choice', 'multi': 'multiple_choice', 'msq': 'multiple_choice',
    'چندگزینه‌ای': 'multiple_choice', 'چند گزینه ای': 'multiple_choice', 'چندپاسخی': 'multiple_choice',
    'true_false': 'true_false', 'truefalse': 'true_false', 'tf': 'true_false', 'boolean': 'true_false',
    'درست/نادرست': 'true_false', 'درست نادرست': 'true_false', 'صحیح/غلط': 'true_false', 'صحیح غلط': 'true_false',
    'essay': 'essay', 'descriptive': 'essay', 'open': 'essay', 'تشریحی': 'essay',
}

# نام‌های جایگزین ستون/کلید (پس از lower و حذف فاصله/خط‌تیره به «_»)
KEY_ALIASES = {
    'subject_id': {'subject_id', 'subjectid', 'شناسه_درس'},
    'subject': {'subject', 'subject_title', 'course', 'درس', 'عنوان_درس'},
    'category_id': {'category_id', 'categoryid', 'topic_id', 'شناسه_مبحث', 'شناسه_دسته'},
    'category': {'category', 'category_title', 'topic', 'chapter', 'مبحث', 'دسته', 'دسته‌بندی', 'فصل'},
    'difficulty_id': {'difficulty_id', 'difficultyid', 'شناسه_دشواری'},
    'difficulty': {'difficulty', 'level', 'دشواری', 'سطح', 'سطح_دشواری'},
    'question_type': {'question_type', 'type', 'qtype', 'نوع', 'نوع_سؤال', 'نوع_سوال'},
    'text': {'text', 'question', 'question_text', 'stem', 'q', 'متن', 'متن_سؤال', 'متن_سوال', 'سؤال', 'سوال'},
    'options': {'options', 'choices', 'answers', 'گزینه‌ها', 'گزینه_ها', 'گزینهها'},
    'answer_key': {'answer_key', 'answerkey'},
    'correct': {'correct', 'correct_answer', 'correct_answers', 'correct_option', 'correct_options', 'answer',
                'key', 'پاسخ', 'پاسخ_صحیح', 'گزینه_صحیح', 'کلید'},
    'explanation': {'explanation', 'rationale', 'توضیح', 'پاسخ_تشریحی', 'توضیح_پاسخ'},
    'source': {'source', 'reference', 'منبع'},
}
_ALIAS_LOOKUP = {alias: canon for canon, aliases in KEY_ALIASES.items() for alias in aliases}

_TRUE = {'true', 't', 'yes', 'y', '1', 'درست', 'صحیح', 'بله', 'صح'}
_FALSE = {'false', 'f', 'no', 'n', '0', 'نادرست', 'غلط', 'خیر', 'نه'}


def to_ascii_digits(value):
    return str(value).translate(_FA_DIGITS)


def _clean_key(key):
    return re.sub(r'[\s\-]+', '_', str(key).strip().lower())


def _blank(value):
    return value is None or (isinstance(value, str) and not value.strip())


def _int_like(value):
    """int واقعی یا رشتهٔ عددی را برمی‌گرداند؛ در غیر این‌صورت None. bool عدد حساب نمی‌شود."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str):
        s = to_ascii_digits(value).strip()
        if re.fullmatch(r'-?\d+', s):
            return int(s)
    return None


def _maybe_json(value):
    """رشتهٔ JSON داخل سلول CSV (مثلاً options یا answer_key) را باز می‌کند."""
    if isinstance(value, str):
        s = value.strip()
        if s[:1] in '[{' and s:
            try:
                return json.loads(s)
            except ValueError:
                raise ValueError('محتوای JSON داخل این ستون معتبر نیست؛ کوتیشن‌ها و ویرگول‌ها را بررسی کنید')
    return value


def canonical_row(raw):
    """کلیدهای هم‌معنی را یکدست می‌کند و مقادیر خالی را حذف می‌کند."""
    if not isinstance(raw, dict):
        raise ValueError('هر ردیف باید یک شیء (object) با کلیدهای سؤال باشد، نه آرایه یا متن ساده')
    out, option_cols = {}, {}
    for key, value in raw.items():
        if not isinstance(key, str):
            continue
        ck = _clean_key(key)
        m = re.fullmatch(r'(?:option|choice|گزینه)_?(\d{1,2})', to_ascii_digits(ck))
        if m:
            option_cols[int(m.group(1))] = value
            continue
        m = re.fullmatch(r'(?:option|choice|گزینه)_?([a-l])', ck)  # option_a ..
        if m:
            option_cols[ord(m.group(1)) - 96] = value
            continue
        if re.fullmatch(r'[a-l]', ck):  # ستون‌های تک‌حرفی a..l
            option_cols[ord(ck) - 96] = value
            continue
        canon = _ALIAS_LOOKUP.get(ck)
        if canon and not _blank(value) and canon not in out:
            out[canon] = value
    if option_cols and 'options' not in out:
        items = [option_cols[i] for i in sorted(option_cols) if not _blank(option_cols[i])]
        if items:
            out['options'] = items
    return out


def _parse_options(value):
    value = _maybe_json(value)
    labels = []
    if isinstance(value, str):
        parts = [p.strip() for p in re.split(r'\r?\n|\|', value) if p.strip()]
        value = parts
    if isinstance(value, dict):  # {"A": "...", "B": "..."}
        labels = [str(k).strip() for k in value.keys()]
        value = list(value.values())
    if not isinstance(value, list):
        raise ValueError('گزینه‌ها باید آرایه‌ای از متن‌ها یا از اشیای {"body": "..."} باشند')
    bodies = []
    for i, item in enumerate(value, 1):
        if isinstance(item, dict):
            body = next((item[k] for k in ('body', 'text', 'title', 'label', 'value') if not _blank(item.get(k))), None)
        elif isinstance(item, (str, int, float)) and not isinstance(item, bool):
            body = item
        else:
            body = None
        if _blank(body):
            raise ValueError(f'متن گزینهٔ {i} خالی یا نامعتبر است')
        bodies.append(str(body).strip())
    return bodies, labels


def _resolve_choice_token(token, bodies, labels):
    """یک مرجع گزینه را به اندیس صفرمبنا تبدیل می‌کند: شماره (۱-مبنا)، حرف A/B/… یا متن گزینه."""
    n = _int_like(token)
    if n is not None:
        if not 1 <= n <= len(bodies):
            raise ValueError(f'گزینهٔ صحیح «{n}» خارج از محدودهٔ ۱ تا {len(bodies)} است (شماره‌گذاری از ۱ شروع می‌شود)')
        return n - 1
    s = str(token).strip()
    low = s.lower()
    lowered_labels = [l.lower() for l in labels]
    if low in lowered_labels:
        return lowered_labels.index(low)
    if re.fullmatch(r'[a-l]', low):
        idx = ord(low) - 97
        if idx < len(bodies):
            return idx
        raise ValueError(f'گزینهٔ صحیح «{s}» وجود ندارد؛ فقط {len(bodies)} گزینه تعریف شده است')
    matches = [i for i, b in enumerate(bodies) if b.casefold() == s.casefold()]
    if len(matches) == 1:
        return matches[0]
    raise ValueError(f'گزینهٔ صحیح «{s}» پیدا نشد؛ شماره (از ۱)، حرف (A، B، …) یا متن دقیق یکی از گزینه‌ها را بنویسید')


def _split_tokens(value):
    value = _maybe_json(value)
    if isinstance(value, (list, tuple)):
        return list(value)
    if isinstance(value, str):
        return [p.strip() for p in re.split(r'[,،;|\n]+', value) if p.strip()]
    return [value]


def _parse_bool(value):
    if isinstance(value, bool):
        return value
    n = _int_like(value)
    if n in (0, 1) and not isinstance(value, str):
        return bool(n)
    s = to_ascii_digits(value).strip().lower() if value is not None else ''
    if s in _TRUE:
        return True
    if s in _FALSE:
        return False
    raise ValueError('پاسخ درست/نادرست را با true/false یا «درست»/«نادرست» مشخص کنید')


def normalize_row(raw, lookup):
    """یک ردیف خام را به قالب استاندارد تبدیل می‌کند. lookup باید سه متد داشته باشد:
    subject_id(title), category_id(subject_id, title_or_path), difficulty_id(title)
    که در صورت پیدا نشدن ValueError با پیام فارسی می‌دهند."""
    row = canonical_row(raw)

    # --- درس / مبحث / دشواری ---
    if 'subject_id' in row:
        sid = _int_like(row['subject_id'])
        if sid is None:
            raise ValueError('subject_id باید عدد باشد؛ برای نوشتن نام درس از کلید subject استفاده کنید')
    elif 'subject' in row:
        sid = _int_like(row['subject']) if _int_like(row['subject']) is not None else lookup.subject_id(str(row['subject']).strip())
    else:
        raise ValueError('درس مشخص نشده است (subject_id یا subject را بنویسید)')

    cid = None
    if 'category_id' in row:
        cid = _int_like(row['category_id'])
        if cid is None:
            raise ValueError('category_id باید عدد باشد؛ برای نوشتن نام مبحث از کلید category استفاده کنید')
    elif 'category' in row:
        cid = _int_like(row['category']) if _int_like(row['category']) is not None else lookup.category_id(sid, str(row['category']).strip())

    did = None
    if 'difficulty_id' in row:
        did = _int_like(row['difficulty_id'])
        if did is None:
            raise ValueError('difficulty_id باید عدد باشد؛ برای نوشتن عنوان سطح از کلید difficulty استفاده کنید')
    elif 'difficulty' in row:
        did = _int_like(row['difficulty']) if _int_like(row['difficulty']) is not None else lookup.difficulty_id(str(row['difficulty']).strip())

    # --- متن ---
    if 'text' not in row:
        raise ValueError('متن سؤال خالی است (کلید text یا question)')
    text = str(row['text']).strip()

    # --- نوع ---
    legacy_key = _maybe_json(row.get('answer_key')) if 'answer_key' in row else None
    if legacy_key is not None and not isinstance(legacy_key, dict):
        raise ValueError('answer_key باید یک شیء باشد؛ مثلاً {"correct": [0]} یا {"value": true}. برای قالب ساده از correct استفاده کنید')

    qtype = None
    if 'question_type' in row:
        qtype = TYPE_ALIASES.get(_clean_key(row['question_type']).replace('_', ' ')) or TYPE_ALIASES.get(_clean_key(row['question_type']))
        if not qtype:
            raise ValueError('نوع سؤال «%s» شناخته‌شده نیست؛ مقدارهای مجاز: single_choice، multiple_choice، true_false، essay' % str(row['question_type'])[:40])

    bodies, labels = ([], [])
    if 'options' in row:
        bodies, labels = _parse_options(row['options'])
        if len(bodies) > MAX_OPTIONS:
            raise ValueError(f'تعداد گزینه‌ها بیش از {MAX_OPTIONS} است')

    # --- تشخیص خودکار نوع در صورت نبود ---
    if not qtype:
        if bodies:
            qtype = 'single_choice'
            if legacy_key is None and 'correct' in row and len(_split_tokens(row['correct'])) > 1:
                qtype = 'multiple_choice'
            elif legacy_key and len(legacy_key.get('correct', []) or []) > 1:
                qtype = 'multiple_choice'
        elif 'correct' in row or (legacy_key and 'value' in legacy_key):
            qtype = 'true_false'
        else:
            raise ValueError('نوع سؤال مشخص نیست (question_type را بنویسید)')

    # --- کلید پاسخ ---
    if qtype == 'essay':
        answer_key = {}
        bodies = []
    elif qtype == 'true_false':
        bodies = []
        if legacy_key and 'value' in legacy_key:
            if not isinstance(legacy_key['value'], bool):
                raise ValueError('در answer_key مقدار value باید true یا false باشد')
            answer_key = {'value': legacy_key['value']}
        elif 'correct' in row:
            answer_key = {'value': _parse_bool(row['correct'])}
        else:
            raise ValueError('پاسخ درست/نادرست مشخص نشده است (correct را true یا false بگذارید)')
    else:
        if not bodies:
            raise ValueError('این نوع سؤال گزینه می‌خواهد (options)؛ حداقل ۲ گزینه')
        if legacy_key and 'correct' in legacy_key:
            answer_key = {'correct': legacy_key['correct']}   # قالب قدیمی: اندیس صفرمبنا؛ اعتبارسنجی در validate_question
        elif 'correct' in row:
            tokens = _split_tokens(row['correct'])
            if not tokens:
                raise ValueError('گزینهٔ صحیح مشخص نشده است')
            idxs = []
            for t in tokens:
                i = _resolve_choice_token(t, bodies, labels)
                if i not in idxs:
                    idxs.append(i)
            answer_key = {'correct': sorted(idxs)}
        else:
            raise ValueError('گزینهٔ صحیح مشخص نشده است (correct را با شماره‌ی گزینه از ۱ بنویسید)')

    return {
        'subject_id': sid, 'category_id': cid, 'difficulty_id': did,
        'question_type': qtype, 'text': text,
        'options': [{'body': b} for b in bodies], 'answer_key': answer_key,
        'explanation': str(row.get('explanation', '') or ''), 'source': str(row.get('source', '') or ''),
    }


def extract_rows(parsed):
    """از ساختارهای رایج JSON آرایهٔ سؤال‌ها را بیرون می‌کشد."""
    if isinstance(parsed, list):
        return parsed
    if isinstance(parsed, dict):
        for key in ('rows', 'questions', 'items', 'data'):
            if isinstance(parsed.get(key), list):
                return parsed[key]
        if any(k in parsed for k in ('text', 'question')):
            return [parsed]      # یک سؤال تکی
    raise ValueError('فایل باید آرایه‌ای از سؤال‌ها باشد؛ یا شیئی با کلید questions (یا rows) که آرایه می‌گیرد')


EXAMPLE_ROWS = [
    {'subject': 'زیست‌شناسی', 'category': 'سلول', 'difficulty': 'آسان', 'question_type': 'single_choice',
     'text': 'واحد ساختاری و عملکردی موجودات زنده چیست؟', 'options': ['بافت', 'سلول', 'اندام', 'دستگاه'],
     'correct': 2, 'explanation': 'سلول کوچک‌ترین واحد حیات است.', 'source': 'کتاب درسی'},
    {'subject': 'زیست‌شناسی', 'category': 'سلول', 'question_type': 'multiple_choice',
     'text': 'کدام موارد اندامک‌اند؟', 'options': ['راکیزه', 'هسته', 'ریبوزوم', 'اتانول'], 'correct': [1, 2, 3]},
    {'subject': 'زیست‌شناسی', 'question_type': 'true_false', 'text': 'DNA فقط در هسته یافت می‌شود.', 'correct': False},
    {'subject': 'زیست‌شناسی', 'question_type': 'essay', 'text': 'تفاوت میتوز و میوز را توضیح دهید.'},
]

FIELD_GUIDE = [
    {'key': 'subject / subject_id', 'required': True, 'help': 'نام دقیق درس یا شناسهٔ عددی آن'},
    {'key': 'category / category_id', 'required': False, 'help': 'نام مبحث؛ برای مبحث تودرتو مسیر «والد > فرزند»'},
    {'key': 'difficulty / difficulty_id', 'required': False, 'help': 'عنوان یا شناسهٔ سطح دشواری تعریف‌شده'},
    {'key': 'question_type', 'required': False, 'help': 'single_choice، multiple_choice، true_false یا essay (در صورت نبود از روی داده حدس زده می‌شود)'},
    {'key': 'text', 'required': True, 'help': 'متن سؤال (کلید question هم پذیرفته می‌شود)'},
    {'key': 'options', 'required': False, 'help': 'برای تست‌ها: آرایه‌ای از متن گزینه‌ها (۲ تا ۱۲). در CSV می‌توانید ستون‌های option_1 تا option_N یا a تا l بگذارید'},
    {'key': 'correct', 'required': False, 'help': 'تستی: شمارهٔ گزینه از ۱ (یا حرف A/B یا متن گزینه)؛ چندگزینه‌ای: آرایه مثل [1,3]؛ درست/نادرست: true یا false'},
    {'key': 'explanation / source', 'required': False, 'help': 'توضیح پاسخ و منبع'},
]
