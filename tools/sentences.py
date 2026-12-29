"""Page texts split into sentences with stable ids, so that a curator cites a sentence instead of copying a quote.

A source's page texts (``work/texts/<slug>.txt``, each page headed ``[page 7]``, supplementary pages ``[page S12]``)
are split into sentences numbered from 1 on each page: ``7.3`` is the third sentence of page 7, ``S12.4`` the fourth
of supplementary page 12. The split is deterministic (the same text gives the same ids on every run) and each
sentence is the page text with only what the verbatim check ignores changed (``util.match_text``: whitespace,
hyphens, compatibility forms such as ligatures; HTML entities are unescaped as ``rights.read_texts`` does), so a
sentence, a run of consecutive sentences of one page, or a part of one, is always found by ``scale source check``.

``evidence_quote`` turns a cited sentence into an evidence item's quote and locator: trimmed to the source's
per-quote copyright cap (``rights.item_limit``) and, for a value, narrowed to the part of the cited sentence around
the printed number. The number is looked for only in the sentences cited; where it is not printed there, the whole
sentence is kept and the result says so.
"""

from __future__ import annotations

import html
import math
import re

PAGE = re.compile(r"^\[page (S?\d+)\][ \t]*\n?", re.M)
SID = re.compile(r"^(S?\d+)\.(\d+)$")
LIGATURES = str.maketrans({"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl", "ﬅ": "st", "ﬆ": "st",
                           "\u00ad": None})
# a full stop after one of these does not end a sentence ("Fig. 2", "et al. (2019)", "J. Catal.", "ca. 5 nm")
ABBREVIATIONS = {"fig", "figs", "ref", "refs", "eq", "eqs", "eqn", "eqns", "tab", "sect", "sec", "no", "nos", "vol",
                 "vs", "ca", "approx", "al", "cf", "resp", "wt", "suppl", "supp", "e.g", "i.e", "dr", "prof"}
END = re.compile(r"[.!?][\"'”’)\]]*(?=\s+[\"'“‘(\[]?[A-Z0-9α-ωΑ-Ω])")
MAX_CHARS = 250              # a longer run of text (a table, a caption without full stops) is cut into pieces
MIN_CHARS = 20               # a shorter piece ("2. Methods.") runs on into the next sentence


def clean(raw: str) -> str:
    """A sentence as quoted: whitespace runs as one space, a word broken at a line end joined (its hyphen dropped
    before a lower-case letter, kept otherwise: "Cu-\\nZn" stays "Cu-Zn"), ligatures spelled out."""
    t = html.unescape(raw).translate(LIGATURES)
    t = re.sub(r"(\w)-[ \t]*\n[ \t]*(?=[a-z])", r"\1", t)
    t = re.sub(r"(\w-)[ \t]*\n[ \t]*(?=\w)", r"\1", t)
    return re.sub(r"\s+", " ", t).strip()


def _abbreviation(text: str, dot: int) -> bool:
    """Whether the full stop at ``dot`` closes an abbreviation or an initial, not a sentence."""
    lo = max(0, dot - 30)                   # a window: a word longer than it is no abbreviation
    before = text[lo:dot]
    m = re.search(r"(?<![A-Za-z.])([A-Za-z][A-Za-z.]*)$", before)
    if not m or (m.start() == 0 and lo > 0):
        return False
    word = m.group(1)
    if word.lower() in ABBREVIATIONS:
        return True
    # an initial ("J. K. Nørskov"), not a unit after a number ("at 500 K. The", "250 °C. The")
    return len(word) == 1 and word.isupper() and not re.search(r"[\d°]\s*$", text[max(0, lo + m.start() - 5):lo + m.start()])


def _pieces(raw: str) -> list[str]:
    """The raw slices of a paragraph that are its sentences, long ones cut at a line end or a space."""
    out, start = [], 0
    for m in END.finditer(raw):
        if raw[m.start()] == "." and _abbreviation(raw, m.start()):
            continue
        if len(clean(raw[start:m.end()])) < MIN_CHARS:
            continue
        out.append(raw[start:m.end()])
        start = m.end()
    if raw[start:].strip():
        out.append(raw[start:])
    cut = []
    for s in out:
        while len(s) > MAX_CHARS and len(clean(s[:4 * MAX_CHARS])) > MAX_CHARS:
            k = _cut(s)
            cut.append(s[:k])
            s = s[k:]
        cut.append(s)
    return [s for s in cut if clean(s)]


