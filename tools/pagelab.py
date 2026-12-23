"""The graph explorer's private graphs: any source added in the reader's browser (site/worker.js runs this module in
Pyodide), by the same code as ``scale add-source`` (docs/data.md, "In the graph explorer").

A private graph is a folder (``ROOT/<id>/``) laid out as its download is, so that the command line reproduces it:

* ``graph.json``: the document (``scale data new``, then each source added by ``scale add-source``);
* ``rights.yaml``: the rights of the sources it quotes (written by ``scale add-source``);
* ``sources/``: the files added (a table, a graph; a publication's curated graph and its rights, never its PDF; a
  knowledge-graph bundle's scale-catal document and its rights);
* ``work/mappings/``: the mapping each table was read with (``scale add-source`` saves it);
* ``manifest.json``: what made it: the tool and schema versions (the spec's sha256), each source's sha256 and how it
  was read, and the commands that rebuild ``graph.json`` from ``sources/`` in an empty folder.

Nothing here touches a network; nothing is written outside the folder. Every function returns JSON-ready data.
"""

from __future__ import annotations

import base64
import hashlib
import importlib.util
import json
import os
import re
import shlex
import shutil
from contextlib import contextmanager
from pathlib import Path

from . import __version__, addsource, datamatch, layout, pgraph
from .util import ScaleError, find_repo_root, load_doc, write_canonical

GRAPH = "graph.json"
MANIFEST = "manifest.json"
SOURCES = "sources"
MANIFEST_VERSION = 1
ACCESS = ("project", "institution", "consortium", "public")
#: the options of ``scale add-source`` a table step may carry (the rest are the router's own)
TABLE_OPTS = ("sheet", "header_row", "range", "recorded_at", "origin", "bind", "confirm", "template", "namespace", "data_rights",
              "from_source", "locator")
_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")


def _fail(msg: str) -> None:
    raise ScaleError(msg)


def _root(base: str | Path, gid: str) -> Path:
    if not isinstance(gid, str) or not _ID.match(gid):
        _fail(f"{gid!r}: a private graph's id is 1-64 lower-case letters, digits or '-'")
    return Path(base) / gid


@contextmanager
def _inside(root: Path):
    """Run with the folder as the current directory, so that the router writes and reports relative paths."""
    was = os.getcwd()
    os.chdir(root)
    try:
        yield
    finally:
        os.chdir(was)


def safe_name(name: str) -> str:
    """A file name as it is kept under sources/: its last part, letters, digits, '.', '_' and '-' only."""
    stem = Path(str(name).replace("\\", "/")).name
    clean = re.sub(r"[^A-Za-z0-9._-]+", "-", stem).strip(".-") or "file"
    return clean[:120]


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _manifest(root: Path) -> dict:
    p = root / MANIFEST
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}


def _command(parts: list[str]) -> str:
    return " ".join(shlex.quote(str(x)) for x in parts)


def _write_manifest(root: Path, man: dict, repo: Path) -> dict:
    doc = load_doc(root / GRAPH)
    spec = pgraph.load_spec(pgraph.spec_for(repo, (doc.get("graph") or {}).get("schema_version"), None, doc))
    data = (root / GRAPH).read_bytes()
    st = (doc.get("graph") or {}).get("stewardship") or {}
    man.update({
        "manifest_version": MANIFEST_VERSION,
        "made_by": "the SCALE graph explorer, in the reader's browser (nothing was uploaded)",
        "tool": f"scale-catal {__version__}",
        "schema": {"name": spec.get("schema", "scale-catal"), "version": spec["version"],
                   "spec_sha256": pgraph.spec_sha256(spec)},
        "graph": {"file": GRAPH, "sha256": sha256(data), "bytes": len(data), "title": (doc.get("graph") or {}).get("title"),
                  "access": st.get("access"), "nodes": len(doc.get("nodes") or []), "links": len(doc.get("links") or [])},
        "private": "This graph is the reader's own. The page never contributes it; it leaves this computer only as "
                   "the reader sends it.",
        "reproduce": {
            "where": "an empty folder outside the SCALE repository, with this download's sources/ copied into it",
            "commands": [s["command"] for s in man.get("steps") or [] if s.get("command")]
                        + [_command(["scale", "graph", "validate", GRAPH]), _command(["scale", "data", "verify", GRAPH])],
            "compare": f"the {GRAPH} it writes is this one, byte for byte (its sha256 above), when the tool and schema "
                       "versions are these",
        },
    })
    write_canonical(root / MANIFEST, man)
    return man


