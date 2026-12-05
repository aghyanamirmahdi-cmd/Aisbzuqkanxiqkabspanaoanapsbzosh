import io, json, sqlite3, tempfile, zipfile
from datetime import datetime
import pytest
from app.modules.impl import anki_logic as L

NOW = datetime(2026, 12, 5, 12, 0)
new = lambda: dict(state=L.NEW, step=0, ivl=0, ease=2500, reps=0, lapses=0)


def test_new_card_good_goes_through_steps_then_graduates():
    c = L.schedule(new(), L.GOOD, NOW)
    assert c["state"] == L.LEARN and (c["due_at"] - NOW).seconds == 600
    c = L.schedule(c, L.GOOD, NOW)
    assert c["state"] == L.REVIEW and c["ivl"] == 1


def test_easy_graduates_with_4_days_and_again_resets():
    assert L.schedule(new(), L.EASY, NOW)["ivl"] == 4
    c = L.schedule(L.schedule(new(), L.GOOD, NOW), L.AGAIN, NOW)
    assert c["step"] == 0 and (c["due_at"] - NOW).seconds == 60


def test_review_growth_and_lapse():
    c = dict(state=L.REVIEW, step=0, ivl=10, ease=2500, reps=5, lapses=0)
    assert L.schedule(c, L.GOOD, NOW)["ivl"] == 25
    assert L.schedule(c, L.HARD, NOW)["ivl"] == 12 and L.schedule(c, L.HARD, NOW)["ease"] == 2350
    e = L.schedule(c, L.EASY, NOW); assert e["ivl"] == 32 and e["ease"] == 2650
    a = L.schedule(c, L.AGAIN, NOW)
    assert a["state"] == L.RELEARN and a["lapses"] == 1 and a["ease"] == 2300 and a["ivl"] == 2
    back = L.schedule(a, L.GOOD, NOW)
    assert back["state"] == L.REVIEW and back["ivl"] == 2
    assert c["ivl"] == 10  # ورودی تغییر نکرده


def test_ease_floor_and_ivl_cap():
    c = dict(state=L.REVIEW, step=0, ivl=10, ease=1300, reps=1, lapses=0)
    assert L.schedule(c, L.AGAIN, NOW)["ease"] == 1300
    c["ivl"] = 36000
    assert L.schedule(c, L.EASY, NOW)["ivl"] == L.MAX_IVL


def test_bad_rating():
    with pytest.raises(ValueError):
        L.schedule(new(), 9, NOW)


def test_day_start_tehran():
    # ۱۲:۰۰ UTC = ۱۵:۳۰ تهران → نیمه‌شب محلی = ۲۰:۳۰ UTC روز قبل
    assert L.day_start_utc(NOW, -210) == datetime(2026, 12, 4, 20, 30)
    assert L.day_start_utc(NOW, 0) == datetime(2026, 12, 5, 0, 0)


def test_parse_tsv_csv_and_anki_export_header():
    cards, _ = L.parse_text("سلام\tHello\ttag1\nکتاب\tBook\n".encode(), "D")
    assert [(c["front"], c["back"], c["tags"]) for c in cards] == [("سلام", "Hello", "tag1"), ("کتاب", "Book", "")]
    cards, _ = L.parse_text(b"front,back\n\"a, b\",c\n", "D")
    assert len(cards) == 1 and cards[0]["front"] == "a, b"
    cards, m = L.parse_text(b"#separator:tab\n#html:true\n<b>x</b><br>y\t<img src=a.png>z\n", "D")
    assert cards[0]["front"] == "x\ny" and cards[0]["back"] == "z" and m == 1


def test_parse_cloze_text_makes_card_per_number():
    cards, _ = L.parse_text(b"{{c1::Tehran}} is capital of {{c2::Iran}};extra\n", "D")
    assert [c["cloze_idx"] for c in cards] == [1, 2] and all(c["kind"] == "cloze" for c in cards)


def test_parse_errors():
    for bad in (b"", b"only one column\n"):
        with pytest.raises(L.ImportError_):
            L.parse_text(bad, "D")
    with pytest.raises(L.ImportError_):
        L.parse_json(b"{oops", "D")
    with pytest.raises(L.ImportError_):
        L.parse_upload("x.apkg", b"PKnotzip", "D")


def test_parse_json():
    raw = json.dumps({"cards": [{"front": "a", "back": "b", "tags": ["x", "y"], "deck": "Z"}, {"front": "", "back": "q"}]}).encode()
    cards, _ = L.parse_json(raw, "D")
    assert len(cards) == 1 and cards[0]["deck"] == "Z" and cards[0]["tags"] == "x y"


def make_apkg(name="collection.anki2"):
    with tempfile.NamedTemporaryFile(suffix=".db") as tf:
        con = sqlite3.connect(tf.name)
        con.execute("create table col(models text, decks text)")
        con.execute("create table notes(id integer, mid integer, flds text, tags text)")
        con.execute("create table cards(nid integer, did integer, ord integer)")
        models = {"1": {"type": 0, "tmpls": [{}]}, "2": {"type": 0, "tmpls": [{}, {}]}, "3": {"type": 1, "tmpls": [{}]}}
        decks = {"10": {"name": "Parent::Child"}, "1": {"name": "Default"}}
        con.execute("insert into col values(?,?)", (json.dumps(models), json.dumps(decks)))
        con.executemany("insert into notes values(?,?,?,?)", [
            (1, 1, "Q1<br>line\x1fA1 &amp; more", " t1 "), (2, 2, "front\x1fback", ""), (3, 3, "{{c1::A}} and {{c2::B}}\x1fnote", ""),
            (4, 1, "img<img src=x.jpg>\x1f[sound:a.mp3]", "")])
        con.executemany("insert into cards values(?,?,?)", [(1, 10, 0), (2, 10, 0), (2, 10, 1), (3, 10, 0), (3, 10, 1), (4, 10, 0)])
        con.commit(); con.close()
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.write(tf.name, name); z.writestr("media", "{}")
        return buf.getvalue()


def test_parse_apkg():
    cards, media = L.parse_upload("deck.apkg", make_apkg(), "D")
    assert len(cards) == 5  # basic، reversed×2، cloze×2؛ کارت بدون پشت حذف می‌شود
    assert cards[0]["front"] == "Q1\nline" and cards[0]["back"] == "A1 & more" and cards[0]["deck"] == "Parent / Child" and cards[0]["tags"] == "t1"
    assert (cards[1]["front"], cards[2]["front"]) == ("front", "back")
    assert [c["cloze_idx"] for c in cards if c["kind"] == "cloze"] == [1, 2]
    assert media == 2


def test_apkg_new_format_message():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("collection.anki21b", b"x")
    with pytest.raises(L.ImportError_, match="Support older"):
        L.parse_apkg(buf.getvalue(), "D")