def _cut(s: str) -> int:
    """Where a long raw piece is cut: the last line end that keeps the first part within MAX_CHARS, else the last
    space, else MAX_CHARS characters in."""
    for sep in ("\n", " "):
        at = [m.start() for m in re.finditer(re.escape(sep), s[:4 * MAX_CHARS])]
        lo, hi = 0, len(at)                  # the cleaned length grows with the prefix: the last fitting one
        while lo < hi:
            mid = (lo + hi) // 2
            if len(clean(s[:at[mid]])) > MAX_CHARS:
                hi = mid
            else:
                lo = mid + 1
        if lo and len(clean(s[:at[lo - 1]])) >= MAX_CHARS // 2:
            return at[lo - 1] + 1
    return MAX_CHARS


def split_page(text: str) -> list[str]:
    """A page's sentences, in order: paragraphs (parted by blank lines) split at sentence ends."""
    out = []
    for para in re.split(r"\n[ \t]*\n", text):
        out += [clean(p) for p in _pieces(para)]
    return out


def page_label(sid_page: str) -> str:
    return f"p. {sid_page}"


class SentenceIndex:
    """The sentences of a source's page texts by id."""

    def __init__(self, text: str):
        parts = PAGE.split(text)
        self.order: list[str] = []
        self.pages: dict[str, list[str]] = {}
        for i in range(1, len(parts) - 1, 2):
            p = parts[i]
            if p in self.pages:            # a repeated header: the page continues
                self.pages[p] += split_page(parts[i + 1])
            else:
                self.order.append(p)
                self.pages[p] = split_page(parts[i + 1])

    def ids(self, page: str) -> list[str]:
        return [f"{page}.{n}" for n in range(1, len(self.pages.get(page, [])) + 1)]

    def get(self, sid: str) -> str:
        m = SID.match(str(sid).strip())
        if not m or m.group(1) not in self.pages or not 1 <= int(m.group(2)) <= len(self.pages[m.group(1)]):
            raise ValueError(f"no sentence {sid!r} in the page texts: ids are <page>.<n> as read_pages with "
                             "sentences gives them (7.3; S12.4 on a supplementary page)")
        return self.pages[m.group(1)][int(m.group(2)) - 1]

    def span(self, ids) -> tuple[str, str]:
        """(page, text) of one sentence id or a list of consecutive ids of one page."""
        ids = [ids] if isinstance(ids, str) else list(ids or [])
        if not ids or not all(isinstance(i, str) for i in ids):
            raise ValueError("sentence is a sentence id (\"7.3\") or a list of consecutive ids of one page")
        texts = [self.get(i) for i in ids]
        keys = [SID.match(i.strip()).groups() for i in ids]
        page = keys[0][0]
        nums = [int(n) for _, n in keys]
        if any(p != page for p, _ in keys):
            raise ValueError(f"sentences {', '.join(ids)}: a quote spans sentences of one page; cite each page "
                             "in an evidence item of its own")
        if nums != list(range(nums[0], nums[0] + len(nums))):
            raise ValueError(f"sentences {', '.join(ids)}: give consecutive ids in order, or an evidence item for "
                             "each passage")
        return page, " ".join(texts)

    def render(self, pages: list[str]) -> str:
        lines = []
        for p in pages:
            lines.append(f"[page {p}]")
            lines += [f"{p}.{n} {s}" for n, s in enumerate(self.pages[p], start=1)]
            lines.append("")
        return "\n".join(lines)


# ------------------------------------------------------------------------------------------ numbers in a sentence
_MINUS = "-−–‐‑"
_SUPER = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺", "0123456789-+")
NUMBER = re.compile(
    r"(?<![\w.,])(\d+(?:[.,]\d+)*|\.\d+)"                                   # mantissa: 42, 0.5, 16,200, 2,5, .5
    r"(?:\s*(?:[×xX*·]\s*10\s*(?:\^\s*\(?\s*([-−–+]?)\s*(\d+)\)?|([⁻⁺]?)([⁰¹²³⁴⁵⁶⁷⁸⁹]+))"   # × 10^-3, × 10⁻³
    r"|[eE]([-−–+]?)(\d+)))?"                                               # 2.5e-3
    r"(?![\d])")


def _readings(mantissa: str) -> set[float]:
    """The values a printed mantissa can stand for: a comma as a decimal point or as a thousands separator."""
    if "," not in mantissa:
        try:
            return {float(mantissa)}
        except ValueError:
            return set()
    out = set()
    if re.fullmatch(r"\d{1,3}(,\d{3})+(\.\d+)?", mantissa):
        out.add(float(mantissa.replace(",", "")))
    if mantissa.count(",") == 1 and "." not in mantissa:
        out.add(float(mantissa.replace(",", ".")))
    return out


