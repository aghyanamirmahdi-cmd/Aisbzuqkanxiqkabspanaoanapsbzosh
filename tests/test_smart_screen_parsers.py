"""تست‌های parser/normalize/dedup؛ فریم‌ورک‌-آزاد (بدون FastAPI/DB)."""
import json

import pytest

from app.modules.impl.smart_screen import parsers as P
from app.modules.impl.smart_screen.dedup import DedupIndex, merge_missing
from app.modules.impl.smart_screen.normalize import (normalize_doi, normalize_pmid, normalize_title, parse_year,
                                                     clean_text, completeness)

NBIB = """PMID- 00123456
OWN - NLM
TI  - Effect of metformin on glycemic control in patients with type 2
      diabetes: a randomized controlled trial.
AB  - BACKGROUND: Diabetes is common. METHODS: We randomized 120 patients. RESULTS:
      HbA1c fell. CONCLUSIONS: Metformin works.
FAU - Smith, John A
AU  - Smith JA
FAU - Doe, Jane
JT  - Journal of Diabetes
DP  - 2020 Mar
LID - 10.1000/XYZ.123 [doi]
PT  - Randomized Controlled Trial
PT  - Journal Article
LA  - eng
OT  - metformin
MH  - Diabetes Mellitus, Type 2
VI  - 12
IP  - 3
PG  - 100-110

PMID- 999
TI  - Case report of a rare thing
JT  - Rare Journal
DP  - 2019
PT  - Case Reports
"""

RIS = """TY  - JOUR
TI  - A cohort study of statins
AB  - We followed 500 adults.
AU  - Lee, Kim
AU  - Park, Min
JO  - Cardio J
PY  - 2018///
DO  - https://doi.org/10.5555/ABC.1
KW  - statin
KW  - cohort
SP  - 1
EP  - 9
ER  -

TY  - JOUR
T1  - Second article without abstract
PY  - 2021
ER  -
"""

XML = """<?xml version="1.0"?>
<!DOCTYPE PubmedArticleSet PUBLIC "-//NLM//DTD PubMedArticle, 1st January 2019//EN" "https://dtd.nlm.nih.gov/ncbi/pubmed/out/pubmed_190101.dtd">
<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID Version="1">0042</PMID>
<Article><Journal><JournalIssue><Volume>5</Volume><PubDate><Year>2022</Year></PubDate></JournalIssue><Title>Test Journal</Title></Journal>
<ArticleTitle>Exercise and <i>depression</i> in adults</ArticleTitle>
<Abstract><AbstractText Label="OBJECTIVE">To test exercise.</AbstractText><AbstractText Label="METHODS">A cohort of 300 adults.</AbstractText></Abstract>
<AuthorList><Author><LastName>Roe</LastName><ForeName>Rick</ForeName></Author></AuthorList>
<Language>eng</Language><PublicationTypeList><PublicationType>Journal Article</PublicationType></PublicationTypeList>
</Article><MeshHeadingList><MeshHeading><DescriptorName>Depression</DescriptorName></MeshHeading></MeshHeadingList></MedlineCitation>
<PubmedData><ArticleIdList><ArticleId IdType="pubmed">0042</ArticleId><ArticleId IdType="doi">10.1234/ABC</ArticleId></ArticleIdList></PubmedData>
</PubmedArticle></PubmedArticleSet>"""

CSV = ("Title,Abstract,Authors,Journal,Year,DOI,PMID\n"
       '"Vitamin D and bone density","Randomized trial of 200 women.","Ali, A; Bob, B",Bone J,2017,10.1002/V.D,777\n'
       ',,,,,,\n'
       '"No abstract here",,"Cy, C",Other J,abcd,,\n')

BIB = """@article{smith2020,
  title = {Sleep and {BMI} in children},
  author = {Smith, John and Doe, Jane},
  journal = {Sleep Med},
  year = {2020},
  doi = {10.1109/sleep.1},
  abstract = {A cross-sectional study of 400 children.}
}
@comment{ignored}
"""


