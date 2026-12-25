"""Run with python -m unittest discover -s tests. Requires Pillow, pypdf and pdfLaTeX."""
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from pypdf import PdfReader

import rnote_latex_backend as tex
import rnote_layout as layout
import rnote_review as review


@unittest.skipUnless(shutil.which("pdflatex"), "pdfLaTeX required")
class LayoutTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.folder = Path(scratch.name)

    def check_pdf(self, pdf, count, landscape=False):
        doc = PdfReader(pdf)
        self.assertEqual(len(doc.pages), count)
        labels = []

        def visit(text, cm, tm, font, size):
            for label in ("Exercise", "Solution"):
                if label in text:
                    labels.append(label)
                    # PDF uses 72 points per inch, TeX uses 72.27.
                    self.assertGreaterEqual(size * 72.27 / 72, 12.999)

        for page in doc.pages:
            self.assertEqual(page.mediabox.width > page.mediabox.height, landscape)
            page.extract_text(visitor_text=visit)
        self.assertEqual(labels, ["Exercise", "Solution"])

    def test_keep_or_split(self):
        for landscape, rows, expected in [(False, 2, 1), (False, 14, 2), (True, 2, 1)]:
            image = self.folder / "page.png"
            Image.new("RGB", (480, 320) if landscape else (320, 480), "white").save(image)
            equations = "\n".join([r"\[x=2\]"] * rows)
            blocks = ["Exercise 1\n" + equations, "Solution\n" + equations]
            for vector in (False, True):
                with self.subTest(landscape=landscape, rows=rows, vector=vector):
                    target = self.folder / f"case-{landscape}-{rows}-{vector}.tex"
                    if vector:
                        pages = [review.TikzPage(body, (), ()) for body in blocks]
                        writer = review.save_pdf
                    else:
                        pages = [tex.PageTranscription(body) for body in blocks]
                        writer = tex.save_transcription_pdf
                    self.check_pdf(writer(target, [image, image], pages), expected, landscape)

    def test_dense_tikz_pages_keep_the_body_size(self):
        image = self.folder / "wide.png"
        Image.new("RGB", (480, 320), "white").save(image)
        for density in (1, 2, 3):
            with self.subTest(density=density):
                pages = [review.TikzPage(label, (), (), density=density)
                         for label in ("Exercise 1", "Solution")]
                pdf = review.save_pdf(self.folder / f"dense-{density}.tex", [image, image], pages)
                self.check_pdf(pdf, 2, landscape=True)

    def test_failed_layout_probe_keeps_separate_pages(self):
        parts = [layout.Part(label, label, label) for label in ("Exercise 1", "Solution")]
        with patch.object(tex, "_compile_pdf", side_effect=tex.ConversionError("probe failed")):
            source = tex._editable_document(parts, False, None)
        (self.folder / "document.tex").write_text(source, encoding="utf-8")
        self.check_pdf(tex._compile_pdf(self.folder), 2)
