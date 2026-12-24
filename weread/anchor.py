"""Sentence-level anchoring for weread notes.

WeRead's note/highlight `range` is NOT an index into our cached plain text:
it's the reader's own char offset, carried on every rendered char as
`<span data-wr-co=N>` in the preRender XHTML. Rules (verified 2026-12-23
against 20 real popular highlights, 20/20):
  - a span's chars occupy co, co+1, ... (zero-width space \u200b not counted)
  - offsets jump across tags/paragraphs, so they can't be derived from text
  - range = "start-end", end exclusive (e - s == len(markText) in-paragraph)

So we keep the offsets at fetch time (`build_anchors`) and later find a quoted
sentence in them (`locate`) to compute the range server-side.

Stored shape (inside the chapter cache JSON, key "anchors"):
  {"plain": <span chars concatenated>, "runs": [[plain_idx, co, length], ...]}
A run is a stretch of consecutive offsets; a chapter is a few hundred runs.
"""
from __future__ import annotations

import bisect
import difflib
import re

from bs4 import BeautifulSoup

ZWSP = "\u200b"
_SPAN_CO = re.compile(r'data-wr-co="(\d+)"')

# Length-preserving fold so typed text matches the book's punctuation.
_FOLD = str.maketrans({
    "“": '"', "”": '"', "„": '"', "‟": '"', "＂": '"', "「": '"', "」": '"',
    "‘": "'", "’": "'", "＇": "'", "『": "'", "』": "'",
    "，": ",", "。": ".", "：": ":", "；": ";", "！": "!", "？": "?",
    "（": "(", "）": ")", "—": "-", "－": "-", "～": "~",
})
_DROP = re.compile(r"[\s\u200b\u3000]")


def _spans(html: str):
    soup = BeautifulSoup(html, "lxml")
    for s in soup.find_all("span", attrs={"data-wr-co": True}):
        try:
            co = int(s["data-wr-co"])
        except (TypeError, ValueError):
            continue
        yield co, s.get_text().replace(ZWSP, "")


def _page_co_bounds(html: str):
    cos = [int(m) for m in _SPAN_CO.findall(html)]
    return (min(cos), max(cos)) if cos else None


def split_chapter_files(pages: list[str]) -> tuple[list[str], bool]:
    """Keep captured pages up to the first one whose offsets restart.

    Each weread chapter file has its own co space; when the reader rolls into
    the next chapter its offsets start over (observed: two sibling level-2
    chapters both starting at 339 got glued into one cache). A page whose min
    co is not past what we've already seen = a new file (or a re-capture) →
    cut there. Returns (kept_pages, was_cut).
    """
    kept: list[str] = []
    seen_max = None
    for html in pages:
        b = _page_co_bounds(html)
        if b and seen_max is not None and b[0] <= seen_max:
            return kept, True
        kept.append(html)
        if b:
            seen_max = b[1] if seen_max is None else max(seen_max, b[1])
    return kept, False


def build_anchors(pages: list[str]) -> dict:
    plain: list[str] = []
    runs: list[list[int]] = []
    for html in pages:
        for co, chars in _spans(html):
            for j, ch in enumerate(chars):
                c = co + j
                if runs and runs[-1][1] + runs[-1][2] == c and runs[-1][0] + runs[-1][2] == len(plain):
                    runs[-1][2] += 1
                else:
                    runs.append([len(plain), c, 1])
                plain.append(ch)
    return {"plain": "".join(plain), "runs": runs}


def co_at(anchors: dict, idx: int) -> int:
    runs = anchors["runs"]
    k = bisect.bisect_right([r[0] for r in runs], idx) - 1
    start, co, _ = runs[k]
    return co + (idx - start)


def _fold(text: str) -> tuple[str, list[int]]:
    """Return (folded text with whitespace dropped, map folded idx → original idx)."""
    out, idx = [], []
    for i, ch in enumerate(text):
        if _DROP.match(ch):
            continue
        out.append(ch.translate(_FOLD))
        idx.append(i)
    return "".join(out), idx


def _sentences(plain: str) -> list[str]:
    parts = re.split(r"(?<=[。！？…!?])", plain)
    return [p for p in (s.strip() for s in parts) if len(p) >= 2]


def locate(anchors: dict, quote: str, max_contexts: int = 5) -> dict:
    """Find `quote` in the chapter. Success → {"range", "abstract"}.
    Failure → {"error", ...} with hints (closest sentences / hit contexts)."""
    q, _ = _fold(quote or "")
    if not q:
        return {"error": "empty mark_text"}
    plain = anchors.get("plain", "")
    hay, imap = _fold(plain)
    hits, i = [], hay.find(q)
    while i != -1:  # overlapping hits count too
        hits.append(i)
        i = hay.find(q, i + 1)
    if not hits:
        sents = _sentences(plain)
        scored = sorted(sents, key=lambda s: difflib.SequenceMatcher(None, _fold(s)[0], q).ratio(),
                        reverse=True)
        return {"error": "mark_text not found in cached chapter（对照下面最接近的句子改一下引文）",
                "closest": scored[:3]}
    if len(hits) > 1:
        ctx = []
        for h in hits[:max_contexts]:
            s, e = imap[h], imap[h + len(q) - 1] + 1
            ctx.append(plain[max(0, s - 12):s] + "【" + plain[s:e] + "】" + plain[e:e + 12])
        return {"error": f"mark_text matches {len(hits)} places — quote a few more chars to make it unique",
                "hits": len(hits), "contexts": ctx}
    h = hits[0]
    s, e = imap[h], imap[h + len(q) - 1]
    return {"range": f"{co_at(anchors, s)}-{co_at(anchors, e) + 1}",
            "abstract": plain[s:e + 1]}