def test_nbib():
    r = P.parse_bytes("x.nbib", NBIB.encode())
    assert len(r.records) == 2 and not r.errors
    a = r.records[0]
    assert a["pmid"] == "00123456"            # صفر ابتدایی حفظ می‌شود
    assert a["doi"] == "10.1000/xyz.123"
    assert a["title"].startswith("Effect of metformin") and "diabetes: a randomized" in a["title"]
    assert a["publication_year"] == 2020 and a["authors"][0] == "Smith, John A"
    assert "Randomized Controlled Trial" in a["publication_type"] and a["raw_record"]
    assert "missing_abstract" in r.records[1]["warnings"]


def test_ris():
    r = P.parse_bytes("x.ris", RIS.encode())
    assert len(r.records) == 2
    assert r.records[0]["doi"] == "10.5555/abc.1" and r.records[0]["pages"] == "1-9"
    assert r.records[0]["publication_year"] == 2018 and r.records[0]["keywords"] == ["statin", "cohort"]
    assert r.records[1]["title"].startswith("Second") and "missing_abstract" in r.records[1]["warnings"]


def test_pubmed_xml():
    r = P.parse_bytes("x.xml", XML.encode())
    a = r.records[0]
    assert a["title"] == "Exercise and depression in adults"
    assert a["abstract"].startswith("OBJECTIVE: To test exercise.") and "METHODS:" in a["abstract"]
    assert a["pmid"] == "0042" and a["doi"] == "10.1234/abc" and a["publication_year"] == 2022
    assert "Depression" in a["keywords"]


def test_xml_entity_rejected():
    bad = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><PubmedArticleSet>&a;</PubmedArticleSet>'
    with pytest.raises(P.ParseError):
        P.parse_bytes("x.xml", bad)


def test_csv_missing_title_invalid_year_and_empty_row():
    r = P.parse_bytes("x.csv", CSV.encode())
    assert len(r.records) == 2          # ردیف کاملاً خالی نادیده گرفته شد
    assert r.records[0]["authors"] == ["Ali, A", "Bob, B"] and r.records[0]["pmid"] == "777"
    assert r.records[1]["publication_year"] is None and any(w.startswith("invalid_year") for w in r.records[1]["warnings"])


def test_csv_record_without_title():
    r = P.parse_bytes("x.csv", b"Title,Abstract,DOI\n,Some abstract text,10.1003/x\n")
    assert r.records[0]["title"] == "" and "missing_title" in r.records[0]["warnings"]


def test_bibtex():
    r = P.parse_bytes("x.bib", BIB.encode())
    assert len(r.records) == 1
    a = r.records[0]
    assert a["title"] == "Sleep and BMI in children" and a["doi"] == "10.1109/sleep.1" and a["authors"][1] == "Doe, Jane"


def test_json_variants():
    r = P.parse_bytes("x.json", json.dumps({"records": [{"title": "T1 long enough title", "year": 2020, "doi": "10.1111/a"}]}).encode())
    assert r.records[0]["publication_year"] == 2020
    csl = [{"title": "CSL title here", "author": [{"family": "Doe", "given": "J"}], "issued": {"date-parts": [[2015, 3]]},
            "DOI": "10.1007/csl", "container-title": "Journal X"}]
    r = P.parse_bytes("x.json", json.dumps(csl).encode())
    assert r.records[0]["authors"] == ["Doe, J"] and r.records[0]["publication_year"] == 2015 and r.records[0]["doi"] == "10.1007/csl"


def test_txt_variants():
    r = P.parse_bytes("x.txt", b"First paper title\nSecond paper title\n")
    assert len(r.records) == 2 and "txt_titles_only" in r.warnings
    r = P.parse_bytes("x.txt", NBIB.encode())
    assert len(r.records) == 2


def test_corrupt_and_encoding():
    with pytest.raises(P.ParseError):
        P.parse_bytes("x.nbib", b"")
    with pytest.raises(P.ParseError):
        P.parse_bytes("x.json", b"{not json")
    with pytest.raises(P.ParseError):
        P.parse_bytes("x.csv", b"\x00\x01\x02" * 100)
    with pytest.raises(P.ParseError):
        P.parse_bytes("x.exe", b"abc")
    with pytest.raises(P.ParseError):
        P.parse_bytes("x.xml", b"<PubmedArticleSet><a>")
    # UTF-8 BOM و cp1256 (قدیمی)
    r = P.parse_bytes("x.txt", "﻿عنوان فارسی مقاله".encode("utf-8"))
    assert r.records[0]["title"] == "عنوان فارسی مقاله"
    r = P.parse_bytes("x.txt", "عنوان".encode("cp1256"))
    assert r.encoding == "cp1256" and any(w.startswith("encoding_fallback") for w in r.warnings)


