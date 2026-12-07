"""Sentence index of a source's page texts: every sentence gets an id "<page>.<n>" ("7.3", "S12.4").

The model cites sentence ids instead of writing quotes; code takes the verbatim quote from the sentence (the page
texts are whitespace-, hyphen- and ligature-insensitive under scale's match_text, so the display form below, with
line-break hyphens joined and ligatures expanded, still matches).
"""
import re
from pathlib import Path

LIG = {"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl"}
ABBR = re.compile(r"(?:\b(?:Fig|Figs|Ref|Refs|Eq|Eqs|ca|vs|al|e\.g|i\.e|approx|No|Supp|Suppl|Tab|resp|wt|at|ref|refs|eq)\.|\b[A-Z]\.)$")
MAXLEN = 260


def clean_page(raw: str) -> str:
    t = raw
    for k, v in LIG.items():
        t = t.replace(k, v)
    t = re.sub(r"(\w)-\n(\w)", r"\1\2", t)      # line-break hyphen (display only; match_text ignores hyphens)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def split_sentences(t: str) -> list[str]:
    out, start = [], 0
    for m in re.finditer(r"[.!?;:]\s+(?=[A-Z(\[−\-0-9*])", t):
        piece = t[start:m.end()].strip()
        if m.group(0)[0] == "." and ABBR.search(t[max(0, m.start() - 8):m.start() + 1]):
            continue
        if len(piece) < 25 and out is not None and m.group(0)[0] in ".;:":   # too short: keep going
            continue
        out.append(piece)
        start = m.end()
    if t[start:].strip():
        out.append(t[start:].strip())
    res = []
    for s in out:                                  # long blobs (tables, captions) in word-bounded chunks
        while len(s) > MAXLEN:
            cut = s.rfind(" ", 120, MAXLEN)
            cut = cut if cut > 0 else MAXLEN
            res.append(s[:cut].strip())
            s = s[cut:].strip()
        if s:
            res.append(s)
    return res


class Index:
    def __init__(self, text_file: Path):
        raw = Path(text_file).read_text()
        parts = re.split(r"^\[page ([^\]]+)\]\s*$", raw, flags=re.M)
        self.pages: dict[str, list[str]] = {}
        self.order: list[str] = []
        for i in range(1, len(parts) - 1, 2):
            p = parts[i].strip()
            self.pages[p] = split_sentences(clean_page(parts[i + 1]))
            self.order.append(p)
        self.sent = {f"{p}.{j + 1}": s for p in self.order for j, s in enumerate(self.pages[p])}
        self.raw_lines = raw.splitlines()

    def col_multiplier(self, sentence: str, pos: int) -> tuple:
        """A number in a flattened table row whose column header carries a power of ten ("σ2×103 (Å2)": the printed
        cell is σ2 × 10^3; "j (10−3 A cm−2)": the cell is in units of 10^-3): (factor to apply, header text), else
        (1, ""). The column is found in the raw text, where each table row is still one line under its header."""
        if "|" not in sentence:
            return 1, ""
        a = sentence.rfind("|", 0, pos)
        a = sentence.rfind("|", 0, a) if a > 0 else a        # the cell before too, so the needle is distinctive
        b = sentence.find("|", pos)
        needle = re.sub(r"\s+", " ", sentence[max(a, 0):b if b > 0 else len(sentence)]).strip(" |")
        if len(needle) < 6:
            return 1, ""
        for i, ln in enumerate(self.raw_lines):
            flat = re.sub(r"\s+", " ", ln)
            k = flat.find(needle)
            if k < 0 or "|" not in flat:
                continue
            cell = sentence[sentence.rfind("|", 0, pos) + 1:pos]   # text of this cell before the number
            off = k + needle.rfind(re.sub(r"\s+", " ", cell).strip() + sentence[pos:pos + 1]) if cell.strip() else \
                flat.find(sentence[pos:pos + 6], k)
            col = flat[:max(off, k)].count("|")
            ncol = flat.count("|")
            for up in range(i - 1, max(i - 40, -1), -1):
                h = re.sub(r"\s+", " ", self.raw_lines[up])
                if h.count("|") != ncol:
                    continue
                cells = h.split("|")
                if col >= len(cells):
                    break
                letters = sum(bool(re.search(r"[A-Za-zα-ωΑ-Ω]", c)) for c in cells)
                if letters < max(2, len(cells) - 1):
                    continue                                  # a data row above: keep going up to the header
                return _power(cells[col]), cells[col].strip()
            return 1, ""
        return 1, ""


    def page_of(self, sid: str) -> str:
        return sid.rsplit(".", 1)[0]

    def render(self, skip_pages=()) -> str:
        lines = []
        for p in self.order:
            if p in skip_pages:
                continue
            lines.append(f"[p {p}]")
            lines += [f"{p}.{j + 1} {s}" for j, s in enumerate(self.pages[p])]
        return "\n".join(lines)

    def neighbours(self, sid: str, k: int = 2) -> list[str]:
        p = self.page_of(sid)
        n = int(sid.rsplit(".", 1)[1])
        ids = [f"{p}.{j}" for j in range(n - k, n + k + 1) if f"{p}.{j}" in self.sent and j != n]
        return sorted(ids, key=lambda x: abs(int(x.rsplit(".", 1)[1]) - n))


