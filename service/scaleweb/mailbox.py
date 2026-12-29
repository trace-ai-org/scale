"""Collect the facts recorded from papers, and the private copies of papers, from the mailbox (service/source-mailbox)
into the archive on this computer.

    python -m scaleweb.mailbox                 # collect what waits, once
    python -m scaleweb.mailbox --watch 300     # and again every 300 seconds
    python -m scaleweb.mailbox --forget KEY --by LOGIN     # delete the copy a contributor asked to be deleted
    python -m scaleweb.mailbox --facts KEY --from FOLDER [--drop-paper]     # a kept paper's own fact record; then the paper goes

This computer asks the mailbox; nothing reaches in, so it may sit behind a campus network. Each paper (its PDF, its page
text, what identifies it, who agreed and when) is checked against its digests, kept in the archive (archive.py: the
folder ``--recurate`` curates again from) and only then deleted from the mailbox: a stop in between loses nothing, and the
next run takes it again. A PDF whose text prints neither the DOI nor the title it was sent as is set aside in
``unmatched/`` for a person. A source sent as its facts (``scale.factrecord``) comes without its paper: the record, and the pictures it lists, each a PDF of
one page with the digest the record gives. ``--facts`` keeps a record made on this computer beside the paper it was made
from, and with ``--drop-paper`` deletes that paper, if the record is complete.

``index.csv`` lists the archive: DOI, title, year, authors, venue and folder, what a paper is
found by in an index of the literature.

Settings (the environment): ``SCALE_MAILBOX_URL``; the key, in ``SCALE_MAILBOX_KEY`` or a file only you can read
(``SCALE_MAILBOX_KEY_FILE``); ``SCALE_WEB_ARCHIVE``, a private folder outside any repository.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable

from .archive import Archive, kept_pictures, plain_doi

ITEM = re.compile(r"[a-z0-9-]{1,39}/[0-9a-f]{64}")
COLUMNS = ("doi", "title", "year", "authors", "venue", "folder", "source_id", "github", "agreed_at", "pdf_sha256", "kept_as")
MAX_RECORD, MAX_FIELD, MAX_POINTS = 8 * 2 ** 20, 2000, 400_000      # of a fact record: bytes, characters, plotted points
Ask = Callable[[str, str], bytes]


def client(url: str, key: str) -> Ask:
    """Ask the mailbox ``(method, path)``, with the key; only over https (or to this computer, for a test)."""
    u = urllib.parse.urlparse(url)
    if u.scheme != "https" and u.hostname not in ("localhost", "127.0.0.1"):
        raise SystemExit("SCALE_MAILBOX_URL must be https: the key goes with every request")

    def ask(method: str, path: str) -> bytes:
        req = urllib.request.Request(url.rstrip("/") + path, method=method,
                                     headers={"Authorization": f"Bearer {key}", "User-Agent": "scale-mailbox"})
        with urllib.request.urlopen(req, timeout=120) as r:      # noqa: S310  (https, checked above)
            return r.read()
    return ask


def _letters(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", s.lower())


def is_paper(meta: dict, text: str) -> bool:
    """Whether the text prints the DOI or the title the paper was sent as."""
    doi, title = str(meta.get("doi") or "").lower(), _letters(str(meta.get("title") or ""))
    return bool(doi and re.search(re.escape(doi) + r"(?![a-z0-9])", text.lower())) or \
        (len(title) >= 20 and title in _letters(text))


def _outside_git(root: Path) -> None:
    """Papers are never kept inside a repository, where one commit could publish them."""
    for d in (root, *root.parents):
        if (d / ".git").exists():
            raise SystemExit(f"{root} is inside the repository {d}: choose a private folder outside it")


def take(ask: Ask, item: str, archive: Archive) -> dict:
    """One paper: fetched, checked, kept, and then deleted from the mailbox."""
    from scale import rights
    if not ITEM.fullmatch(item):
        raise ValueError(f"not a paper's name: {item!r}")
    meta = json.loads(ask("GET", f"/papers/{item}/meta.json"))
    pdf, pages = ask("GET", f"/papers/{item}/paper.pdf"), ask("GET", f"/papers/{item}/pages.txt")
    login, sha = item.split("/")
    if hashlib.sha256(pdf).hexdigest() != sha or hashlib.sha256(pages).hexdigest() != meta.get("text_sha256"):
        raise ValueError(f"{item}: the files are not the ones that were sent; left in the mailbox")
    text = pages.decode("utf-8")
    about = {k: meta.get(k) for k in ("year", "authors", "venue", "source_id", "pdf_sha256", "agreed_to", "agreed_at")}
    if not is_paper(meta, text):
        d = archive.root / "unmatched" / f"{login}-{sha[:16]}"
        d.mkdir(parents=True, exist_ok=True)
        (d / "paper.pdf").write_bytes(pdf)
        (d / "pages.txt").write_bytes(pages)
        (d / "sent-as.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
        ask("DELETE", f"/papers/{item}")
        return {"title": meta.get("title"), "kept": False, "folder": str(d.relative_to(archive.root))}
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", str(meta.get("slug") or "source")).strip(".-") or "source"
    licence = str(meta.get("licence") or "")
    entry = {"class": rights.reusable_class(licence) or "in_copyright", "licence": licence or "not verified",
             "basis": "the licence Crossref records with the DOI" if licence else "no open licence found at Crossref"}
    with tempfile.TemporaryDirectory(dir=archive.root) as tmp:
        (Path(tmp) / f"{slug}.txt").write_bytes(pages)
        (Path(tmp) / "paper.pdf").write_bytes(pdf)
        key = archive.keep(Path(tmp) / f"{slug}.txt", doi=meta.get("doi"), title=meta.get("title"), rights=entry, login=login,
                           consent=True, schema_version=meta.get("schema_version"), graph_sha256=None,
                           pdf=Path(tmp) / "paper.pdf", about=about, by_agreement=True)
    if not key or archive.pdf(key) is None and archive.facts(key) is None:      # one replaced by its facts is not kept again
        raise ValueError(f"{item}: the archive did not keep it; left in the mailbox")
    ask("DELETE", f"/papers/{item}")
    return {"title": meta.get("title"), "kept": True, "folder": key}


def _one_page(data: bytes) -> bool:
    """A picture of a record is a PDF of one page: a paper sent under a picture's name is not kept."""
    try:
        import pymupdf
    except ImportError:                                   # nothing is thrown away for want of a reader
        raise ValueError("its pictures cannot be checked without PyMuPDF (pip install \"scale-catal[pdf]\"); left in the mailbox") from None
    try:
        with pymupdf.open(stream=data, filetype="pdf") as d:
            return d.page_count == 1
    except Exception:
        return False


