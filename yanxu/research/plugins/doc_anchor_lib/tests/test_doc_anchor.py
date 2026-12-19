"""doc_anchor_lib 单元测试：解析、锚点、预算与 PDF 降级路径。"""
import os
import tempfile
import unittest
from unittest import mock

from doc_anchor_lib import parse_corpus


def _write(path: str, text: str) -> str:
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


class DocAnchorTest(unittest.TestCase):
    def test_parse_md_txt_ok(self):
        with tempfile.TemporaryDirectory() as tmp:
            _write(os.path.join(tmp, "a.md"), "# Title\n\nSome text with DOI: 10.1000/xyz.\n")
            _write(os.path.join(tmp, "b.txt"), "Another document. arXiv: 1706.03762\n")
            result = parse_corpus(tmp, max_tokens=800000)

            self.assertTrue(result["ok"])
            data = result["data"]
            self.assertEqual(data["doc_count"], 2)
            self.assertTrue(data["within_budget"])
            self.assertIsNone(data["budget_plan"])
            self.assertTrue(data["chunks"])
            for chunk in data["chunks"]:
                self.assertRegex(chunk["anchor"], r"_p\d+_c\d{2}$")
            self.assertTrue(data["extracted_refs"])

    def test_budget_priority(self):
        filler = "This is filler text. " * 400
        body = "\n\n".join([
            "# Abstract\n\nAbstract content here.",
            "# Method\n\nMethod content here.",
            "# Results\n\nResults content here.",
            "# Conclusion\n\nConclusion content here.",
        ])
        with tempfile.TemporaryDirectory() as tmp:
            _write(os.path.join(tmp, "paper.md"), filler + "\n\n" + body)
            result = parse_corpus(tmp, max_tokens=100)

            data = result["data"]
            self.assertFalse(data["within_budget"])
            plan = data["budget_plan"]
            self.assertIsNotNone(plan)
            kept_text = " ".join(c["text"] for c in data["chunks"])
            self.assertIn("Abstract", kept_text)
            self.assertIn("Method", kept_text)
            self.assertIn("Results", kept_text)
            self.assertIn("Conclusion", kept_text)
            self.assertTrue(set(plan["dropped"]))

    def test_scanned_pdf_partial(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf = _write(os.path.join(tmp, "scan.pdf"), "not a real pdf")
            with mock.patch("doc_anchor_lib.core._extract_pdf", return_value=([""], [], "partial_or_scanned", "scanned")):
                result = parse_corpus(tmp, max_tokens=800000)
            doc = result["data"]["docs"][0]
            self.assertEqual(doc["parse_status"], "partial_or_scanned")
            self.assertTrue(doc["warnings"])

    def test_damaged_pdf_partial(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf = _write(os.path.join(tmp, "bad.pdf"), "broken")
            with mock.patch("doc_anchor_lib.core._extract_pdf", return_value=([], [], "partial_or_scanned", "damaged PDF")):
                result = parse_corpus(tmp, max_tokens=800000)
            doc = result["data"]["docs"][0]
            self.assertEqual(doc["parse_status"], "partial_or_scanned")
            self.assertIn("damaged PDF", doc["warnings"][0])

    def test_pdf_without_backend(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf = _write(os.path.join(tmp, "nobackend.pdf"), "dummy")
            with mock.patch("doc_anchor_lib.core._import_fitz", return_value=None), \
                 mock.patch("doc_anchor_lib.core._import_pdfplumber", return_value=None):
                result = parse_corpus(tmp, max_tokens=800000)
            doc = result["data"]["docs"][0]
            self.assertEqual(doc["parse_status"], "partial_or_scanned")
            self.assertTrue(doc["warnings"])

    def test_real_pdf_ok(self):
        try:
            import fitz
        except ImportError:
            self.skipTest("fitz not installed")
        with tempfile.TemporaryDirectory() as tmp:
            pdf = os.path.join(tmp, "real.pdf")
            doc = fitz.open()
            page = doc.new_page()
            page.insert_text((72, 72), "Abstract\nThis is a real PDF text.")
            doc.save(pdf)
            doc.close()

            result = parse_corpus(tmp, max_tokens=800000)
            doc_out = result["data"]["docs"][0]
            self.assertEqual(doc_out["parse_status"], "ok")
            self.assertTrue(result["data"]["chunks"])


if __name__ == "__main__":
    unittest.main()