NUM_FORMS = lambda v: _num_forms(v)


def _num_forms(v) -> list[str]:
    """Printed forms of a number to look for in a sentence ("-0.5" -> "−0.5", "-0.5", "0.5", "-.5")."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return []
    a = abs(v)
    reps = {repr(a), f"{a:g}"}
    if float(a).is_integer():
        reps.add(str(int(a)))
    for nd in range(1, 5):
        s = f"{a:.{nd}f}"
        if float(s) == a:
            reps.add(s)
    if a < 1:
        reps |= {r.lstrip("0") for r in list(reps) if r.startswith("0.")}
    if a >= 1000:
        reps |= {f"{int(a):,}" if float(a).is_integer() else f"{a:,}"}
    return sorted(reps, key=len, reverse=True)


ORBITAL = re.compile(r"\d[spdf](?:\d/\d)?(?![a-z])")


def find_number(sentence: str, v) -> int:
    """Position of the number v in a sentence (not inside a longer number), or -1."""
    for r in _num_forms(v):
        for m in re.finditer(re.escape(r), sentence):
            a, b = m.start(), m.end()
            if a > 0 and (sentence[a - 1].isdigit() or (sentence[a - 1] == "." and a > 1 and sentence[a - 2].isdigit())):
                continue
            if b < len(sentence) and (sentence[b].isdigit() or (sentence[b] == "." and b + 1 < len(sentence) and sentence[b + 1].isdigit())):
                continue
            if a > 0 and sentence[a - 1] == "/" and a > 1 and sentence[a - 2].isdigit():
                continue                     # the denominator of a label (2p3/2) or fraction
            if a > 0 and sentence[a - 1].isalpha() and not r.startswith(("-", "−", "+")):
                continue                     # a formula digit (CO2, O2, Cu2O, NO3-), never a value
            if ORBITAL.match(sentence[a:]) and re.search(r"\b[A-Z][a-z]?\s*$", sentence[:a]):
                continue                     # an orbital label (Bi 4f, Sn 3d, Cu 2p), never a value
            return a
    return -1


WORDS = {1: "one|once|single", 2: "two|twice|double|duplicate", 3: "three|thrice|triplicate|triple", 4: "four",
         5: "five", 6: "six", 7: "seven", 8: "eight", 9: "nine", 10: "ten", 12: "twelve|dozen", 20: "twenty",
         100: "hundred"}


def printed(sentence: str, v) -> bool:
    """Whether the number v is printed in the sentence: as digits (find_number), in scientific notation
    ("4.95 × 10−5", "5.2e-5") or, for a small count, as a word ("three", "twice")."""
    if find_number(sentence, v) >= 0:
        return True
    try:
        x = float(v)
    except (TypeError, ValueError):
        return False
    if x != 0 and (abs(x) < 1e-3 or abs(x) >= 1e5):
        e = int(f"{x:e}".split("e")[1])
        m = x / 10 ** e
        for mm, ee in ((m, e), (m * 10, e - 1), (m / 10, e + 1)):
            if find_number(sentence, round(mm, 6)) >= 0 and re.search(r"10\s*[\^]?\s*\(?\s*[−\-–]?\s*" + str(abs(ee)) + r"\b|[eE][−\-]?0*" + str(abs(ee)) + r"\b", sentence):
                return True
    if x == int(x) and int(x) in WORDS and re.search(r"\b(?:" + WORDS[int(x)] + r")\b", sentence, re.I):
        return True
    return False


def window(sentence: str, pos: int, before: int = 70, after: int = 50) -> str:
    """A word-bounded window of the sentence around pos."""
    if len(sentence) <= before + after + 20:
        return sentence
    a = max(0, pos - before)
    b = min(len(sentence), pos + after)
    if a > 0:
        sp = sentence.find(" ", a)
        a = sp + 1 if 0 <= sp < pos else a
    if b < len(sentence):
        sp = sentence.rfind(" ", pos, b)
        b = sp if sp > pos else b
    return sentence[a:b].strip()


if __name__ == "__main__":
    import sys
    ix = Index(Path(sys.argv[1]))
    print(len(ix.sent), "sentences;", len(ix.render()), "chars")
    print(ix.render()[:3000])


NUM_RE = re.compile(r"(?<![A-Za-z\d.,/)\]–−-])[−–-]?\d+(?:[.,]\d+)?(?![\d])")
SKIP_BEFORE = re.compile(r"(?:Fig(?:ure)?s?\.?|Tables?|Eqs?\.?|Equations?|Refs?\.?|S|Supplementary|Note|No\.|step|Step|ICDD|JCPDS|PDF#?)\s*$")
BOILER = re.compile(r"University|Department|Laboratory|Division|e-?mail|doi\.org|NATURE COMMUNICATIONS|"
                    r"www\.|Received|Accepted|Published|contributed equally|Correspondence|©|Open Access", re.I)
CITE = re.compile(r"(?<=[A-Za-z)\]])\d+(?:\s?[,–−-]\s?\d+)*(?=[\s.,;:)]|$)")
MILLER = re.compile(r"\(\s*\d{3}\s*\)|\(\d\s\d\s\d\)")


def numbers_in(sentence: str) -> list[float]:
    """Numbers a curator might record from a sentence of prose. Not: figure/table/equation/reference numbers,
    citation superscripts (VASP56,57; cycle)2,3), Miller indices ((100)), years, formula digits (NO3, H2O), page
    furniture (affiliations, DOIs, headers), or the axis/legend text of a figure caught in the text layer (a
    'sentence' that is mostly numbers)."""
    if BOILER.search(sentence):
        return []
    toks = sentence.split()
    if toks and sum(bool(re.fullmatch(r"[−–+-]?\d+(\.\d+)?", t)) for t in toks) > 0.3 * len(toks):
        return []
    s2 = MILLER.sub(" (hkl) ", CITE.sub("", sentence))
    out = []
    for m in NUM_RE.finditer(s2):
        a, b = m.start(), m.end()
        t = m.group().replace("−", "-").replace("–", "-")
        if "," in t and not re.fullmatch(r"-?\d{1,3},\d{3}", t):
            t = t.split(",")[0]
        t = t.replace(",", "")
        if SKIP_BEFORE.search(s2[max(0, a - 22):a]):
            continue
        if re.match(r"[a-h](?:[\s,–-]|$)", s2[b:b + 2]) and re.search(r"Fig", s2[max(0, a - 30):a]):
            continue
        try:
            v = float(t)
        except ValueError:
            continue
        if 1900 <= v <= 2100 and "." not in t:
            continue
        out.append(v)
    return out


def _power(h: str) -> float:
    """The factor a column header's power of ten asks for (superscripts lost in extraction: 103 = 10^3, 10−3 = 10^-3)."""
    m = re.search(r"\(\s*[×x*]?\s*10\s*\^?\s*([−\-–]?)\s*(\d)\s+[^)]*\)", h)     # (10−3 A cm−2), (*10-5 mA/cm2)
    if m:
        return 10.0 ** (-int(m.group(2)) if m.group(1) else int(m.group(2)))
    m = re.search(r"[×x]\s*10\s*\^?\s*([−\-–]?)\s*(\d)(?!\d)", h)                # σ2×103: cell = q × 10^k
    if m:
        k = -int(m.group(2)) if m.group(1) else int(m.group(2))
        return 10.0 ** (-k)
    return 1