NOT_WORDS = re.compile(r"[^A-Za-z\u00aa-\uffff]+")            # digits, signs and spaces


def fact_record(raw: bytes) -> dict:
    """The record in ``raw``, or a ValueError for anything ``scale.factrecord`` would not have written: it comes from
    whoever signed in, and a text longer than a fact's, wherever it stands, or a structure without end is not kept."""
    if len(raw) > MAX_RECORD:
        raise ValueError("the record is too large")
    try:
        rec = json.loads(raw.decode("utf-8"))
        json.dumps(rec, ensure_ascii=False).encode("utf-8")               # no half of a character, which nothing could print
    except RecursionError:
        raise ValueError("the record is nested too deeply") from None

    def short(x, most=MAX_FIELD) -> bool:
        return x is None or isinstance(x, (bool, int, float)) or isinstance(x, str) and len(x) <= most

    def pairs(x) -> bool:                                 # an axis of categories has words where another has numbers
        return isinstance(x, list) and all(isinstance(p, list) and len(p) == 2 and all(short(v, 200) for v in p) for p in x)

    def bounded(x) -> bool:
        todo = [x]
        while todo:
            v = todo.pop()
            if isinstance(v, str) and len(v) > MAX_FIELD and (len(v) > 20 * MAX_FIELD or len(NOT_WORDS.sub("", v)) > MAX_FIELD):   # a list of numbers is no text
                return False
            todo += [*v, *v.values()] if isinstance(v, dict) else v if isinstance(v, list) else []
        return True

    def fact(f) -> bool:
        return (isinstance(f, dict) and {"type", "cited", "subject", "statement", "value", "unit", "context", "sentences"} <= set(f)
                and all(isinstance(f[k], str) for k in ("type", "statement"))
                and (isinstance(f["subject"], str) or isinstance(f["subject"], list) and len(f["subject"]) <= 50 and all(isinstance(s, str) for s in f["subject"]))
                and isinstance(f["sentences"], list) and len(f["sentences"]) <= 200 and all(isinstance(s, str) and len(s) <= 40 for s in f["sentences"])
                and all(short(f.get(k), 400) for k in ("unit", "x_unit")) and all(short(f.get(k), 100) for k in ("figure", "table", "picture"))
                and ("points" not in f or pairs(f["points"]) and {"x", "x_unit"} <= set(f))
                and all(short(v) or isinstance(v, list) and len(v) <= 200 for k, v in f.items() if k not in ("points", "sentences")))
    if not (isinstance(rec, dict) and str(rec.get("format")).startswith("scale-fact-record/") and isinstance(rec.get("source"), dict)
            and all(short(v) for v in rec["source"].values()) and short(rec.get("title")) and isinstance(rec.get("names"), list)
            and all(isinstance(n, str) and len(n) <= MAX_FIELD for n in rec["names"]) and isinstance(rec.get("facts"), list) and rec["facts"]
            and bounded(rec) and all(map(fact, rec["facts"])) and sum(len(f.get("points") or ()) for f in rec["facts"]) <= MAX_POINTS
            and isinstance(rec.get("figures") or {}, dict) and isinstance((rec.get("figures") or {}).get("kept") or [], list)
            and all(isinstance(k, dict) and {"file", "sha256"} <= set(k) for k in (rec.get("figures") or {}).get("kept") or [])):
        raise ValueError("not a fact record")
    kept_pictures(rec)
    return rec


