"""add_note quote-only path: server finds the range in the cached chapter."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
os.environ["MCP_MEMORY_DIR"] = tempfile.mkdtemp(prefix="coread-test-")
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "weread"))

import cognition_server as cog  # noqa: E402
import anchor  # noqa: E402
from test_anchor import make_page  # noqa: E402

KEY = "reading:book:weread:111:ch:35"


def _cache(with_anchors=True):
    page = make_page()
    obj = {"text": "小猫的故事\n\n从前有只小猫。", "title": "小猫的故事"}
    if with_anchors:
        obj["anchors"] = anchor.build_anchors([page])
    return {KEY: json.dumps(obj, ensure_ascii=False)}


class TestAddNoteAnchor(unittest.TestCase):
    def setUp(self):
        self.sent = []

        async def fake_add(state, bid, uid, content, rng, private, abstract):
            self.sent.append({"range": rng, "abstract": abstract, "content": content})
            return {"reviewId": "r1"}

        p = mock.patch.object(cog, "_wr_add_review", fake_add)
        p.start(); self.addCleanup(p.stop)
        p2 = mock.patch.object(cog, "_resolve_weread_book_id", lambda b: "111")
        p2.start(); self.addCleanup(p2.stop)

    def _call(self, **kw):
        return json.loads(cog.reading_weread_add_note("111", 35, "眉批", **kw))

    def test_quote_only_computes_range(self):
        with mock.patch.object(cog, "_load_all", lambda: _cache()):
            out = self._call(mark_text="从前有只小猫")
        self.assertEqual(out["reviewId"], "r1")
        self.assertEqual(self.sent[0]["abstract"], "从前有只小猫")
        a = anchor.build_anchors([make_page()])
        s = anchor.co_at(a, a["plain"].index("从"))
        self.assertEqual(self.sent[0]["range"], f"{s}-{s + 6}")
        self.assertEqual(out["anchored"]["range"], f"{s}-{s + 6}")

    def test_explicit_range_wins(self):
        with mock.patch.object(cog, "_load_all", lambda: _cache()):
            self._call(mark_text="从前有只小猫", range_str="1-7")
        self.assertEqual(self.sent[0]["range"], "1-7")

    def test_not_found_sends_nothing(self):
        with mock.patch.object(cog, "_load_all", lambda: _cache()):
            out = self._call(mark_text="完全不存在的句子啊")
        self.assertIn("error", out)
        self.assertEqual(self.sent, [])

    def test_ambiguous_sends_nothing(self):
        with mock.patch.object(cog, "_load_all", lambda: _cache()):
            out = self._call(mark_text="今天天气真好")
        self.assertEqual(out["hits"], 2)
        self.assertEqual(self.sent, [])

    def test_old_cache_triggers_refetch(self):
        state = {"data": _cache(with_anchors=False)}

        def fake_fetch(book_id, chapter_uid="", max_pages=200):
            state["data"] = _cache()
            return json.dumps({"saved_to": KEY})

        with mock.patch.object(cog, "_load_all", lambda: state["data"]), \
                mock.patch.object(cog, "reading_weread_fetch_chapter", fake_fetch):
            out = self._call(mark_text="从前有只小猫")
        self.assertEqual(out["reviewId"], "r1")
        self.assertTrue(out["anchored"]["refetched"])

    def test_refetch_error_surfaces(self):
        with mock.patch.object(cog, "_load_all", lambda: {}), \
                mock.patch.object(cog, "reading_weread_fetch_chapter",
                                  lambda *a, **k: json.dumps({"error": "paywalled"})):
            out = self._call(mark_text="从前有只小猫")
        self.assertIn("paywalled", out["error"])
        self.assertEqual(self.sent, [])

    def test_chapter_level_untouched(self):
        with mock.patch.object(cog, "_load_all", lambda: {}):
            self._call()
        self.assertEqual(self.sent[0]["range"], None)


if __name__ == "__main__":
    unittest.main()
