"""cite_verify_lib 单元测试：以 Mock 覆盖核验状态与降级路径。"""
import os
import tempfile
import unittest
from unittest import mock

from cite_verify_lib import verify_citations
from cite_verify_lib.core import _FetchTimeout


CROSSREF_DOI_PAYLOAD = {
    "message": {
        "title": ["Attention Is All You Need"],
        "author": [{"given": "Ashish", "family": "Vaswani"}],
        "issued": {"date-parts": [[2017]]},
        "container-title": ["Advances in Neural Information Processing Systems"],
        "DOI": "10.5555/3295222.3295349",
        "URL": "https://doi.org/10.5555/3295222.3295349",
    }
}

ARXIV_XML = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <id>http://arxiv.org/abs/1706.03762v7</id>
    <title>Attention Is All You Need</title>
    <summary>Abstract text.</summary>
    <published>2017-06-12T17:07:00Z</published>
    <author><name>Ashish Vaswani</name></author>
  </entry>
</feed>
"""


class CiteVerifyTest(unittest.TestCase):
    def test_verify_doi_verified(self):
        citation = {"cite_key": "vaswani2017", "doi": "10.5555/3295222.3295349", "year": 2017}
        with mock.patch("cite_verify_lib.core._fetch_json_or_none", return_value=CROSSREF_DOI_PAYLOAD) as m:
            result = verify_citations([citation])

        self.assertTrue(result["ok"])
        item = result["data"]["items"][0]
        self.assertEqual(item["status"], "VERIFIED")
        self.assertEqual(item["source"], "crossref")
        self.assertEqual(item["confidence"], 0.98)
        self.assertEqual(item["canonical"]["title"], "Attention Is All You Need")
        self.assertIn("vaswani2017", result["data"]["bibtex"])
        m.assert_called_once()

    def test_fake_doi_unverified(self):
        citation = {"cite_key": "fake2026", "doi": "10.9999/fake.2026.0001", "year": 2026}
        with mock.patch("cite_verify_lib.core._fetch_json_or_none", return_value=None) as m:
            result = verify_citations([citation])

        item = result["data"]["items"][0]
        self.assertEqual(item["status"], "UNVERIFIED")
        self.assertIsNone(item["canonical"])
        self.assertEqual(item["discrepancies"], ["doi_not_found"])
        self.assertEqual(result["data"]["bibtex"], "")
        self.assertEqual(result["data"]["summary"]["unverified_count"], 1)
        m.assert_called_once()

    def test_arxiv_verified(self):
        citation = {"cite_key": "vaswani2017", "arxiv_id": "1706.03762", "year": 2017}
        with mock.patch("cite_verify_lib.core._fetch_text_or_none", return_value=ARXIV_XML) as m:
            result = verify_citations([citation])

        item = result["data"]["items"][0]
        self.assertEqual(item["status"], "VERIFIED")
        self.assertEqual(item["source"], "arxiv")
        self.assertEqual(item["canonical"]["title"], "Attention Is All You Need")
        self.assertIn("vaswani2017", result["data"]["bibtex"])
        m.assert_called_once()

    def test_title_verified(self):
        citation = {
            "cite_key": "k2018",
            "title": "Deep Learning for Natural Language Processing",
            "year": 2018,
            "authors": ["K. Author"],
        }
        candidate = {
            "title": "Deep Learning for Natural Language Processing",
            "authors": ["K. Author"],
            "year": 2018,
            "venue": "NeurIPS",
            "doi": "10.1000/xyz",
            "url": "https://openalex.org/W123",
            "_source": "openalex",
        }
        with mock.patch("cite_verify_lib.core._fetch_title_candidates", return_value=lambda: (True, [candidate])):
            result = verify_citations([citation])

        item = result["data"]["items"][0]
        self.assertEqual(item["status"], "VERIFIED")
        self.assertEqual(item["source"], "openalex")
        self.assertEqual(item["canonical"]["year"], 2018)
        self.assertNotIn("_source", item["canonical"])
        self.assertEqual(item["discrepancies"], [])
        self.assertIn("k2018", result["data"]["bibtex"])

    def test_title_mismatch_on_author(self):
        citation = {
            "cite_key": "k2018",
            "title": "Deep Learning for Natural Language Processing",
            "year": 2018,
            "authors": ["Completely Different Author"],
        }
        candidate = {
            "title": "Deep Learning for Natural Language Processing",
            "authors": ["K. Author"],
            "year": 2018,
            "venue": "NeurIPS",
            "doi": "10.1000/xyz",
            "url": "https://openalex.org/W123",
            "_source": "openalex",
        }
        with mock.patch("cite_verify_lib.core._fetch_title_candidates", return_value=lambda: (True, [candidate])):
            result = verify_citations([citation])

        item = result["data"]["items"][0]
        self.assertEqual(item["status"], "MISMATCH")
        self.assertIn("author_mismatch", item["discrepancies"])
        self.assertEqual(result["data"]["summary"]["mismatch_count"], 1)

    def test_title_no_match_unverified(self):
        citation = {"cite_key": "nomatch2020", "title": "A Completely Different Paper Title", "year": 2020}
        candidate = {
            "title": "Something Totally Unrelated",
            "authors": ["Someone Else"],
            "year": 2019,
            "venue": "Unknown",
            "doi": "10.1000/other",
            "url": "https://openalex.org/W999",
            "_source": "openalex",
        }
        with mock.patch("cite_verify_lib.core._fetch_title_candidates", return_value=lambda: (True, [candidate])):
            result = verify_citations([citation])

        item = result["data"]["items"][0]
        self.assertEqual(item["status"], "UNVERIFIED")
        self.assertEqual(item["discrepancies"], ["no_title_match"])
        self.assertEqual(result["data"]["bibtex"], "")

    def test_timeout_degrades_to_unverified(self):
        citation = {"cite_key": "slow2021", "doi": "10.1000/slow", "year": 2021}
        with mock.patch("cite_verify_lib.core._fetch_json_or_none", side_effect=_FetchTimeout("boom")):
            result = verify_citations([citation])

        item = result["data"]["items"][0]
        self.assertEqual(item["status"], "UNVERIFIED")
        self.assertEqual(item["discrepancies"], ["timeout"])

    def test_offline_cache_hit(self):
        citation = {"cite_key": "cached2017", "doi": "10.5555/3295222.3295349", "year": 2017}
        with tempfile.TemporaryDirectory() as tmp:
            cache_path = os.path.join(tmp, "cache.json")
            with mock.patch("cite_verify_lib.core._fetch_json_or_none", return_value=CROSSREF_DOI_PAYLOAD):
                online = verify_citations([citation], cache_path=cache_path)
            self.assertEqual(online["data"]["items"][0]["status"], "VERIFIED")

            with mock.patch("cite_verify_lib.core._fetch_json_or_none", side_effect=_FetchTimeout("network must not be used")):
                offline = verify_citations([citation], offline_mode=True, cache_path=cache_path)

            item = offline["data"]["items"][0]
            self.assertEqual(item["status"], "VERIFIED")
            self.assertEqual(item["source"], "crossref")

    def test_anchor_validity(self):
        local_anchors = [{"cite_key": "good2017", "anchor": "anchor-ok"}]
        citations = [
            {"cite_key": "good2017", "doi": "10.1000/x", "local_anchor": "anchor-ok"},
            {"cite_key": "bad2017", "doi": "10.1000/y", "local_anchor": "anchor-bad"},
        ]
        with mock.patch("cite_verify_lib.core._fetch_json_or_none", return_value=CROSSREF_DOI_PAYLOAD):
            result = verify_citations(citations, local_anchors=local_anchors)

        valid = {item["cite_key"]: item["anchor_valid"] for item in result["data"]["items"]}
        self.assertTrue(valid["good2017"])
        self.assertFalse(valid["bad2017"])


if __name__ == "__main__":
    unittest.main()

