"""The sources (sources, patents, reports) the service keeps, so that a source can be curated again (after a schema change) without anyone
uploading it again.

What is kept is the copy the contributor gave: the PDF they uploaded (or the open-access copy fetched for a DOI) and
its page texts. An embedding cannot be read back into the numbers and quotes a curation needs, so the source itself is
what is kept. It is kept in a private folder of the service (``SCALE_WEB_ARCHIVE``), never published, never committed
and never sent to a page:

* a source under an open licence (rights class ``open`` or ``public_domain``) is kept, as its licence allows;
* any other source only when the contributor agreed when they started the job (``keep_text``), which is recorded with
  their login and the time; they can withdraw it (``forget``), and the source goes when no agreement is left.

A source may be kept as its facts instead (``scale.factrecord``: ``record.json`` and, in ``pictures/``, the few original
pictures facts cannot stand for). Its ``pages.txt`` is then the record as page texts, in the record's own words, and
curating it again reads those. ``to_facts`` turns a kept paper into that and deletes the PDF and its text.

Each source is a folder named by the sha256 of its page texts: ``paper.pdf`` (when there was a PDF), ``pages.txt`` (as
``scale source start`` writes them) and ``meta.json`` (its DOI and title, its rights entry, why it is kept, who agreed, and every curation of it with the schema
version it was curated under). ``recurate`` curates the kept sources again under the commons' schema, from the PDF
when there is one (so a better reading of its tables and figures counts), else from the texts.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import time
from pathlib import Path

KEPT_BY_LICENCE = ("open", "public_domain")
PICTURE = re.compile(r"[A-Za-z0-9_-]{1,80}\.pdf")          # a record's picture: a plain name, never a path
SI_PAGE = re.compile(r"^\[page S\d+\]", re.M)               # a page of a supporting file in the page texts



def _digest(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def kept_pictures(rec: dict) -> dict[str, str]:
    """{file: sha256} of the pictures a record lists as kept."""
    kept = (rec.get("figures") or {}).get("kept") or []
    out = {k["file"]: k["sha256"] for k in kept}
    if not all(isinstance(n, str) and PICTURE.fullmatch(n) and isinstance(h, str) for n, h in out.items()):
        raise ValueError("a picture of the record has no plain file name or digest")
    return out


def plain_doi(doi: object) -> str:
    """A DOI as it is compared: without its link or prefix, lowercased; "" for what is none."""
    from scale.curate import normalize_doi
    from scale.util import ScaleError
    try:
        return normalize_doi(str(doi or ""))
    except ScaleError:
        return ""


class Archive:
    def __init__(self, root: str | Path | None):
        self.root = Path(root) if root else None

    @property
    def on(self) -> bool:
        return self.root is not None

    def _meta(self, sha: str) -> dict:
        p = self.root / sha / "meta.json"
        return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}

    def _write(self, sha: str, meta: dict) -> None:
        (self.root / sha / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1, sort_keys=True),
                                                    encoding="utf-8")

    @staticmethod
    def why(rights_class: str | None, consent: bool) -> str | None:
        """Why a source's text may be kept: its licence, the contributor's agreement, or not at all (None)."""
        return "open_licence" if rights_class in KEPT_BY_LICENCE else "consent" if consent else None

    def keep(self, pages: Path, *, doi: str | None, title: str | None, rights: dict, login: str, consent: bool,
             schema_version: str | None, graph_sha256: str | None, pdf: Path | None = None, about: dict | None = None,
             by_agreement: bool = False, record: Path | None = None, pictures: list[Path] | None = None) -> str | None:
        # pages is ``work/texts/<slug>.txt``: the slug is kept so that curating it again gives the same source id
        """Keep a curated source (its PDF, when there was one, and its page texts) when its licence or the contributor's
        agreement allows; returns the key (the sha256 of the texts), or None when nothing was kept. ``about``: what
        else identifies it (year, authors, venue, its record in the commons). ``by_agreement``: kept because the
        contributor agreed whatever its licence, so that withdrawing it deletes the copy. ``record``, ``pictures``: a fact
        record kept in place of the paper, ``pages`` being its text."""
        if not self.on or not pages.is_file():
            return None
        why = self.why(None if by_agreement else rights.get("class"), consent)
        if why is None:
            return None
        text = pages.read_text(encoding="utf-8")
        sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
        # a paper replaced by its facts does not come back, whatever pages its text has this time and whatever its file
        dropped = [m for m in self.entries() if (m.get("paper") or {}).get("deleted_at")]
        digest = _digest(pdf) if pdf is not None and pdf.is_file() else None
        gone = next((m["sha256"] for m in dropped if m["sha256"] == sha or digest and m["paper"].get("sha256") == digest
                     or record is None and doi and str(m.get("doi") or "").lower() == str(doi).lower()), None)
        sha = gone or sha
        folder = self.root / sha
        folder.mkdir(parents=True, exist_ok=True)
        if not (folder / "pages.txt").is_file():
            (folder / "pages.txt").write_text(text, encoding="utf-8")
        if pdf is not None and pdf.is_file() and not (folder / "paper.pdf").is_file() and not gone:
            shutil.copyfile(pdf, folder / "paper.pdf")
        if record is not None:
            self._add_facts(folder, record, pictures or [])
        meta = self._meta(sha) or {"sha256": sha, "consents": [], "curations": []}
        meta.update({"doi": doi or meta.get("doi"), "title": title or meta.get("title"), "rights": rights,
                     "slug": meta.get("slug") or pages.stem,
                     "kept_because": "open_licence" if why == "open_licence" or meta.get("kept_because") == "open_licence"
                     else "consent"})
        if record is not None:
            meta["kept_as"] = "facts"
        if about:
            meta["about"] = {**(meta.get("about") or {}), **{k: v for k, v in about.items() if v not in (None, "", [])}}
        if why == "consent" and not any(c["github"] == login for c in meta["consents"]):
            meta["consents"].append({"github": login, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
        meta["curations"].append({"schema_version": schema_version, "graph_sha256": graph_sha256, "by": login,
                                  "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
        self._write(sha, meta)
        return sha

    @staticmethod
    def _add_facts(folder: Path, record: Path, pictures: list[Path]) -> None:
        """A record sent to a folder. One that is there stays as it is: another sender adds only the pictures it lists
        and lacks."""
        if not (folder / "record.json").is_file():
            shutil.copyfile(record, folder / "record.json.part")
            (folder / "record.json.part").replace(folder / "record.json")
        listed = kept_pictures(json.loads((folder / "record.json").read_text(encoding="utf-8")))
        for p in pictures:
            to = folder / "pictures" / p.name
            if listed.get(p.name) == _digest(p) and not (to.is_file() and _digest(to) == listed[p.name]):
                to.parent.mkdir(exist_ok=True)
                shutil.copyfile(p, to.with_name(p.name + ".part"))      # whole, or not there
                to.with_name(p.name + ".part").replace(to)

    @staticmethod
    def _put_facts(folder: Path, record: Path, pictures: list[Path]) -> None:
        """The maintainers' own record, in place of any that is there; whole before the old one goes."""
        new = folder / "pictures.part"
        shutil.rmtree(new, ignore_errors=True)
        new.mkdir()
        for p in pictures:
            shutil.copyfile(p, new / p.name)
        shutil.copyfile(record, folder / "record.json.part")
        shutil.rmtree(folder / "pictures", ignore_errors=True)
        new.replace(folder / "pictures")
        (folder / "record.json.part").replace(folder / "record.json")

    def facts(self, sha: str) -> Path | None:
        """The fact record a source is kept as, or None."""
        p = self.root / sha / "record.json" if self.on else None
        return p if p is not None and p.is_file() else None

    def to_facts(self, sha: str, made: Path, *, drop_paper: bool = False) -> dict:
        """Keep the fact record in the folder ``made`` (``python -m scale.factrecord run``) with a kept paper and, with
        ``drop_paper``, delete the paper: its PDF and its page texts. The record has to be of this very PDF and, for the
        paper to go, complete, with every picture it lists as kept beside it; anything else raises ValueError and changes
        nothing."""
        from scale.factrecord import as_text, text_sha256
        pdf, folder = self.pdf(sha), self.root / sha
        if pdf is None or "/" in sha or ".." in sha:
            raise ValueError(f"{sha}: no kept paper to replace")
        path, meta = Path(made) / "work" / "facts" / "record.json", self._meta(sha)
        rec = json.loads(path.read_text(encoding="utf-8"))
        of, pictures = rec.get("source") or {}, kept_pictures(rec)
        files = [path.parent / "figures" / n for n in pictures]
        why = [f"the picture {f.name} is missing or changed" for f in files if not f.is_file() or _digest(f) != pictures[f.name]]
        if of.get("pdf_sha256") != _digest(pdf):          # the record says which PDF it was made from
            why.append("its record was not made from the kept PDF")
        if meta.get("doi") and of.get("doi") and plain_doi(meta["doi"]) != plain_doi(of["doi"]):
            why.append("its record has another DOI")
        if of.get("text_sha256") != text_sha256(Path(made)):
            why.append("its page texts are not those the record was made from")
        if not rec.get("facts"):
            why.append("it holds no fact")
        if drop_paper and rec.get("complete") is not True:
            why.append("the record is not complete")
        made_from = "\n".join(p.read_text(encoding="utf-8") for p in sorted((Path(made) / "work" / "texts").glob("*.txt")))
        kept_text = (folder / "pages.txt").read_text(encoding="utf-8")
        if drop_paper and len(SI_PAGE.findall(kept_text)) > len(SI_PAGE.findall(made_from)):
            why.append("the kept text has pages of supporting information the record was not made from")
        if why:
            raise ValueError(f"{made}: {'; '.join(why)}")
        text = as_text(rec)
        self._put_facts(folder, path, files)
        if drop_paper:                                    # the new text is in place before the paper goes
            part = folder / "pages.txt.part"
            part.write_text(text, encoding="utf-8")
            part.replace(folder / "pages.txt")
            meta["kept_as"] = "facts"
            meta["paper"] = {"sha256": _digest(pdf), "deleted_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
            self._write(sha, meta)
            pdf.unlink()
        return {"folder": sha, "facts": len(rec["facts"]), "pictures": len(files), "paper_deleted": drop_paper}

    def mine(self, login: str) -> list[dict]:
        """The sources kept because this login agreed: what a contributor sees and can withdraw."""
        return [{**{k: m.get(k) for k in ("sha256", "doi", "title")}, "pdf": self.pdf(m["sha256"]) is not None,
                 "facts": m.get("kept_as") == "facts"}
                for m in self.entries()
                if any(c["github"] == login for c in m.get("consents") or [])]

    def forget(self, sha: str, login: str) -> bool:
        """Withdraw a login's agreement; the source (PDF and texts) goes when it is kept by agreement and none is left."""
        if not self.on or not (self.root / sha).is_dir() or "/" in sha or ".." in sha:
            return False
        meta = self._meta(sha)
        left = [c for c in meta.get("consents") or [] if c["github"] != login]
        if len(left) == len(meta.get("consents") or []):
            return False
        meta["consents"] = left
        if meta.get("kept_because") == "consent" and not left:
            shutil.rmtree(self.root / sha)
        else:
            self._write(sha, meta)
        return True

    def entries(self) -> list[dict]:
        if not self.on or not self.root.is_dir():
            return []
        return [self._meta(p.name) for p in sorted(self.root.iterdir()) if (p / "meta.json").is_file()]

    def pages(self, sha: str, into: Path) -> Path:
        """A copy of a kept source's page texts under its own name (``<slug>.txt``) in ``into``, to curate it from."""
        into.mkdir(parents=True, exist_ok=True)
        out = into / f"{self._meta(sha).get('slug') or 'source'}.txt"
        shutil.copyfile(self.root / sha / "pages.txt", out)
        return out

    def pdf(self, sha: str) -> Path | None:
        """The kept PDF of a source, or None (a source kept from its texts alone)."""
        p = self.root / sha / "paper.pdf" if self.on else None
        return p if p is not None and p.is_file() else None

    def stale(self, version: str) -> list[dict]:
        """The kept sources whose latest curation is under another schema version than ``version``."""
        return [m for m in self.entries() if (m.get("curations") or [{}])[-1].get("schema_version") != version]

    def record(self, sha: str, version: str, graph: dict, by: str) -> Path:
        """Keep a curation made from the kept text: ``graphs/<version>.json``, listed in meta.json."""
        out = self.root / sha / "graphs" / f"{version}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        data = json.dumps(graph, ensure_ascii=False, sort_keys=True)
        out.write_text(data, encoding="utf-8")
        meta = self._meta(sha)
        meta.setdefault("curations", []).append({"schema_version": version, "by": by,
                                                 "graph_sha256": hashlib.sha256(data.encode()).hexdigest(),
                                                 "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
        self._write(sha, meta)
        return out