def test_max_records():
    data = "\n".join(f"Title number {i} of the set" for i in range(50)).encode()
    with pytest.raises(P.ParseError):
        P.parse_bytes("x.txt", data, max_records=10)


def test_record_error_does_not_stop_batch():
    r = P.parse_bytes("x.nbib", (NBIB + "\n\nGARBAGE LINE\nNOTHING\n").encode())
    assert len(r.records) == 2 and len(r.errors) == 1


def test_normalizers():
    assert normalize_doi("https://doi.org/10.1000/ABC.1.") == "10.1000/abc.1"
    assert normalize_doi("doi: 10.1000/x(y)") == "10.1000/x(y)"
    assert normalize_doi("nonsense") is None
    assert normalize_pmid("PMID: 00045") == "00045"
    assert parse_year("1066") is None and parse_year("2020 Mar") == 2020 and parse_year("2999") is None
    assert clean_text("<b>Hi</b>  there &amp; you\x00") == "Hi there & you"
    assert normalize_title("The  Effect, of X!") == "the effect of x"
    assert 0 < completeness({"title": "x"}) < 1


# ───────── dedup ─────────
def rec(**kw):
    base = {"title": "", "doi": None, "pmid": None, "pmcid": None, "authors": [], "publication_year": None}
    base.update(kw)
    return base


def test_dedup_doi_pmid():
    ix = DedupIndex()
    ix.add(1, rec(title="Alpha beta gamma delta epsilon", doi="10.1111/a", pmid="1"))
    assert ix.find(rec(doi="10.1111/a")).kind == "doi"
    assert ix.find(rec(pmid="1")).kind == "pmid" and ix.find(rec(pmid="1")).certain
    assert ix.find(rec(doi="10.1111/zzz", title="Completely different subject matter here")) is None


def test_dedup_title_year_author_and_no_wrong_merge():
    ix = DedupIndex()
    t = "Effect of exercise on depression in older adults"
    ix.add(1, rec(title=t, authors=["Roe, R"], publication_year=2020, doi="10.1111/a"))
    m = ix.find(rec(title=t.upper() + ".", authors=["Roe, R"], publication_year=2020))
    assert m.kind == "title_year_author" and m.certain
    # عنوان یکسان ولی DOI متفاوت → فقط احتمالی، نه قطعی
    m = ix.find(rec(title=t, authors=["Roe, R"], publication_year=2020, doi="10.1111/other"))
    assert m.kind == "possible_title" and not m.certain
    # سال متفاوت → ادغام قطعی نمی‌شود
    m = ix.find(rec(title=t, authors=["Roe, R"], publication_year=2015))
    assert m is None or not m.certain


def test_dedup_fuzzy_possible_and_different_papers_not_merged():
    ix = DedupIndex(0.92)
    ix.add(1, rec(title="Randomized trial of metformin versus placebo in gestational diabetes", publication_year=2019))
    m = ix.find(rec(title="Randomised trial of metformin versus placebo in gestational diabetes.", publication_year=2019))
    assert m and m.kind == "possible_title" and m.similarity >= 0.92 and not m.certain
    # دو مقالهٔ مرتبط اما متفاوت (Part I / Part II یا نتایج متفاوت) نباید duplicate احتمالی بالای آستانه شوند
    ix2 = DedupIndex(0.97)
    ix2.add(1, rec(title="Metformin in gestational diabetes: study protocol", publication_year=2019))
    assert ix2.find(rec(title="Metformin in gestational diabetes: results of a randomized trial", publication_year=2021)) is None
    assert DedupIndex().find(rec(title="Short")) is None


def test_merge_missing_never_overwrites():
    e = {"title": "T", "abstract": "", "doi": "10.1111/a", "authors": []}
    ch = merge_missing(e, {"title": "OTHER", "abstract": "ABS", "doi": "10.1111/b", "authors": ["A"]})
    assert e["title"] == "T" and e["doi"] == "10.1111/a" and e["abstract"] == "ABS" and e["authors"] == ["A"]
    assert set(ch) == {"abstract", "authors"}