def new(base: str | Path, gid: str, project: str, contributor: str, access: str = "project", title: str | None = None,
        repo: Path | None = None) -> dict:
    """A new private graph: ``scale data new graph.json`` in its own folder (an existing folder is replaced)."""
    from .datarepo import new_document, refuse_framework
    repo = Path(repo) if repo else find_repo_root()
    if access not in ACCESS:
        _fail(f"access is one of {', '.join(ACCESS)}")
    root = _root(base, gid)
    refuse_framework(root, "a private graph")                 # before anything is made
    shutil.rmtree(root, ignore_errors=True)
    root.mkdir(parents=True)
    with _inside(root):
        res = new_document(GRAPH, project=project, contributor=contributor, access=access, title=title, repo=repo)
    cmd = ["scale", "data", "new", GRAPH, "--project", project, "--contributor", contributor, "--access", access]
    if title:
        cmd.append(f"--title={title}")                    # one word: a name that starts with "-" is not an option
    man = _write_manifest(root, {"id": gid, "steps": [{"step": "new", "command": _command(cmd)}]}, repo)
    return {"id": gid, "stewardship": res["stewardship"], "schema_version": res["schema_version"], "manifest": man}


def detect(base: str | Path, name: str | None = None, data_b64: str | None = None, text: str | None = None) -> dict:
    """What a file (its name and bytes) or a DOI (``text``) is, as ``scale add-source`` reads it
    (:func:`scale.addsource.detect`): route table, document or graph, and the format. The file is read in a scratch
    folder and not kept."""
    if text is not None:                                 # a DOI never names a file here
        from .curate import normalize_doi
        return {"detected": {"route": "document", "doi": normalize_doi(str(text)), "format": "doi"}}
    scratch = Path(base) / ".inbox"
    shutil.rmtree(scratch, ignore_errors=True)
    scratch.mkdir(parents=True)
    data = base64.b64decode(data_b64 or "")
    p = scratch / safe_name(name or "file")
    p.write_bytes(data)
    try:
        det = addsource.detect(str(p))
    except ScaleError as exc:
        raise ScaleError(str(exc).replace(str(p.resolve()), str(name)).replace(str(p), str(name))) from None
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    det.pop("path", None)
    return {"detected": det, "name": name, "sha256": sha256(data), "bytes": len(data)}


#: the most text of one data or office file the model is given to read; a longer one is a dataset, added as a table of its own
SUPPORTING_CHARS = 200_000


