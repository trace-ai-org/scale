"""Publication rights of committed documents: who may see them, and how much of a source they quote.

Two rules, both run by ``scale check``:

* **Access.** Every scale-catal document committed to the repository is public: the effective stewardship
  access of its graph and of each record (the graph's default overridden field by field by the record's own,
  ``pgraph.effective_stewardship``) is ``public``, stated explicitly. A missing access is not public: SCALE's
  visibility rule (``pgraph.visible``) reads it as ``institution``, so a document without one would be hidden
  from the public by the tools while the repository publishes it. Project data is never
  committed: it stays outside the repository until it is cleared for publication.
* **Copyright cap.** A document holding research data (``data_status`` other than ``synthetic_example``) quotes
  its sources only as far as their rights allow. Each folder with such documents has a ``rights.yaml`` (the
  nearest one in the document's folder or above, within the repository)::

      limits: {quote_chars: <int>, source_chars: <int>}     # optional: lower caps for this folder
      sources:
        <source id>: {class: public_domain | open | restricted | in_copyright | synthetic,
                      licence: <SPDX id or text>, basis: <why>, text_chars: <int, optional>,
                      quote_chars: <int, optional>, source_chars: <int, optional>}

  A source without an entry counts as ``in_copyright``. For ``restricted`` and ``in_copyright`` sources each
  quoted text (``quote``, ``transcription``, ``second_reading``) is at most 300 characters, and the distinct
  quoted characters of one source are at most 4,000 and at most 10 % of ``text_chars`` when it is known.
  ``limits`` (for every capped source of the file) and a source's own ``quote_chars`` and ``source_chars`` only
  lower these caps; 0 keeps no verbatim text of the source at all (graphs/ sets it for every source in copyright).
  Public-domain, open and synthetic sources have no cap (their quotes are still only text found verbatim).

A text beyond the cap is **withheld**: the evidence item keeps its source, locator, kind (and passage, region);
the text field is removed and ``note`` records ``<field> withheld: sha256:<hex> chars:<n>``, the digest and length
of the text under the verbatim checker's normalization (``util.match_text``), appended with ``"; "`` to a note
it already has. The encoding is valid under every schema version (no kernel change), and anyone holding the
source text restores the text (``rehydrate``) by sliding a window of that length over the normalized text.

Distinct characters: each quoted text counts once per source (equal under the normalization), a text contained
in a longer quoted text of the same source counts nothing, and a text counts its length as written.
"""

from __future__ import annotations

import copy
import hashlib
import html
import json
import re
import unicodedata
from pathlib import Path, PurePosixPath

from . import layout
from .util import ScaleError, load_doc, load_yaml, match_text

RIGHTS_FILE = "rights.yaml"
RIGHTS_DIR = "rights"        # beside it: one file per contributed source, so that two contributions never edit one file
CLASSES = ("public_domain", "open", "restricted", "in_copyright", "synthetic")
CAPPED = ("restricted", "in_copyright")
UNKNOWN_CLASS = "in_copyright"
TEXT_FIELDS = ("quote", "transcription", "second_reading")
ITEM_MAX = 300              # characters of one quoted text
SOURCE_MAX = 4000           # distinct quoted characters of one source
SHARE_MAX = 0.10            # of the source's text_chars, when known
WITHHELD = re.compile(r"\b(quote|transcription|second_reading) withheld: sha256:([0-9a-f]{64}) chars:(\d+)")


# ---------------------------------------------------------------- rights files
def load_rights(path: str | Path) -> dict[str, dict]:
    """The ``sources`` of a rights file and of the files in ``rights/`` beside it (:func:`read_rights`), checked:
    every entry names a known class, a licence and a basis."""
    return parse_rights(read_rights(path), path)


def read_rights(path: str | Path) -> dict:
    """A rights file's content with the entries of ``rights/<slug>.yaml`` beside it (one file per source, written by
    the pull request that adds the source: ``commons.contribute``), as one rights file would hold them."""
    path = Path(path)
    own = sorted((path.parent / RIGHTS_DIR).glob("*.yaml")) if path.name == RIGHTS_FILE else []
    return join_rights(load_yaml(path) or {}, {str(p): load_yaml(p) for p in own}, path)


def join_rights(data, own: dict[str, object], path: str | Path):
    """The parsed rights file ``data`` with the entries of the parsed files ``own`` ({path: content}). A file of one
    source holds ``sources`` only (the limits are the folder's, in ``rights.yaml``), and a source has one entry."""
    if not own or not isinstance(data, dict) or not isinstance(data.get("sources"), dict):
        return data                                 # nothing to join, or malformed: parse_rights says how
    sources = dict(data["sources"])
    for name, one in own.items():
        if not isinstance(one, dict) or set(one) != {"sources"} or not isinstance(one["sources"], dict):
            raise ScaleError(f"{name}: holds sources: {{<source id>: {{class, licence, basis}}}} and nothing else "
                             f"(limits are set in {path})")
        for sid, e in one["sources"].items():
            if sid in sources:
                raise ScaleError(f"{name}: {sid} has a rights entry already, in {path} or another file of {RIGHTS_DIR}/")
            sources[sid] = e
    return {**data, "sources": sources}


