import os
import tempfile
import unittest

from swmc import catalog, classify, db, lexicon, search


class LexiconTests(unittest.TestCase):
    def test_synonyms_compounds_and_custom_words(self):
        table = lexicon.index()
        self.assertEqual(lexicon.concepts("Cardiovascular physiology", table), {"قلب", "فیزیولوژی"})
        self.assertEqual(lexicon.concepts("بافت‌شناسیِ بیماری‌های قلبی و عروقی", table) & {"قلب"}, {"قلب"})
        self.assertEqual(lexicon.concepts("بافت شناسی", table), lexicon.concepts("بافت‌شناسی", table))
        with tempfile.TemporaryDirectory() as tmp:
            conn = db.connect(os.path.join(tmp, "l.db"))
            db.migrate(conn)
            physio = catalog.add_folder(conn, 1, "فیزیولوژی")
            kidney = catalog.add_folder(conn, 1, "کلیه", physio)
            catalog.add_folder(conn, 1, "قلب", physio)
            inbox = catalog.add_folder(conn, 1, "ورودی")
            rid = catalog.add_resource(conn, 1, inbox, "Renal physiology", "x.pdf")
            self.assertEqual(classify.local(conn, rid)[0], kidney)
            catalog.set_rights(conn, 1, rid, "open_license")
            catalog.set_publish(conn, 1, rid, "published")
            self.assertEqual(search.find(conn, "فیزیولوژی کلیه")[0][0], rid)
            lexicon.add(conn, 1, "نفرولوژی", "کلیه")
            self.assertEqual(search.find(conn, "نفرولوژی")[0][0], rid)
            conn.close()

    def test_glossary(self):
        table = lexicon.index()
        for one, other in (("کالبدشناسی", "آناتومی"), ("کارکرد نفرونی", "فیزیولوژی کلیه"),
                           ("اثنی‌عشر", "دوازدهه"), ("HbA1c", "هموگلوبین گلیکوزیله")):
            self.assertEqual(lexicon.concepts(one, table), lexicon.concepts(other, table), one)
        self.assertLessEqual({"آناتومی", "آناتومی سطحی"}, lexicon.concepts("کالبدشناسی سطحی", table))
        self.assertNotIn("داخلی", lexicon.concepts("سطح داخلی", table))
        self.assertEqual(lexicon.concepts("the last lecture", table), set())
        for line in lexicon.GLOSSARY.split("\n"):  # همهٔ مترادف‌های هر خط یک معنا دارند
            if line.startswith("@"):
                continue
            terms = [t for t in line.split("|") if t and t not in lexicon.SKIP]
            for term in terms[1:]:
                self.assertEqual(lexicon.concepts(term, table), lexicon.concepts(terms[0], table), term)

    def test_subject_with_highest_percentage_wins(self):
        with tempfile.TemporaryDirectory() as tmp:
            conn = db.connect(os.path.join(tmp, "c.db"))
            db.migrate(conn)
            heart = catalog.add_folder(conn, 1, "قلب")
            kidney = catalog.add_folder(conn, 1, "کلیه")
            inbox = catalog.add_folder(conn, 1, "ورودی")
            rid = catalog.add_resource(conn, 1, inbox, "نفرون و گلومرول و دریچه میترال", "x.pdf")
            percent = classify.chances(conn, rid)
            self.assertAlmostEqual(sum(percent.values()), 100)
            self.assertGreater(percent["کلیه"], percent["قلب"])
            self.assertEqual(classify.local(conn, rid)[:2], [kidney, heart])
            other = catalog.add_resource(conn, 1, inbox, "جزوه آزمون", "y.pdf")
            self.assertEqual(classify.chances(conn, other), {})
            conn.close()