def header_unit(h: str) -> str:
    """The unit a column header prints in its parentheses, without a power of ten ("i0 (*10-5 mA/cm2)" -> "mA/cm2",
    "FE (%)" -> "%"), else ""."""
    m = re.search(r"\(([^()]*)\)\s*$", h.strip())
    if not m:
        return ""
    return re.sub(r"^\s*[×x*]?\s*10\s*\^?\s*[−\-–]?\s*\d\s*", "", m.group(1)).strip()


NUMTOK = r"[−\-–]?\d+(?:\.\d+)?"
RANGE_SEP = r"\s*(?:–|—|−|-|~|to)\s*"


def range_at(sentence: str, pos: int):
    """(lo, hi) when the number at pos is one end of a printed range ("25–28 wt%", "0.1-0.3 V", "5 to 10 min")."""
    m0 = re.match(NUMTOK, sentence[pos:])
    if not m0:
        return None
    tok = m0.group(0)
    f = lambda t: float(t.replace("−", "-").replace("–", "-"))
    change = re.compile(r"(?:decreas|increas|drop|declin|rais|ris|rose|doubl|tripl|jump|grow|grew|reduc|chang|shift|improv|enhanc|went|fell|"
                        r"climb|boost|lower|elevat)\w*\b[^.;]{0,25}$", re.I)
    # "92–8% v/v" (a gas mix printed as two parts that sum to 100, the larger first) is a composition, not a range
    parts = lambda a, b: a > b and abs(a + b - 100) < 0.6
    m = re.match(RANGE_SEP + "(" + NUMTOK + r")(?![\d.]|\s*[:/])", sentence[pos + len(tok):])
    if m and not change.search(sentence[max(0, pos - 45):pos]):
        if parts(f(tok), f(m.group(1))):
            return None
        return tuple(sorted((f(tok), f(m.group(1)))))
    w = sentence[max(0, pos - 25):pos]
    m = re.search("(?<![\\d.:/])(" + NUMTOK + ")" + RANGE_SEP + "$", w)
    if m and tok[0].isdigit():
        start = pos - len(w) + m.start()
        if not change.search(sentence[max(0, start - 45):start]):        # "decreased from 2.2 to 0.7": a change
            if parts(f(m.group(1)), f(tok)):
                return None
            return tuple(sorted((f(m.group(1)), f(tok))))
    return None


def ratio_at(sentence: str, pos: int):
    """The printed ratio ("1:4") when the number at pos is one of its parts, else None."""
    m = re.match(r"\d+(?:\.\d+)?\s*:\s*\d+(?:\.\d+)?(?:\s*:\s*\d+(?:\.\d+)?)?", sentence[pos:])
    if m:
        return m.group(0)
    m = re.search(r"(\d+(?:\.\d+)?\s*:\s*)+$", sentence[max(0, pos - 20):pos])
    if m and re.match(r"\d", sentence[pos:]):
        e = re.match(r"\d+(?:\.\d+)?", sentence[pos:]).group(0)
        return (m.group(0) + e).strip()
    return None