def parse_rights(data, path: str | Path) -> dict[str, dict]:
    """:func:`load_rights` on the rights file's parsed content (``path`` names it in errors): the data guard reads
    rights files from git objects, not from the working tree."""
    data = data or {}
    if not isinstance(data, dict) or set(data) - {"sources", "limits"} or not isinstance(data.get("sources"), dict):
        raise ScaleError(f"{path}: a rights file holds sources: {{<source id>: {{class, licence, basis}}}} "
                         "and, optionally, limits: {quote_chars, source_chars}")
    limits = data.get("limits") or {}
    if not isinstance(limits, dict) or set(limits) - set(LIMIT_KEYS):
        raise ScaleError(f"{path}: limits holds quote_chars and source_chars")
    _check_limits(limits, f"{path}: limits")
    out = {}
    for sid, e in data["sources"].items():
        where = f"{path}: sources.{sid}"
        if not isinstance(e, dict) or set(e) - {"class", "licence", "basis", "text_chars", *LIMIT_KEYS}:
            raise ScaleError(f"{where}: keys are class, licence, basis and (optional) text_chars, quote_chars, source_chars")
        _check_limits(e, where)
        if e.get("class") not in CLASSES:
            raise ScaleError(f"{where}: class must be one of {', '.join(CLASSES)}")
        for k in ("licence", "basis"):
            if not isinstance(e.get(k), str) or not e[k].strip():
                raise ScaleError(f"{where}: {k} is required (an SPDX id or a text for the licence; why for the basis)")
        if "text_chars" in e and (not isinstance(e["text_chars"], int) or isinstance(e["text_chars"], bool) or e["text_chars"] <= 0):
            raise ScaleError(f"{where}: text_chars is a positive integer (the characters of the source's text)")
        out[str(sid)] = {**{k: v for k, v in limits.items() if k not in e}, **e}
    return out


LIMIT_KEYS = ("quote_chars", "source_chars")


def _check_limits(e: dict, where: str) -> None:
    for k in LIMIT_KEYS:
        if k in e and (not isinstance(e[k], int) or isinstance(e[k], bool) or e[k] < 0):
            raise ScaleError(f"{where}: {k} is an integer, 0 or more (it only lowers the cap)")


def rights_file(doc_path: str | Path, repo: str | Path | None = None) -> Path | None:
    """The rights file that covers a document: the nearest ``rights.yaml`` in its folder or above (not above the
    repository root, when one is given); a graph kept as parts is its folder, so the search starts in it."""
    p = Path(doc_path).resolve()
    p = p if p.is_dir() else p.parent
    stop = Path(repo).resolve() if repo else None
    for d in [p, *p.parents]:
        if (d / RIGHTS_FILE).is_file():
            return d / RIGHTS_FILE
        if stop is not None and d == stop:
            break
    return None


def source_rights(rights: dict[str, dict], sid: str) -> dict:
    return rights.get(sid) or {"class": UNKNOWN_CLASS, "licence": "unknown", "basis": "no rights entry: in copyright"}


def limit(entry: dict) -> int | None:
    """The distinct-character cap of a source (None: no cap)."""
    if entry["class"] not in CAPPED:
        return None
    top = min(SOURCE_MAX, entry.get("source_chars", SOURCE_MAX))
    return min(top, int(SHARE_MAX * entry["text_chars"])) if entry.get("text_chars") else top


def item_limit(entry: dict) -> int | None:
    """The cap of one quoted text of a source (None: no cap)."""
    return min(ITEM_MAX, entry.get("quote_chars", ITEM_MAX)) if entry["class"] in CAPPED else None


# ---------------------------------------------------------------- quoted text
def digest(text: str) -> tuple[str, int]:
    """sha256 and length of a text under the verbatim checker's normalization."""
    n = match_text(text)
    return hashlib.sha256(n.encode("utf-8")).hexdigest(), len(n)


def items(doc: dict):
    """Every evidence item of a document: (record, record id, index, item)."""
    for rec in doc.get("nodes", []) + doc.get("links", []):
        for i, ev in enumerate((rec.get("props") or {}).get("evidence") or []):
            if isinstance(ev, dict):
                yield rec, str(rec.get("id")), i, ev


def distinct_chars(texts: list[str]) -> int:
    """Distinct quoted characters: equal texts (normalized) once, texts inside a longer one not at all."""
    by_norm: dict[str, str] = {}
    for t in texts:
        by_norm.setdefault(match_text(t), t)
    keys = sorted(by_norm, key=len, reverse=True)
    kept: list[str] = []
    for k in keys:
        if not any(k in o for o in kept):
            kept.append(k)
    return sum(len(by_norm[k]) for k in kept)


