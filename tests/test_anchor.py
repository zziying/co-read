"""Tests for weread/anchor.py — sentence-level note anchoring.

Fixtures are synthetic (made-up text), mimicking weread's preRender XHTML:
every char sits in a <span data-wr-co=N>, punctuation may share a span with a
zero-width space, and paragraph/tag boundaries leave gaps in the co sequence.
Ground truth for the offset rules was checked against 20 real popular
highlights (bestbookmarks) on 2026-12-23: char co = span co + index within
span (\u200b not counted), range end exclusive.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "weread"))

import anchor  # noqa: E402


def _span(co, s):
    return f'<span data-wr-id="layout" data-wr-role="text" data-wr-co="{co}">{s}</span>'


def _para(start_co, chars):
    """chars: list of span strings; consecutive co except multi-char spans
    (which advance by their visible length)."""
    out, co = [], start_co
    for s in chars:
        out.append(_span(co, s))
        co += len(s.replace("\u200b", ""))
    return "".join(out), co


def make_page(start=339, title="小猫的故事", paras=None):
    paras = paras or [
        list("从前有只小猫") + ["。\u200b“"] + list("你好") + ["。\u200b”"],
        list("它说今天天气真好") + ["。"] + list("它又说今天天气真好") + ["。"],
    ]
    t, co = _para(start, list(title))
    html = [f'<div data-wr-bd="1" data-wr-co="{start - 34}"><h2 data-wr-co="{start - 24}">{t}</h2>']
    co += 12  # gap: </h2><p ...>
    for p in paras:
        body, co = _para(co, p)
        html.append(f'<p data-wr-co="{co}" class="content">{body}</p>')
        co += 30  # gap between paragraphs
    html.append("</div>")
    return "\n".join(html)


class TestStream(unittest.TestCase):
    def test_char_offsets(self):
        a = anchor.build_anchors([make_page()])
        self.assertTrue(a["plain"].startswith("小猫的故事从前有只小猫。“你好。”"))
        self.assertNotIn("\u200b", a["plain"])
        # title starts at 339; '从' after title(5 chars)+12 gap
        self.assertEqual(anchor.co_at(a, 0), 339)
        i = a["plain"].index("从")
        self.assertEqual(anchor.co_at(a, i), 339 + 5 + 12)
        # multi-char span: '。' then '“' are consecutive offsets
        j = a["plain"].index("。“")
        self.assertEqual(anchor.co_at(a, j + 1), anchor.co_at(a, j) + 1)

    def test_runs_are_compact(self):
        a = anchor.build_anchors([make_page()])
        # title / para1 / para2 → 3 runs, not one entry per char
        self.assertEqual(len(a["runs"]), 3)


class TestSplitChapterFiles(unittest.TestCase):
    def test_cut_when_offsets_restart(self):
        p1 = make_page(339, "第一篇")
        p2 = make_page(339, "第二篇")  # next chapter file: co restarts
        kept, cut = anchor.split_chapter_files([p1, p2])
        self.assertEqual(kept, [p1])
        self.assertTrue(cut)

    def test_keep_continuing_sections(self):
        p1 = make_page(339, "上")
        p2 = make_page(5000, "下")  # same file, later section
        kept, cut = anchor.split_chapter_files([p1, p2])
        self.assertEqual(kept, [p1, p2])
        self.assertFalse(cut)

    def test_page_without_offsets_kept(self):
        kept, cut = anchor.split_chapter_files(["<div>no spans</div>"])
        self.assertEqual(len(kept), 1)
        self.assertFalse(cut)


class TestLocate(unittest.TestCase):
    def setUp(self):
        self.a = anchor.build_anchors([make_page()])

    def test_unique_hit_range_end_exclusive(self):
        r = anchor.locate(self.a, "从前有只小猫")
        s = anchor.co_at(self.a, self.a["plain"].index("从"))
        self.assertEqual(r["range"], f"{s}-{s + 6}")
        self.assertEqual(r["abstract"], "从前有只小猫")

    def test_quote_and_whitespace_normalized(self):
        # typed with straight quotes / half-width period / stray spaces
        r = anchor.locate(self.a, '小猫. "你 好')
        self.assertNotIn("error", r)
        # abstract is the book's own text, not what was typed
        self.assertEqual(r["abstract"], "小猫。“你好")

    def test_cross_paragraph_includes_gap(self):
        r = anchor.locate(self.a, "你好。”它说")
        s, e = map(int, r["range"].split("-"))
        self.assertGreater(e - s, len("你好。”它说"))  # paragraph gap counted

    def test_multiple_hits(self):
        r = anchor.locate(self.a, "今天天气真好")
        self.assertIn("error", r)
        self.assertEqual(r["hits"], 2)
        self.assertEqual(len(r["contexts"]), 2)

    def test_not_found_suggests(self):
        r = anchor.locate(self.a, "它说今天天气不错")
        self.assertIn("error", r)
        self.assertTrue(r["closest"])
        self.assertIn("它说今天天气真好", r["closest"][0])

    def test_empty_quote(self):
        self.assertIn("error", anchor.locate(self.a, "  "))


if __name__ == "__main__":
    unittest.main()