def take_facts(ask: Ask, item: str, archive: Archive) -> dict:
    """The facts of one paper: fetched, checked, kept as the source, and then deleted from the mailbox."""
    from scale import factrecord, rights
    if not ITEM.fullmatch(item):
        raise ValueError(f"not a record's name: {item!r}")
    meta, raw = json.loads(ask("GET", f"/facts/{item}/meta.json")), ask("GET", f"/facts/{item}/record.json")
    login, sha = item.split("/")
    if hashlib.sha256(raw).hexdigest() != sha:
        raise ValueError(f"{item}: the record is not the one that was sent; left in the mailbox")
    try:
        rec = fact_record(raw)
    except ValueError as e:
        raise ValueError(f"{item}: {e}; left in the mailbox") from None
    listed = kept_pictures(rec)
    about = {k: meta.get(k) for k in ("year", "authors", "venue", "source_id", "agreed_to", "agreed_at")}
    doi, own = plain_doi(meta.get("doi")), plain_doi(rec["source"].get("doi"))
    title = _letters(str(meta.get("title") or ""))
    theirs = _letters(str(rec.get("title") or ""))
    if doi and own:
        same = doi == own
    elif doi or own:                                      # one names a DOI the other does not know: the titles have to say
        same = len(title) >= 20 and title == theirs
    else:                                                 # a source without a DOI: filed, as long as nothing contradicts it
        same = not (title and theirs) or title == theirs
        about["identified"] = bool(title or theirs)
    good, not_one = {}, []
    for n in meta.get("pictures") or []:
        if not (isinstance(n, str) and n in listed):
            continue
        data = ask("GET", f"/facts/{item}/{n}")
        if hashlib.sha256(data).hexdigest() != listed[n]:
            raise ValueError(f"{item}: the picture {n} is not the one that was sent; left in the mailbox")
        if _one_page(data):
            good[n] = data
        else:
            not_one.append(n)
    left = sorted(set(listed) - set(good))
    out = {"title": meta.get("title"), "facts": len(rec["facts"]), "complete": rec.get("complete") is True,
           **({"pictures_not_kept": left} if left else {})}
    if not same:
        d = archive.root / "unmatched" / f"{login}-{sha[:16]}"
        d.mkdir(parents=True, exist_ok=True)
        (d / "record.json").write_bytes(raw)
        for n, b in good.items():
            (d / "pictures").mkdir(exist_ok=True)
            (d / "pictures" / n).write_bytes(b)
        (d / "sent-as.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
        ask("DELETE", f"/facts/{item}")
        return {**out, "kept": False, "folder": str(d.relative_to(archive.root))}
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", str(meta.get("slug") or "source")).strip(".-") or "source"
    licence = str(meta.get("licence") or "")
    entry = {"class": rights.reusable_class(licence) or "in_copyright", "licence": licence or "not verified",
             "basis": "the licence Crossref records with the DOI" if licence else ("Crossref did not answer when it was sent; the licence is to be looked up"
                                                                                         if meta.get("licence_checked") is False else "no open licence found at Crossref")}
    with tempfile.TemporaryDirectory(dir=archive.root) as tmp:
        t = Path(tmp)
        (t / f"{slug}.txt").write_text(factrecord.as_text(rec), encoding="utf-8")
        (t / "record.json").write_bytes(raw)
        for n, b in good.items():
            (t / n).write_bytes(b)
        key = archive.keep(t / f"{slug}.txt", doi=meta.get("doi"), title=meta.get("title"), rights=entry, login=login, consent=True,
                           schema_version=meta.get("schema_version"), graph_sha256=None, about=about, by_agreement=True,
                           record=t / "record.json", pictures=[t / n for n in good])
    if not key or archive.facts(key) is None:
        raise ValueError(f"{item}: the archive did not keep it; left in the mailbox")
    ask("DELETE", f"/facts/{item}")
    return {**out, "kept": True, "folder": key}


def write_index(archive: Archive) -> Path:
    """``index.csv``: what each kept paper is, and its folder."""
    out, tmp = archive.root / "index.csv", archive.root / ".index.csv.part"
    with tmp.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(COLUMNS)
        for m in archive.entries():
            a = m.get("about") or {}
            row = {**a, "doi": m.get("doi"), "title": m.get("title"), "folder": m["sha256"], "kept_as": m.get("kept_as") or "paper", "authors": "; ".join(a.get("authors") or []),
                   "github": "; ".join(c["github"] for c in m.get("consents") or [])}
            # a cell a spreadsheet would run as a formula is written as text
            w.writerow([("'" + str(v)) if str(v)[:1] in "=+-@" and str(v) else v for v in ("" if row.get(c) is None else row[c] for c in COLUMNS)])
    tmp.replace(out)
    return out


def collect(ask: Ask, archive: Archive) -> dict:
    """Everything that waits. One paper's failure is that paper's: it stays in the mailbox and the rest go on."""
    archive.root.mkdir(parents=True, exist_ok=True)
    archive.root.chmod(0o700)
    done, failed = [], []
    waiting = [(take, i) for i in json.loads(ask("GET", "/papers"))["papers"]]
    try:
        waiting += [(take_facts, i) for i in json.loads(ask("GET", "/facts"))["facts"]]
    except urllib.error.HTTPError as e:                   # a mailbox deployed before it took facts
        if e.code != 404:
            raise
    for how, item in waiting:
        try:
            done.append(how(ask, item, archive))
        except Exception as e:                            # whatever one item holds, the others are collected
            failed.append({"item": item, "why": str(e) or type(e).__name__})
    write_index(archive)
    return {"collected": done, "failed": failed}


def _key() -> str:
    if os.environ.get("SCALE_MAILBOX_KEY"):
        return os.environ["SCALE_MAILBOX_KEY"].strip()
    p = Path(os.environ.get("SCALE_MAILBOX_KEY_FILE") or "").expanduser()
    if not p.is_file():
        raise SystemExit("set SCALE_MAILBOX_KEY_FILE to a file that holds the mailbox's key")
    if p.stat().st_mode & 0o077:
        raise SystemExit(f"{p} can be read by others: chmod 600 {p}")
    return p.read_text(encoding="utf-8").strip()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m scaleweb.mailbox", description=__doc__.split("\n")[0])
    ap.add_argument("--watch", type=int, metavar="SECONDS", help="collect again every SECONDS (60 at least)")
    ap.add_argument("--forget", metavar="KEY", help="delete the kept paper in this folder of the archive")
    ap.add_argument("--by", metavar="LOGIN", help="the GitHub login that asks (--forget)")
    ap.add_argument("--facts", metavar="KEY", help="keep a fact record with the kept paper in this folder of the archive")
    ap.add_argument("--from", dest="made", type=Path, metavar="FOLDER", help="the folder the record was made in (--facts)")
    ap.add_argument("--drop-paper", action="store_true", help="then delete the paper's PDF and page texts (--facts)")
    a = ap.parse_args(argv)
    if not os.environ.get("SCALE_WEB_ARCHIVE"):
        raise SystemExit("set SCALE_WEB_ARCHIVE to the private folder papers are kept in")
    archive = Archive(Path(os.environ["SCALE_WEB_ARCHIVE"]).expanduser().resolve())
    _outside_git(archive.root)
    if a.forget:
        ok = bool(a.by) and archive.forget(a.forget, a.by.lower())
        if ok:
            write_index(archive)
        print("withdrawn" if ok else "nothing withdrawn: no such paper kept by that login's agreement")
        return 0 if ok else 1
    if a.facts:
        if not a.made:
            raise SystemExit("--facts needs --from FOLDER, where the record was made")
        try:
            print(json.dumps(archive.to_facts(a.facts, a.made, drop_paper=a.drop_paper)))
        except (OSError, ValueError, KeyError) as e:
            raise SystemExit(str(e)) from None
        write_index(archive)
        return 0
    ask = client(os.environ.get("SCALE_MAILBOX_URL", ""), _key())
    while True:
        try:
            res = collect(ask, archive)
        except OSError as e:                       # offline, or the mailbox does not answer: said, and tried again
            res = {"collected": [], "failed": [{"item": "the mailbox", "why": str(e)}]}
        if res["collected"] or res["failed"] or not a.watch:
            print(json.dumps(res), flush=True)
        if not a.watch:
            return 1 if res["failed"] else 0
        time.sleep(max(60, a.watch))


if __name__ == "__main__":
    sys.exit(main())
