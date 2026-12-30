import io
import unittest

from swmc import pdftext

try:
    import pdfplumber  # noqa: F401
    from reportlab.pdfgen import canvas
except ImportError:
    canvas = None


@unittest.skipIf(canvas is None, "pdfplumber/reportlab نصب نیست")
class PdfTests(unittest.TestCase):
    def test_bold_words_rank_first(self):
        out = io.BytesIO()
        page = canvas.Canvas(out)
        page.setFont("Helvetica-Bold", 12)
        page.drawString(50, 800, "Nephron")
        page.setFont("Helvetica", 12)
        for line in range(3):
            page.drawString(50, 780 - line * 20, "water water filtration")
        page.drawString(50, 700, "Nephron")
        page.save()
        words = pdftext.keywords(out.getvalue()).split()
        self.assertEqual(words[0], "nephron")
        self.assertIn("water", words)

    def test_blank_scan_like_pdf(self):
        out = io.BytesIO()
        page = canvas.Canvas(out)
        page.showPage()
        page.save()
        self.assertEqual(pdftext.keywords(out.getvalue()), "")