def numbers(sentence: str) -> list[tuple[int, int, set[float]]]:
    """Each number printed in a sentence: (start, end, the values it can stand for), the sign and the power of ten
    as printed. A minus sign counts only where it is a sign (not a range dash after a number: "0.3-0.5"), and an
    exponent's sign is never optional: 10⁻³ is not 10³."""
    out = []
    for m in NUMBER.finditer(sentence):
        a = m.start()
        sign = 1
        if a > 0 and sentence[a - 1] in _MINUS and (a == 1 or not re.match(r"[\w)\]%]", sentence[a - 2])):
            sign, a = -1, a - 1
        exp = 0
        if m.group(3) is not None:
            exp = int(m.group(3)) * (-1 if m.group(2) and m.group(2) in "-−–" else 1)
        elif m.group(5) is not None:
            exp = int(m.group(5).translate(_SUPER)) * (-1 if m.group(4) == "⁻" else 1)
        elif m.group(7) is not None:
            exp = int(m.group(7)) * (-1 if m.group(6) and m.group(6) in "-−–" else 1)
        if abs(exp) > 300:                               # digits run together, not a power of ten
            exp = 0
        vals = {sign * v * 10 ** exp for v in _readings(m.group(1))}
        if vals:
            out.append((a, m.end(), vals))
    return out


def _same(a: float, b: float) -> bool:
    return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-12)


def find_number(sentence: str, value) -> tuple[int, int] | None:
    """Where the number ``value`` is printed in a sentence (its first printing), or None."""
    if isinstance(value, bool):
        return None
    try:
        wanted = {float(value)}
    except (TypeError, ValueError):            # a number written as printed: "2.5 × 10⁻³", "−0.42"
        got = numbers(str(value))
        if not got:
            return None
        wanted = got[0][2]
    for a, b, vals in numbers(sentence):
        if any(_same(v, x) for v in wanted for x in vals):
            return a, b
    return None


# ------------------------------------------------------------------------------------------ the quote
def _window(text: str, a: int, b: int, size: int) -> str:
    """At most ``size`` characters of ``text`` around [a, b), cut at spaces, the span kept whole."""
    if len(text) <= size:
        return text
    room = max(size - (b - a), 0)
    lo = max(0, a - room * 3 // 5)
    hi = min(len(text), lo + size)
    lo = max(0, min(lo, hi - size))
    if lo > 0:
        sp = text.find(" ", lo, a)
        lo = sp + 1 if sp >= 0 else lo
    if hi < len(text):
        sp = text.rfind(" ", b, hi)
        hi = sp if sp >= 0 else hi
    return text[lo:hi].strip()


NARROW = 160                 # characters of a sentence kept around a value's printed number


def evidence_quote(index: SentenceIndex, ids, around=None, cap: int | None = None) -> dict:
    """The quote and page of cited sentences: {page, quote, notes}; quote is None where the cap keeps no text.

    ``around``, a value's number: the quote is narrowed to the part of the cited sentences around where it is
    printed, or kept whole (with a note) where it is not printed in them; no other sentence is searched.
    ``cap``: the source's per-quote cap (``rights.item_limit``), None for none."""
    page, whole = index.span(ids)
    text, notes, span = whole, [], (0, 0)
    if around is not None:
        hit = find_number(whole, around)
        if hit is None:
            notes.append(f"{around} is not printed in sentence {_ids(ids)}: the whole sentence is quoted; check that "
                         "it is the sentence that reports the value")
        else:
            span = hit
            if len(whole) > NARROW:
                text = _window(whole, *hit, NARROW)
                notes.append(f"narrowed to the part of sentence {_ids(ids)} around the printed {whole[hit[0]:hit[1]]}")
    if cap is not None and cap <= 0:
        return {"page": page, "quote": None,
                "notes": notes + ["the source's rights keep no quoted text: no quote; the locator names the page"]}
    if cap is not None and len(text) > cap:
        a = text.find(whole[span[0]:span[1]]) if span != (0, 0) else 0
        text = _window(text, a, a + span[1] - span[0], cap)
        notes.append(f"trimmed to {cap} characters, the source's quote cap")
    return {"page": page, "quote": text, "notes": notes}


def _ids(ids) -> str:
    ids = [ids] if isinstance(ids, str) else list(ids)
    return ids[0] if len(ids) == 1 else f"{ids[0]}-{ids[-1]}"