def _numeric(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _values(o):
    """The value objects (status + a number) inside a record's properties."""
    if isinstance(o, dict):
        if "status" in o and any(_numeric(o.get(k)) for k in ("value", "lower", "upper")):
            yield o
        for k, v in o.items():
            if k != "evidence":
                yield from _values(v)
    elif isinstance(o, list):
        for v in o:
            yield from _values(v)


def quantitative(rec: dict, ev: dict) -> bool:
    """Whether an evidence item supports a quantitative value: a value of its record cites it (``evidence_ids``),
    or, where no value of the record names its evidence, the record states a value at all."""
    vals = list(_values(rec.get("props") or {}))
    named = [v for v in vals if v.get("evidence_ids")]
    if named:
        return bool(ev.get("id")) and any(ev["id"] in (v.get("evidence_ids") or []) for v in named)
    return bool(vals)


def withheld(ev: dict) -> list[tuple[str, str, int]]:
    """The withheld texts an evidence item records in its note: (field, sha256, normalized length)."""
    return [(m.group(1), m.group(2), int(m.group(3))) for m in WITHHELD.finditer(str(ev.get("note") or ""))]


# ---------------------------------------------------------------- report
def report(doc: dict, rights: dict[str, dict]) -> dict:
    """Per source: its class and licence, its quoted texts and the withheld ones, its distinct quoted characters
    against its cap, and the violations. Sources without a rights entry are listed apart (an error for a check)."""
    by_src: dict[str, list[str]] = {}
    held: dict[str, int] = {}
    longest: dict[str, int] = {}
    for _, _, _, ev in items(doc):
        sid = str(ev.get("source"))
        for f in TEXT_FIELDS:
            if isinstance(ev.get(f), str) and ev[f]:
                by_src.setdefault(sid, []).append(ev[f])
                longest[sid] = max(longest.get(sid, 0), len(ev[f]))
        if withheld(ev):
            held[sid] = held.get(sid, 0) + len(withheld(ev))
    sources = sorted({n["id"] for n in doc.get("nodes", []) if n.get("label") == "Source"} | set(by_src) | set(held))
    rows, problems = {}, []
    for sid in sources:
        e = source_rights(rights, sid)
        texts = by_src.get(sid, [])
        cap = limit(e)
        row = {"class": e["class"], "licence": e["licence"], "quoted_items": len(texts), "withheld_items": held.get(sid, 0),
               "distinct_chars": distinct_chars(texts), "longest": longest.get(sid, 0), "cap": cap,
               **({"text_chars": e["text_chars"]} if e.get("text_chars") else {}), "violations": []}
        if cap is not None:
            most = item_limit(e)
            over = [t for t in texts if len(t) > most]
            if over:
                row["violations"].append(f"{len(over)} quoted texts longer than {most} characters (longest {max(map(len, over))})")
            if row["distinct_chars"] > cap:
                row["violations"].append(f"{row['distinct_chars']} distinct quoted characters; the cap is {cap}")
        problems += [f"{sid}: {v}" for v in row["violations"]]
        rows[sid] = row
    unlisted = [s for s in sources if s not in rights]
    return {"sources": rows, "unlisted": unlisted, "violations": problems, "ok": not problems}


# ---------------------------------------------------------------- cap
def _note_with(ev: dict, field: str, text: str) -> None:
    h, n = digest(text)
    mark = f"{field} withheld: sha256:{h} chars:{n}"
    ev["note"] = f"{ev['note']}; {mark}" if ev.get("note") else mark


def cap(doc: dict, rights: dict[str, dict], texts: dict[str, str] | None = None) -> tuple[dict, dict]:
    """The document with every quoted text of a capped source kept only while it fits the caps, in a stable
    priority order (evidence of quantitative values first, then shorter texts first, then by record id, item and
    field); the rest is withheld. Nothing is trimmed. ``texts`` (source id -> text) supply ``text_chars`` a rights
    entry lacks. Returns the document and a report per source."""
    out = copy.deepcopy(doc)
    texts = texts or {}
    cands: dict[str, list[tuple]] = {}
    for rec, rid, i, ev in items(out):
        sid = str(ev.get("source"))
        for f in TEXT_FIELDS:
            if isinstance(ev.get(f), str) and ev[f]:
                cands.setdefault(sid, []).append(((0 if quantitative(rec, ev) else 1), len(ev[f]), rid, i, TEXT_FIELDS.index(f), ev, f))
    summary = {}
    for sid in sorted(cands):
        e = dict(source_rights(rights, sid))
        if not e.get("text_chars") and sid in texts:
            e["text_chars"] = len(texts[sid])
        cap_chars, most = limit(e), item_limit(e)
        rows = sorted(cands[sid], key=lambda c: c[:5])
        before = distinct_chars([ev[f] for *_, ev, f in rows])
        kept: list[str] = []
        n_kept = n_held = 0
        for *_, ev, f in rows:
            t = ev[f]
            if cap_chars is None or (len(t) <= most and distinct_chars(kept + [t]) <= cap_chars):
                kept.append(t)
                n_kept += 1
            else:
                _note_with(ev, f, t)
                del ev[f]
                n_held += 1
        summary[sid] = {"class": e["class"], "cap": cap_chars, "kept": n_kept, "withheld": n_held,
                        "distinct_chars_before": before, "distinct_chars_after": distinct_chars(kept)}
    return out, {"sources": summary, "kept": sum(r["kept"] for r in summary.values()),
                 "withheld": sum(r["withheld"] for r in summary.values())}


# ---------------------------------------------------------------- rehydrate
def _clusters(text: str):
    """The text in pieces that normalize independently: a character with the combining marks that follow it (and
    any character that composes with the one before it, as Hangul jamo do), since NFKC composes across them."""
    start = 0
    for i in range(1, len(text) + 1):
        if i < len(text) and (unicodedata.combining(text[i])
                              or len(unicodedata.normalize("NFC", text[i - 1] + text[i])) == 1):
            continue
        yield start, text[start:i]
        start = i


def _normalized_with_positions(text: str) -> tuple[str, list[tuple[int, int]]]:
    """The source text under the checker's normalization, with the span of the raw text each normalized character
    comes from (so a match maps back to the text as written). Pieces are normalized one by one; when the
    whole text normalizes to the same length (it differs only where case mapping depends on context, as for a final
    sigma), its own characters are used, so a window matches exactly what the verbatim checker matches."""
    chars, pos = [], []
    for i, piece in _clusters(text):
        n = match_text(piece)
        chars.append(n)
        pos += [(i, i + len(piece))] * len(n)
    whole = match_text(text)
    return (whole if len(whole) == len(pos) else "".join(chars)), pos


def _without(note: str, mark: str) -> str:
    """A note with one withheld mark taken out, and the ``"; "`` that joined it (the rest of the note as written)."""
    for joined in (f"; {mark}", f"{mark}; ", mark):
        if joined in note:
            return note.replace(joined, "", 1)
    return note


def rehydrate(doc: dict, texts: dict[str, str]) -> tuple[dict, dict]:
    """Restore the withheld texts from the sources' texts: for each, a window of the recorded length over the
    normalized text whose sha256 matches; the text is the raw span it comes from (whitespace runs as one space).
    Withheld texts whose source text is missing or holds no match are reported, and their notes kept."""
    out = copy.deepcopy(doc)
    want: dict[str, dict[int, set[str]]] = {}            # source -> length -> the digests sought
    for _, _, _, ev in items(out):
        for _, h, n in withheld(ev):
            want.setdefault(str(ev.get("source")), {}).setdefault(n, set()).add(h)
    found: dict[str, dict[tuple[str, int], str]] = {}
    for sid, by_len in want.items():
        if sid not in texts:
            continue
        norm, pos = _normalized_with_positions(texts[sid])
        table: dict[tuple[str, int], str] = {}
        for n, sought in sorted(by_len.items()):
            for s in range(0, len(norm) - n + 1):
                h = hashlib.sha256(norm[s:s + n].encode("utf-8")).hexdigest()
                if h in sought and (h, n) not in table:      # the first occurrence in the text
                    table[(h, n)] = " ".join(texts[sid][pos[s][0]:pos[s + n - 1][1]].split())
        found[sid] = table
    restored, unresolved = 0, []
    for _, rid, i, ev in items(out):
        marks = withheld(ev)
        if not marks:
            continue
        sid = str(ev.get("source"))
        note = str(ev.get("note") or "")
        for f, h, n in marks:
            t = found.get(sid, {}).get((h, n))
            if t is None:
                unresolved.append({"record": rid, "evidence": i, "field": f, "source": sid,
                                   "why": "no source text" if sid not in texts else "not found in the source text"})
                continue
            ev[f] = t
            note = _without(note, f"{f} withheld: sha256:{h} chars:{n}")
            restored += 1
        if note:
            ev["note"] = note
        else:
            ev.pop("note", None)
    return out, {"restored": restored, "unresolved": unresolved, "ok": not unresolved}


def read_texts(directory: str | Path | None = None, pairs: list[str] | None = None, doc: dict | None = None) -> dict[str, str]:
    """Source texts by source id: ``DIR/<last segment of the id>.txt`` for each Source the document cites, and
    ``ID=FILE`` pairs (HTML entities unescaped, as for the verbatim check)."""
    out: dict[str, str] = {}
    if directory is not None:
        d = Path(directory)
        if not d.is_dir():
            raise ScaleError(f"--texts {d}: not a directory")
        ids = {str(ev.get("source")) for _, _, _, ev in items(doc or {})} | \
              {n["id"] for n in (doc or {}).get("nodes", []) if n.get("label") == "Source"}
        for sid in sorted(ids):
            f = d / f"{sid.rstrip('/').rsplit('/', 1)[-1]}.txt"
            if f.is_file():
                out[sid] = html.unescape(f.read_text(encoding="utf-8", errors="ignore"))
    for p in pairs or []:
        sid, _, path = p.partition("=")
        if not path:
            raise ScaleError(f"--source-text expects <source-id>=<file>, got {p!r}")
        out[sid] = html.unescape(Path(path).read_text(encoding="utf-8", errors="ignore"))
    return out


# ---------------------------------------------------------------- the repository
def committed_documents(repo: str | Path) -> list[Path]:
    """Every scale-catal document in the repository tree (the files a clone has: no local or build material); a
    graph kept as parts (``<folder>/header.json``, or ``<folder>/parts/header.json``) is its folder, which
    ``load_doc`` builds."""
    repo = Path(repo).resolve()
    out = []
    for p in sorted(repo.rglob("*.json")):
        rel = p.relative_to(repo)
        if any(x.startswith(".") or x == "__pycache__" for x in rel.parts) or rel.parts[0] in layout.BUILD_DIRS \
                or layout.is_local(rel):
            continue
        try:
            head = p.read_text(encoding="utf-8", errors="ignore")
            if '"scale-catal"' not in head:
                continue
            doc = json.loads(head)
        except ValueError:
            continue
        if isinstance(doc, dict) and isinstance(doc.get("graph"), dict) and doc["graph"].get("schema") == "scale-catal":
            header = p.name == "header.json" and "nodes" not in doc             # a graph kept as parts: its folder
            out.append((p.parent.parent if p.parent.name == "parts" else p.parent) if header else p)
    return out


def access_problems(repo: str | Path, docs: list[Path] | None = None) -> list[str]:
    """Committed documents whose graph or any record is not explicitly public (effective stewardship access;
    a missing access counts as not public, as ``pgraph.visible`` reads it)."""
    repo = Path(repo).resolve()
    out = []
    for p in docs if docs is not None else committed_documents(repo):
        rel = p.relative_to(repo).as_posix() if p.is_relative_to(repo) else str(p)
        out += doc_access_problems(load_doc(p), rel)
    return out


def doc_access_problems(doc: dict, rel: str) -> list[str]:
    """:func:`access_problems` for one document (``rel`` names it): its graph and every record explicitly public."""
    from .pgraph import effective_stewardship, stewardship_of
    out = []
    graph = doc.get("graph") if isinstance(doc.get("graph"), dict) else {}
    g = stewardship_of(graph.get("stewardship"))
    if g.get("access") != "public":
        out.append(f"{rel}: the graph's stewardship access is {g['access']}" if g.get("access") else
                   f"{rel}: the graph states no stewardship access (read as institution); declare access: public")
    bad = [r.get("id") for r in doc.get("nodes", []) + doc.get("links", [])
           if effective_stewardship(doc, r).get("access") != "public"]
    if bad:
        out.append(f"{rel}: {len(bad)} records are not public (e.g. {bad[0]})")
    return out


def copyright_check(repo: str | Path) -> dict:
    """The cap over every committed document that holds research data (any ``data_status`` but
    ``synthetic_example``, so ``mixed`` too): each needs a rights file, every Source it names a rights entry, and its
    quoted text must respect the caps."""
    repo = Path(repo).resolve()
    rows, problems = [], []
    for p in committed_documents(repo):
        doc = load_doc(p)
        if (doc.get("graph") or {}).get("data_status") == "synthetic_example":
            continue
        rf = rights_file(p, repo)
        row, found = doc_copyright_problems(doc, p.relative_to(repo).as_posix(),
                                            load_rights(rf) if rf is not None else None,
                                            rf.relative_to(repo).as_posix() if rf is not None else None)
        problems += found
        if row is not None:
            rows.append(row)
    return {"documents": rows, "problems": problems, "ok": not problems}


# ---------------------------------------------------------------- the licence rule of catal-commons
# The licences under which catal-commons, whose records are CC-BY-4.0 (REUSE.toml), keeps a source's text verbatim:
# Creative Commons Attribution alone, and the public domain (CC0, the Public Domain Mark), each as Crossref writes it (a
# URL), as Unpaywall writes it (cc-by, cc0, public-domain) or as an SPDX id (CC-BY-4.0, CC0-1.0). NonCommercial,
# NoDerivatives and ShareAlike terms do not pass through CC-BY-4.0, so a source under them is in copyright there. Every
# route into the commons holds to it: the graph explorer and the commons intake through registry_rights, and
# scale graph contribute and the web service through commons_rights (commons.contribute).
CC_BY = re.compile(r"creativecommons\.org/licenses/by/|^cc[-_ ]?by([-_ ]?v?\d[\d.]*)?$", re.I)
PUBLIC_DOMAIN = re.compile(r"creativecommons\.org/publicdomain/(zero|mark)/|^(cc[-_ ]?(0|zero)([-_ ]?v?\d[\d.]*)?|"
                           r"public[-_ ]domain|pd)$", re.I)
APPLIES = ("vor", "unspecified")    # a licence of the published text; not of a manuscript, nor for text mining only
DOI = re.compile(r"10\.\d{4,9}/\S+")
# the licence of a manuscript copy, as ``scale source start`` records the licence of an open copy that is not the
# published text (Unpaywall's acceptedVersion or submittedVersion): "cc-by (accepted manuscript)"
MANUSCRIPT = re.compile(r"\((accepted|submitted) manuscript\)$", re.I)
CREATIVE_COMMONS = re.compile(r"creativecommons\.org/licenses/|^cc[-_ ]?by", re.I)


def _parts(licence: str | None) -> list[str]:
    return [p.strip() for p in str(licence or "").split(";") if p.strip()]


def reusable_class(licence: str | None) -> str | None:
    """``public_domain`` or ``open`` for a licence under which catal-commons keeps a source's text (CC BY or the public
    domain); None for any other. A list of licences (``; ``-separated, as a Source records them) needs each to be one,
    and is ``public_domain`` only when each is. A manuscript copy's licence (``MANUSCRIPT``) is not the published
    text's and is left out: alone, it makes nothing reusable."""
    parts = [p for p in _parts(licence) if not MANUSCRIPT.search(p)]
    if not parts or not all(CC_BY.search(p) or PUBLIC_DOMAIN.search(p) for p in parts):
        return None
    return "public_domain" if all(PUBLIC_DOMAIN.search(p) for p in parts) else "open"


def commons_rights(entry: dict) -> dict:
    """The rights entry a source enters catal-commons with (``commons.contribute``, whatever route brought it): an
    ``open`` source keeps its class only under a licence ``reusable_class`` accepts; under any other (NonCommercial,
    NoDerivatives, ShareAlike, a licence not named, a manuscript copy's alone) it is taken as in copyright, its basis
    saying why, so its quotes are withheld. A ``public_domain`` source is taken at its word (a person found it so: a
    patent, a text published before 1931) unless it names a Creative Commons licence of its published text that is not
    CC BY or the public domain (a CC0 and a CC BY-NC-ND listed together). The capped classes keep no quote in graphs/."""
    if not isinstance(entry, dict):
        return entry
    cls, lic = entry.get("class"), entry.get("licence")
    published = [p for p in _parts(lic) if not MANUSCRIPT.search(p)]
    if cls == "open" and not reusable_class(lic):
        why = (f"its licence ({lic}) is a manuscript copy's, not its published text's" if _parts(lic) and not published
               else f"its licence ({lic or 'not named'}) is not CC BY or the public domain")
    elif cls == "public_domain" and any(CREATIVE_COMMONS.search(p) and not (CC_BY.search(p) or PUBLIC_DOMAIN.search(p))
                                        for p in published):
        why = f"its licence ({lic}) names one that is not CC BY or the public domain"
    else:
        return entry
    return {**entry, "class": "in_copyright",
            "basis": f"{entry.get('basis') or cls}; {why}, the licences catal-commons' CC-BY-4.0 records can carry, so "
                     "it is taken as in copyright there"}


def openly_available(entry: dict | None) -> bool:
    """Whether anyone may read the source freely: it is in the public domain or openly licensed, by its class or by a
    Creative Commons licence of its published text that catal-commons cannot keep quotes under (CC BY-NC-ND), which its
    licence names or its basis says Crossref records. A source without an entry, or whose licence is not known, is not."""
    e = entry or {}
    if e.get("class") in ("public_domain", "open"):
        return True
    return any(CREATIVE_COMMONS.search(p) and not MANUSCRIPT.search(p) for p in _parts(e.get("licence"))) or bool(
        re.search(r"Crossref records \S*creativecommons\.org/", str(e.get("basis") or "")))


def doi_of(src: dict) -> str | None:
    """A Source record's DOI (``doi``, or ``identifiers.doi``), lower-cased; None when it names none."""
    p = src.get("props") or {}
    for v in (p.get("doi"), (p.get("identifiers") or {}).get("doi")):
        m = DOI.search(str(v or ""))
        if m:
            return m.group(0).lower().rstrip(".")
    return None


def _start(lic: dict) -> str | None:
    parts = ((lic.get("start") or {}).get("date-parts") or [[]])[0] or []
    nums = [p for p in parts[:3] if isinstance(p, int)]
    return "-".join(f"{p:02d}" if i else f"{p:04d}" for i, p in enumerate(nums)) or None


def published_licences(message: dict | None, today: str) -> list[str]:
    """The licences a DOI's Crossref record (its ``message``) gives the published text (``content-version`` vor or
    unspecified, ``APPLIES``) in force on ``today`` (an ISO date), each once, in its order. A licence of the accepted
    manuscript, one for text mining only, or one whose start is still to come is not the published text's."""
    out: list[str] = []
    for x in (message.get("license") or []) if isinstance(message, dict) else []:
        url = str(x.get("URL") or "").strip() if isinstance(x, dict) else ""
        start = _start(x) if url else None
        if url and (x.get("content-version") or "unspecified") in APPLIES and not (start and start > today) \
                and url not in out:
            out.append(url)
    return out


def registry_rights(message: dict | None, doi: str, today: str) -> tuple[dict | None, str]:
    """What a DOI's Crossref record (its ``message``) says of the source's rights for catal-commons: ``(entry, why)``.
    The licences that count are those of the published text in force on ``today`` (``published_licences``); the entry
    is ``{class, licence, basis}`` when there is at least one and each is one catal-commons keeps the text under
    (``reusable_class``). Otherwise it is None (no licence, another licence, one for a manuscript or for text mining
    only, one not yet in force) and the source is taken as in copyright; ``why`` says which, in words for the
    contributor."""
    if not isinstance(message, dict):
        return None, "Crossref did not answer for its DOI"
    applies = published_licences(message, today)
    if not applies:
        return None, "Crossref records no licence of its published text"
    lic = "; ".join(applies)
    if not reusable_class(lic):
        return None, f"Crossref records {lic} for its published text, not the public domain or CC BY"
    return ({"class": reusable_class(lic), "licence": lic,
             "basis": f"the licence Crossref records with the DOI ({doi}) for the published text, read on {today}"},
            f"Crossref records {lic} for its published text")


# A source of a contribution waiting in incoming/: in copyright, no quote kept (every quote withheld, as the graph
# explorer's Contribute does and the commons intake requires), whatever the folder's own limits, unless the graph
# states a licence catal-commons keeps text under (claimed_rights).
INTAKE_RIGHTS = {"class": "in_copyright", "licence": "not verified", "quote_chars": 0, "source_chars": 0,
                 "basis": "a contribution waiting to be folded in: its source's licence was not verified"}


def claimed_rights(src: dict) -> dict | None:
    """The rights a contribution waiting in ``incoming/`` states for its source: its Source record's ``licence``, when
    the record names a DOI and each licence it lists is one catal-commons keeps text under (``reusable_class``); None
    otherwise. The graph explorer's Contribute writes it only after reading the licence in the DOI's Crossref record,
    and the commons intake reads that record again before folding the source in (``registry_rights``), withholding
    every quote when the record does not show such a licence: the claim never reaches the commons unchecked."""
    lic = (src.get("props") or {}).get("licence")
    cls = reusable_class(lic) if doi_of(src) else None
    return {"class": cls, "licence": str(lic), "basis": "stated by the contribution; the commons intake checks it with "
            "Crossref before folding it in"} if cls else None


def awaiting_intake(rel: str, rights_rel: str | None) -> bool:
    """Whether ``rel`` is a contribution waiting in the ``incoming/`` folder of the graph its rights file covers
    (graphs/catal-commons/incoming/<name>.json). Its source has no rights entry yet, and its contributor may not add
    one: the commons intake records the entry when it folds the graph in. Until then each source it names is held to
    what the intake applies: the licence the graph states for it when that is one catal-commons keeps text under
    (``claimed_rights``), else in copyright with no quote kept (``INTAKE_RIGHTS``)."""
    if not rights_rel:
        return False
    p = PurePosixPath(rel)
    return p.parent.name == "incoming" and p.parent.parent == PurePosixPath(rights_rel).parent


def doc_copyright_problems(doc: dict, rel: str, rights: dict[str, dict] | None,
                           rights_rel: str | None) -> tuple[dict | None, list[str]]:
    """:func:`copyright_check` for one document (``rel``) under the entries of the rights file that covers it
    (``rights``, None when none does; ``rights_rel`` names the file): its row of the report (None for a synthetic
    example, or when no rights file covers it) and its problems."""
    if (doc.get("graph") or {}).get("data_status") == "synthetic_example":
        return None, []
    if rights is None:
        return None, [f"{rel}: research data without a {RIGHTS_FILE} in its folder or above"]
    rep = report(doc, rights)
    if awaiting_intake(rel, rights_rel) and rep["unlisted"]:
        srcs = {n["id"]: n for n in doc.get("nodes") or [] if n.get("label") == "Source"}
        rep = report(doc, {**{s: claimed_rights(srcs.get(s) or {}) or INTAKE_RIGHTS for s in rep["unlisted"]}, **rights})
    problems = [f"{rel}: {v}" for v in rep["violations"]]
    problems += [f"{rel}: source {s} has no entry in {rights_rel}" for s in rep["unlisted"]]
    return {"document": rel, "rights": rights_rel, "sources": len(rep["sources"]),
            "quoted_items": sum(r["quoted_items"] for r in rep["sources"].values()),
            "withheld_items": sum(r["withheld_items"] for r in rep["sources"].values())}, problems


# ---------------------------------------------------------------- gap reports leaving a data repository
GAP_TEXT_MAX = 1000         # characters of a theme's own words (title, what is missing, why it matters)
GAP_THEME_KEYS = {"title": True, "cannot_express": True, "why_it_matters": True, "instances": True}
GAP_INSTANCE_KEYS = {"source": True, "locator": True, "quote": False}


def _plain(text: str) -> str:
    """A text for an issue body: one line, no @-mentions (they would notify people or call an agent)."""
    return " ".join(str(text).split()).replace("@", "@​")


def gap_report(data: dict, rights: dict[str, dict]) -> dict:
    """Check a gap report before it leaves a data repository (a data repository's find-gaps workflow posts it as
    an issue in the schema repository, a wider audience than the data's readers), and render it as Markdown.

    The report is JSON: ``{"corpus": str, "sample": int | str, "themes": [{"title", "cannot_express",
    "why_it_matters", "instances": [{"source", "locator", "quote"?}]}]}`` and nothing else, so no record or passage
    rides along in another field. Every source must have an entry in ``rights``; every quote, whatever the source's
    class, is at most 300 characters, and the distinct quoted characters of a source stay within its cap (4,000
    and 10 % of its text for capped sources, 4,000 for the others); a theme's own words are at most 1,000
    characters a field. ``markdown`` is None when anything fails."""
    problems: list[str] = []
    if not isinstance(data, dict) or set(data) - {"corpus", "sample", "themes"}:
        return {"ok": False, "problems": ["a gap report holds corpus, sample and themes, nothing else"], "markdown": None}
    themes = data.get("themes")
    if not isinstance(data.get("corpus"), str) or not isinstance(themes, list) or not themes:
        return {"ok": False, "problems": ["corpus (a path) and a non-empty list of themes are required"], "markdown": None}
    quotes: dict[str, list[str]] = {}
    for i, th in enumerate(themes, 1):
        where = f"theme {i}"
        if not isinstance(th, dict) or set(th) - set(GAP_THEME_KEYS) or any(k not in th for k in GAP_THEME_KEYS):
            problems.append(f"{where}: keys are {', '.join(GAP_THEME_KEYS)}")
            continue
        for k in ("title", "cannot_express", "why_it_matters"):
            if not isinstance(th[k], str) or not th[k].strip():
                problems.append(f"{where}: {k} is a non-empty text")
            elif len(th[k]) > GAP_TEXT_MAX:
                problems.append(f"{where}: {k} has {len(th[k])} characters; at most {GAP_TEXT_MAX} (your own words, no passages)")
        if not isinstance(th["instances"], list) or not th["instances"]:
            problems.append(f"{where}: instances is a non-empty list")
            continue
        for j, ins in enumerate(th["instances"], 1):
            w = f"{where}, instance {j}"
            if not isinstance(ins, dict) or set(ins) - set(GAP_INSTANCE_KEYS) or any(k not in ins for k, req in GAP_INSTANCE_KEYS.items() if req):
                problems.append(f"{w}: keys are source, locator and (optional) quote")
                continue
            if not all(isinstance(ins.get(k, ""), str) for k in GAP_INSTANCE_KEYS):
                problems.append(f"{w}: source, locator and quote are texts")
                continue
            sid = ins["source"]
            if sid not in rights:
                problems.append(f"{w}: source {sid} has no entry in the rights file")
            if len(ins["locator"]) > 200:
                problems.append(f"{w}: the locator has {len(ins['locator'])} characters; at most 200")
            q = ins.get("quote") or ""
            most = item_limit(source_rights(rights, sid))
            most = ITEM_MAX if most is None else most
            if len(q) > most:
                problems.append(f"{w}: the quote has {len(q)} characters; at most {most}")
            if q:
                quotes.setdefault(sid, []).append(q)
    for sid, texts in sorted(quotes.items()):
        cap = limit(source_rights(rights, sid))
        cap = SOURCE_MAX if cap is None else cap
        n = distinct_chars(texts)
        if n > cap:
            problems.append(f"source {sid}: {n} distinct quoted characters; the cap is {cap}")
    if problems:
        return {"ok": False, "problems": problems, "markdown": None}
    lines = [f"Corpus `{_plain(data['corpus']).replace('`', '')}`, sample {_plain(data.get('sample', '?'))}: "
             f"{len(themes)} gap theme{'s' if len(themes) != 1 else ''}.", ""]
    for i, th in enumerate(themes, 1):
        lines += [f"### {i}. {_plain(th['title'])}", "", f"**Cannot express:** {_plain(th['cannot_express'])}", "",
                  f"**Why it matters:** {_plain(th['why_it_matters'])}", "", "Instances:", ""]
        for ins in th["instances"]:
            q = f": “{_plain(ins['quote'])}”" if ins.get("quote") else ""
            lines.append(f"- `{_plain(ins['source']).replace('`', '')}`, {_plain(ins['locator'])}{q}")
        lines.append("")
    return {"ok": True, "problems": [], "themes": len(themes),
            "quoted_chars": {s: distinct_chars(t) for s, t in sorted(quotes.items())}, "markdown": "\n".join(lines)}