def _si_pages(repo: Path | None = None):
    """The curation skill's reader of supporting information, so that a page and the command line read a file alike."""
    path = Path(repo or find_repo_root()) / layout.SKILLS / "curate-corpus" / "scripts" / "si_pages.py"
    spec = importlib.util.spec_from_file_location("scale_si_pages", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def supporting(base: str | Path, name: str, data_b64: str, repo: Path | None = None) -> dict:
    """A paper's supporting file (its name and bytes; a PDF is read by the page itself) as the pages the model reads:
    ``{name, sha256, pages}``, or ``why`` it cannot be read. Read in a scratch folder and not kept."""
    data = base64.b64decode(data_b64 or "")
    scratch = Path(base) / ".supporting"
    shutil.rmtree(scratch, ignore_errors=True)
    scratch.mkdir(parents=True)
    p = scratch / safe_name(name)
    p.write_bytes(data)
    try:
        pages, why = _si_pages(repo).pages_of(p)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    chars = sum(len(x) for x in pages)
    if not why and not any(x.strip() for x in pages):
        why = "it holds no text"
    if not why and chars > SUPPORTING_CHARS:
        why = (f"too long to read as text ({chars:,} characters; {SUPPORTING_CHARS:,} at most): keep the part the paper "
               "uses, or curate a table on its own")
    return {"name": name, "sha256": sha256(data), "chars": chars, **({"why": why} if why else {"pages": pages})}


def add_supporting(texts_file: str | Path, files: list[dict], repo: Path | None = None) -> list[dict]:
    """A paper's supporting files (``{name, sha256, pages}``) after its page texts, as pages S1, S2 …, the way the
    curation skill appends them; returns each file's name, sha256 and pages."""
    si, n, chunks, out = _si_pages(repo), 0, [], []
    for f in files:
        got = si.headed(f["name"], f["pages"], n)
        out.append({"file": f["name"], "sha256": f.get("sha256"),
                    "pages": f"S{n + 1}-S{n + len(got)}" if len(got) > 1 else f"S{n + 1}"})
        chunks += got
        n += len(got)
    if chunks:
        si.join(texts_file, chunks)
    return out


def drop(base: str | Path, gid: str) -> dict:
    """Forget a private graph's folder (the reader removed it from the page)."""
    shutil.rmtree(_root(base, gid), ignore_errors=True)
    return {"id": gid, "dropped": True}


def stage(base: str | Path, gid: str, name: str, data_b64: str) -> dict:
    """Keep a file under the graph's sources/ (its name made safe; another file of that name gets the bytes' digest in
    its name) and say what it is, as ``scale add-source`` reads it (:func:`scale.addsource.detect`)."""
    root = _root(base, gid)
    if not (root / GRAPH).is_file():
        _fail(f"no private graph {gid}")
    data = base64.b64decode(data_b64)
    src = root / SOURCES
    src.mkdir(exist_ok=True)
    fname = safe_name(name)
    target = src / fname
    if target.exists() and target.read_bytes() != data:
        p = Path(fname)
        target = src / f"{p.stem}-{sha256(data)[:12]}{p.suffix}"
    if not target.exists():
        target.write_bytes(data)
    rel = target.relative_to(root).as_posix()
    with _inside(root):
        try:
            det = addsource.detect(rel)
        except ScaleError as exc:
            target.unlink(missing_ok=True)
            raise ScaleError(str(exc).replace(str(Path(rel).resolve()), name)) from None
    det["path"] = rel
    return {"file": rel, "name": name, "sha256": sha256(data), "bytes": len(data), "detected": det}


def unstage(base: str | Path, gid: str, file: str) -> dict:
    """Remove a file staged under sources/ that did not go in (skipped, refused): one no step of the manifest names
    stays out of the private graph's folder, its working copy and its download."""
    root = _root(base, gid)
    rel = str(file)
    if not rel.startswith(f"{SOURCES}/") or ".." in rel.split("/") or "\\" in rel:
        _fail(f"{file}: not a file under {SOURCES}/")
    named = {s.get("file") for s in _manifest(root).get("steps") or []}
    p = root / rel
    if rel in named or not p.is_file():
        return {"file": rel, "removed": False}
    p.unlink()
    return {"file": rel, "removed": True}


def _opts(opts: dict | None) -> dict:
    o = {k: v for k, v in (opts or {}).items() if k in TABLE_OPTS and v not in (None, "", [], {})}
    if "header_row" in o:
        o["header_row"] = int(o["header_row"])
    return o


def table(base: str | Path, gid: str, file: str, opts: dict | None = None, write: bool = False,
          repo: Path | None = None) -> dict:
    """Read a table under sources/ into the graph by ``scale add-source`` (its built-in mappings): with ``write`` false a
    dry run (what would be added, or the questions still open), else the addition, recorded in the manifest with the
    command that repeats it. The result carries the template's roles (for the confirmation view)."""
    repo = Path(repo) if repo else find_repo_root()
    root = _root(base, gid)
    o = _opts(opts)
    with _inside(root):
        res = addsource.add(file, GRAPH, repo=repo, kind="table", dry_run=not write, **o)
    if res.get("template"):
        t = next((x for x in datamatch.describe(datamatch.load_templates(repo)) if x["id"] == res["template"]), None)
        res["template_roles"] = (t or {}).get("roles") or {}
    res["library"] = [{"id": x["id"], "title": x["title"]} for x in datamatch.describe(datamatch.load_templates(repo))]
    res["command"] = addsource._command(file, GRAPH, o, [])
    if write and res.get("status") == "added":
        data = (root / file).read_bytes()
        mapping = res.get("mapping")
        mrel = Path(mapping).resolve().relative_to(root.resolve()).as_posix() if mapping else None
        man = _manifest(root)
        man.setdefault("steps", []).append({
            "step": "table", "file": file, "sha256": sha256(data), "bytes": len(data),
            "format": (res.get("detected") or {}).get("format"),
            "read": {"template": res["template"], "score": res["score"], "sheet": res.get("sheet"),
                     "bindings": res.get("bindings"), "melted": res.get("melted"), "options": o,
                     "unmapped_columns": res.get("unmapped_columns"), "notes": res.get("notes")},
            "mapping": mrel, "mapping_sha256": sha256((root / mrel).read_bytes()) if mrel else None,
            "dataset": res.get("dataset"), "records": res.get("records"), "results": res.get("results"),
            "verify": (res.get("verify") or {}).get("status"), "command": res["command"]})
        res["manifest"] = _write_manifest(root, man, repo)
        res["mapping"] = mrel
    res.pop("into", None)
    res.pop("written", None)
    return res


def graph(base: str | Path, gid: str, file: str, write: bool = False, repo: Path | None = None,
          step: dict | None = None) -> dict:
    """Merge a graph file under sources/ into the private graph (``scale add-source FILE --merge``): one of an older
    schema version moved up to the private graph's first, refused on an id conflict or a newer schema version, as the
    command does."""
    repo = Path(repo) if repo else find_repo_root()
    root = _root(base, gid)
    with _inside(root):
        res = addsource.add(file, GRAPH, repo=repo, kind="graph", merge=True, dry_run=not write)
    cmd = addsource._command(file, GRAPH, {}, ["--merge"])
    res["command"] = cmd
    if write and res.get("status") in ("merged", "unchanged"):
        data = (root / file).read_bytes()
        man = _manifest(root)
        man.setdefault("steps", []).append({"step": "graph", "file": file, "sha256": sha256(data), "bytes": len(data),
                                            "added": res.get("added"), **(step or {}), "command": cmd})
        res["manifest"] = _write_manifest(root, man, repo)
    res.pop("into", None)
    res.pop("written", None)
    return res


def publication(base: str | Path, gid: str, slug: str, doc: dict, rights_yaml: str, about: dict | None = None,
                write: bool = True, repo: Path | None = None) -> dict:
    """A publication curated in the browser (its graph and its rights), kept as sources/<slug>/graph.json and merged
    into the private graph; moved to the private graph's schema version first (``scale graph migrate``) when it pins
    another. ``about``: how it was curated (the PDF's name and sha256, the model), for the manifest; the PDF itself is
    never kept."""
    from .pgraph_migrate import raise_version
    repo = Path(repo) if repo else find_repo_root()
    root = _root(base, gid)
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", slug or ""):
        _fail("a publication's slug is lower-case letters, digits or '-'")
    head = (load_doc(root / GRAPH).get("graph") or {}).get("schema_version")
    have = (doc.get("graph") or {}).get("schema_version")
    migrated = None
    if have != head:
        spec = pgraph.load_spec(pgraph.spec_for(repo, head, None, None))
        doc, _ = raise_version(doc, head, spec)
        migrated = have
    # a folder of its own, named by its content too, so that a later curation of a file of the same name never
    # replaces what an earlier step merged (and the command line still finds it)
    body = json.dumps(doc, sort_keys=True).encode("utf-8") + (rights_yaml or "").encode("utf-8")
    slug = f"{slug[:50]}-{sha256(body)[:10]}"
    folder = root / SOURCES / slug
    fresh = not folder.exists()
    folder.mkdir(parents=True, exist_ok=True)
    write_canonical(folder / GRAPH, doc)
    (folder / "rights.yaml").write_text(rights_yaml or "sources: {}\n", encoding="utf-8")
    step = {"curated": about or {}, **({"migrated_from": migrated} if migrated else {}),
            "rights": f"{SOURCES}/{slug}/rights.yaml"}
    try:
        res = graph(base, gid, f"{SOURCES}/{slug}/{GRAPH}", write=write, repo=repo, step={"publication": step})
    except ScaleError:
        if fresh:
            shutil.rmtree(folder, ignore_errors=True)   # nothing of a refused merge stays
        raise
    if fresh and res.get("status") not in ("merged", "unchanged"):
        shutil.rmtree(folder, ignore_errors=True)
    return res


def bundle(base: str | Path, gid: str, name: str, text: str, rights_yaml: str | None = None,
           about: dict | None = None, write: bool = True, repo: Path | None = None) -> dict:
    """A knowledge-graph bundle's scale-catal document (``scale/graph.json``, which ``scale graph export --to kg-bundle
    --with-document`` ships, with the rights of the sources it quotes, ``scale/rights.yaml``), kept byte for byte as
    sources/<name>-<digest>/graph.json beside its rights.yaml and merged into the private graph as ``scale add-source
    --merge`` merges it: moved up to the private graph's schema version when it pins an older one. ``about``: the
    bundle's id, version and file, for the manifest."""
    repo = Path(repo) if repo else find_repo_root()
    stem = re.sub(r"[^a-z0-9]+", "-", Path(str(name or "bundle")).stem.lower()).strip("-")[:50] or "bundle"
    body = (text or "").encode("utf-8")
    try:
        doc = json.loads(body)
    except ValueError as exc:
        raise ScaleError(f"{name}: its scale-catal document is not JSON ({exc})") from None
    if not isinstance(doc, dict) or (doc.get("graph") or {}).get("schema") != "scale-catal":
        _fail(f"{name}: its document is not a scale-catal document")
    slug = f"{stem}-{sha256(body + (rights_yaml or '').encode('utf-8'))[:10]}"
    root = _root(base, gid)
    folder = root / SOURCES / slug
    fresh = not folder.exists()
    folder.mkdir(parents=True, exist_ok=True)
    (folder / GRAPH).write_bytes(body)
    (folder / "rights.yaml").write_text(rights_yaml or "sources: {}\n", encoding="utf-8")
    step = {"bundle": {**(about or {}), "name": name, "document_sha256": sha256(body)},
            "rights": f"{SOURCES}/{slug}/rights.yaml"}
    try:
        res = graph(base, gid, f"{SOURCES}/{slug}/{GRAPH}", write=write, repo=repo, step=step)
    except ScaleError:
        if fresh:
            shutil.rmtree(folder, ignore_errors=True)   # nothing of a refused merge stays
        raise
    if fresh and res.get("status") not in ("merged", "unchanged"):
        shutil.rmtree(folder, ignore_errors=True)
    return res


TITLE_MAX = 200                    # characters of a private graph's name


def rename(base: str | Path, gid: str, title: str, repo: Path | None = None) -> dict:
    """A private graph's new name: the graph's ``title``, and the ``--title`` its manifest's first command (``scale data
    new``) gives it, so that the manifest's commands still rebuild the graph byte for byte. Nothing else changes: its
    id, its folder and its records stay as they are."""
    repo = Path(repo) if repo else find_repo_root()
    title = " ".join(str(title or "").split())
    if not title:
        _fail("give the graph a name")
    if len(title) > TITLE_MAX:
        _fail(f"a name of at most {TITLE_MAX} characters")
    root = _root(base, gid)
    if not (root / GRAPH).is_file():
        _fail(f"no private graph {gid}")
    man = _manifest(root)
    first = (man.get("steps") or [{}])[0]
    if first.get("step") != "new" or not first.get("command"):
        _fail(f"{gid}: its manifest does not start with scale data new, so its commands could not name it anew")
    args, i = shlex.split(first["command"]), 0
    while i < len(args):                              # --title NAME or --title=NAME, as new() wrote it
        if args[i] == "--title":
            del args[i:i + 2]
        elif args[i].startswith("--title="):
            del args[i]
        else:
            i += 1
    first["command"] = _command([*args, f"--title={title}"])
    doc = load_doc(root / GRAPH)
    doc.setdefault("graph", {})["title"] = title
    write_canonical(root / GRAPH, doc)
    man = _write_manifest(root, man, repo)
    return {"id": gid, "title": title, "manifest": man}


def public_copy(base: str | Path, gid: str, new_gid: str, steps: list[int], title: str | None = None,
                repo: Path | None = None) -> dict:
    """A public copy of a private graph: a new private graph whose access is public, made by the same steps as the
    original (its manifest's) with only the sources the reader chose (``steps``: indexes into the manifest's steps,
    after its first, ``new``). A graph's access is fixed when it is made, so the copy is made anew rather than the
    original changed; the original is never touched, and the copy's manifest rebuilds it on the command line. A paper
    curated into the private graph took that graph's stewardship, so its file in the copy takes the copy's.

    What may be public is the reader's choice, source by source: a published paper's records state public facts (its
    quotes are withheld when it is contributed, by its rights), while a table of the reader's own data usually may not
    be published. A step that needs another left out (a table linked to a paper by --from-source) fails, and then
    nothing is made. ``restricted`` counts the records whose own stewardship still keeps them from the public (a
    graph merged with its own); the explorer's Contribute refuses a graph that holds any."""
    from datetime import date
    repo = Path(repo) if repo else find_repo_root()
    src = _root(base, gid)
    if not (src / GRAPH).is_file():
        _fail(f"no private graph {gid}")
    if new_gid == gid:
        _fail("the public copy is a new private graph: give it another id")
    all_steps = _manifest(src).get("steps") or []
    if not all_steps or all_steps[0].get("step") != "new":
        _fail(f"{gid}: its manifest does not say how it was made, so no copy can be made from it")
    chosen = sorted({int(i) for i in steps or []})
    if not chosen:
        _fail("choose at least one source for the public copy")
    if chosen[0] < 1 or chosen[-1] >= len(all_steps):
        _fail(f"{gid} has steps 1 to {len(all_steps) - 1}")
    head = load_doc(src / GRAPH).get("graph") or {}
    st = head.get("stewardship") or {}
    project, contributor = st.get("project"), (st.get("contributed_by") or [None])[0]
    if not project or not contributor:
        _fail(f"{gid}: its header names no project or contributing lab, which the copy keeps")
    new(base, new_gid, project, contributor, "public", title or f"{head.get('title') or gid} (public)", repo=repo)
    dst = _root(base, new_gid)
    try:
        for i in chosen:
            s = all_steps[i]
            rel = s.get("file")
            if not rel or not (src / rel).is_file():
                _fail(f"step {i} ({s.get('step')}) names no file the private graph holds")
            # the files the step reads: the source file, and for a paper or a bundle its folder (its rights.yaml)
            folder = Path(rel).parent if s.get("step") == "graph" and Path(rel).parent != Path(SOURCES) else None
            for p in ([src / folder] if folder else [src / rel]):
                to = dst / p.relative_to(src)
                to.parent.mkdir(parents=True, exist_ok=True)
                shutil.copytree(p, to, dirs_exist_ok=True) if p.is_dir() else shutil.copy2(p, to)
            if s.get("step") == "graph" and s.get("publication"):
                paper = load_doc(dst / rel)
                own = (paper.get("graph") or {}).get("stewardship")
                if own and pgraph.stewardship_of(own) == pgraph.stewardship_of(st):
                    paper["graph"]["stewardship"] = (load_doc(dst / GRAPH).get("graph") or {}).get("stewardship")
                    write_canonical(dst / rel, paper)
            if s.get("step") == "table":
                res = table(base, new_gid, rel, (s.get("read") or {}).get("options") or {}, write=True, repo=repo)
                ok = res.get("status") == "added"
            elif s.get("step") == "graph":
                extra = {k: v for k, v in s.items() if k in ("publication", "bundle", "rights")}
                res = graph(base, new_gid, rel, write=True, repo=repo, step=extra)
                ok = res.get("status") in ("merged", "unchanged")
            else:
                _fail(f"step {i} is a {s.get('step')!r} step, which a copy cannot repeat")
            if not ok:
                _fail(f"{rel} did not go into the public copy: {res.get('status')}"
                      + (f" ({'; '.join(map(str, res.get('problems') or []))})" if res.get("problems") else ""))
    except ScaleError as exc:
        shutil.rmtree(dst, ignore_errors=True)       # nothing of a copy that failed stays
        raise ScaleError(f"no public copy was made: {exc}") from None
    doc = load_doc(dst / GRAPH)
    seen = pgraph.filter_for(doc, [], date.today().isoformat())
    restricted = (len(doc["nodes"]) + len(doc["links"])) - (len(seen["nodes"]) + len(seen["links"]))
    return {"id": new_gid, "from": gid, "steps": chosen, "title": (doc.get("graph") or {}).get("title"),
            "nodes": len(doc["nodes"]), "links": len(doc["links"]), "restricted": restricted,
            "manifest": _manifest(dst)}


def sources_of(base: str | Path, gid: str) -> list[dict]:
    """The publications (Source records) the private graph holds, which a table may be linked to (--from-source)."""
    doc = load_doc(_root(base, gid) / GRAPH)
    return [{"id": n["id"], "title": (n.get("props") or {}).get("title") or (n.get("props") or {}).get("name") or n["id"]}
            for n in doc["nodes"] if n.get("label") == "Source"]


def files(base: str | Path, gid: str) -> dict:
    """Every file of the private graph's folder, relative path -> base64 bytes (the working copy, the download)."""
    root = _root(base, gid)
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file() and not p.name.startswith("."):
            out[p.relative_to(root).as_posix()] = base64.b64encode(p.read_bytes()).decode("ascii")
    return out


def restore(base: str | Path, gid: str, contents: dict) -> dict:
    """Write a private graph's folder back from :func:`files` (a working copy kept in the browser)."""
    root = _root(base, gid)
    shutil.rmtree(root, ignore_errors=True)
    root.mkdir(parents=True)
    for rel, b64 in contents.items():
        parts = str(rel).split("/")
        if "\\" in rel or ":" in rel or rel.startswith("/") or any(x in ("", ".", "..") for x in parts):
            _fail(f"{rel}: not a path inside the private graph's folder")
        p = (root / rel).resolve()
        if not p.is_relative_to(root.resolve()):
            _fail(f"{rel}: outside the private graph's folder")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(base64.b64decode(b64))
    if not (root / GRAPH).is_file():
        _fail(f"the working copy of {gid} holds no {GRAPH}")
    return {"id": gid, "files": len(contents)}


def verify(base: str | Path, gid: str) -> dict:
    """``scale data verify graph.json`` in the folder: every cited cell checked against its file under sources/."""
    from .datatable import verify as _verify
    root = _root(base, gid)
    return _verify(load_doc(root / GRAPH), files={}, base=root)


__all__ = ["new", "detect", "drop", "stage", "unstage", "table", "graph", "publication", "public_copy", "rename", "sources_of", "files", "restore", "verify", "safe_name"]
