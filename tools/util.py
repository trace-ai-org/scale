"""Small shared helpers: YAML/JSON I/O, digests, repository discovery, text matching."""

from __future__ import annotations

import hashlib
import json
import os
import re
import unicodedata
from pathlib import Path
from typing import Any

import yaml


class ScaleError(Exception):
    """A user-facing error raised by a SCALE tool."""


# ---------------------------------------------------------------- YAML / JSON

class _Dumper(yaml.SafeDumper):
    pass


_AMBIGUOUS = {"y", "Y", "yes", "Yes", "YES", "n", "N", "no", "No", "NO", "on", "On", "ON", "off", "Off", "OFF"}


def _str_presenter(dumper, data):
    # quote YAML 1.1 boolean look-alikes (docs/style.md) and every string of digits (an id such as
    # '000008' must stay a string for any YAML reader: unquoted, 000007 is an octal 7 in YAML 1.1 and 000008 the
    # number 8 in YAML 1.2); literal block for multi-line text
    style = "|" if "\n" in data else ("'" if data in _AMBIGUOUS or (data.isascii() and data.isdigit()) else None)
    return dumper.represent_scalar("tag:yaml.org,2002:str", data, style=style)


_Dumper.add_representer(str, _str_presenter)


def load_yaml(path: str | os.PathLike) -> Any:
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def dump_yaml(data: Any) -> str:
    return yaml.dump(data, Dumper=_Dumper, sort_keys=False, allow_unicode=True, width=100)


def write_yaml(path: str | os.PathLike, data: Any) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(dump_yaml(data), encoding="utf-8")


def load_doc(path: str | os.PathLike) -> Any:
    """A JSON or YAML document; a folder holding a graph kept as parts (``header.json``, or ``parts/header.json`` in
    the older layout) is built (:mod:`scale.graphparts`)."""
    p = Path(path)
    if p.is_dir():
        from .graphparts import build_folder, is_parts_folder
        if is_parts_folder(p):
            return build_folder(p)
    if p.suffix == ".json" or p.suffix == ".jsonld":
        return load_json(p)
    return load_yaml(p)


# A JSON document read with little memory (load_json). json.loads(path.read_text()) holds the file's bytes, its text
# and the parsed objects at once, and the text takes four bytes a character once the file holds one character beyond
# the Basic Multilingual Plane (an emoji, a mathematical letter): a document of a few hundred MB then needs several GB
# at its peak, more than a browser page (Pyodide) holds. Here the file is decoded a few MB at a time and a top-level
# object's arrays (a node-link document's nodes and links) are parsed an element at a time, so the text is never whole;
# the keys and the short strings that recur (ids, labels, statuses, units) are kept once, as json.loads keeps each key
# once. The result equals json.loads's: the same values, in the same order (the tests check it on the public graphs).
LEAN_CHUNK = 4 << 20                 # bytes of the file decoded at a time
_SHARED_MAX = 256                    # strings up to this length are kept once (an id, a label, a unit; not a long quote)
_WS = " \t\n\r"


class _NotLean(ValueError):
    """The file is not a JSON object this reader parses a piece at a time: json.loads reads it (and says what is wrong)."""


def load_json(path: str | os.PathLike, chunk: int = LEAN_CHUNK) -> Any:
    """The JSON value in ``path``, as ``json.loads(Path(path).read_text(encoding="utf-8"))`` gives it, read with far less
    memory: never the file's whole text, each recurring key and short string held once. A file that does not parse here
    (not an object, not valid JSON, not UTF-8) is read by json.loads, which returns it or raises its own error."""
    try:
        return _load_json_lean(path, chunk)
    except (ValueError, IndexError, RecursionError):
        return json.loads(Path(path).read_text(encoding="utf-8"))


def _load_json_lean(path: str | os.PathLike, chunk: int) -> Any:
    import codecs
    shared: dict[str, str] = {}
    keep = shared.setdefault

    def share(o: Any) -> Any:        # a parsed value, its keys and short strings the ones already kept
        t = type(o)
        if t is dict:
            return {keep(k, k): (share(v) if type(v) in (dict, list) else
                                 keep(v, v) if type(v) is str and len(v) <= _SHARED_MAX else v) for k, v in o.items()}
        if t is list:
            for i, v in enumerate(o):
                if type(v) in (dict, list):
                    o[i] = share(v)
                elif type(v) is str and len(v) <= _SHARED_MAX:
                    o[i] = keep(v, v)
            return o
        return keep(o, o) if t is str and len(o) <= _SHARED_MAX else o

    raw = json.JSONDecoder().raw_decode
    utf8 = codecs.getincrementaldecoder("utf-8")()
    buf, pos, eof = "", 0, False
    with open(path, "rb") as fh:

        def more(size: int = chunk) -> None:     # the next piece of the file, after what is left unparsed
            nonlocal buf, pos, eof
            if eof:
                raise _NotLean("the file ends early")
            b = fh.read(size)
            eof = not b
            buf = buf[pos:] + utf8.decode(b, final=eof)
            pos = 0

        def char() -> str:           # the next character that is not white space (not consumed)
            nonlocal pos
            while True:
                n = len(buf)
                while pos < n and buf[pos] in _WS:
                    pos += 1
                if pos < n:
                    return buf[pos]
                more()

        def take(expected: str) -> str:
            nonlocal pos
            c = char()
            if c not in expected:
                raise _NotLean(f"expected one of {expected!r}")
            pos += 1
            return c

        def value() -> Any:          # one JSON value, read on into the file until it is whole
            nonlocal pos
            char()
            while True:
                try:
                    v, end = raw(buf, pos)
                    if end < len(buf) or eof:       # a number at the end of a piece may go on in the next
                        pos = end
                        return v
                except json.JSONDecodeError:
                    if eof:
                        raise
                more(max(chunk, len(buf) - pos))  # a long value: twice as much each time, not a piece more

        if char() != "{":
            raise _NotLean("not a JSON object")
        pos += 1
        out: dict[str, Any] = {}
        if char() == "}":
            pos += 1
        else:
            while True:
                if char() != '"':
                    raise _NotLean("expected a key")
                k = value()
                take(":")
                if char() == "[":                   # an array: an element at a time
                    pos += 1
                    v: Any = []
                    if char() == "]":
                        pos += 1
                    else:
                        while True:
                            v.append(share(value()))
                            if take(",]") == "]":
                                break
                else:
                    v = share(value())
                out[keep(k, k)] = v
                if take(",}") == "}":
                    break
        while True:                                 # nothing but white space after the object
            if buf[pos:].strip(_WS):
                raise _NotLean("text after the object")
            if eof:
                return out
            pos = len(buf)
            more()


def write_json(path: str | os.PathLike, data: Any) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


# Canonical JSON for machine-written documents (records, bundles, patches, gaps, logs):
# a fixed key order (identity first, then alphabetical), 2-space indent, UTF-8, trailing newline.
# Canonical output makes diffs and digests stable regardless of which tool or agent wrote the file.
KEY_ORDER = ["scale_graph", "id", "type", "predicate", "subject", "object", "label", "name", "kind", "status",
             "prefixes", "conforms_to", "collection", "curation", "nodes", "links"]


def canonical(obj: Any) -> Any:
    if isinstance(obj, dict):
        rank = {k: i for i, k in enumerate(KEY_ORDER)}
        keys = sorted(obj, key=lambda k: (rank.get(k, len(rank)), k))
        return {k: canonical(obj[k]) for k in keys}
    if isinstance(obj, list):
        return [canonical(x) for x in obj]
    return obj


def dump_canonical(data: Any) -> str:
    return json.dumps(canonical(data), indent=2, ensure_ascii=False) + "\n"


def write_canonical(path: str | os.PathLike, data: Any) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(dump_canonical(data), encoding="utf-8")


DOC_GLOBS = ("*.json", "*.yaml", "*.yml")


def list_docs(directory: str | os.PathLike, pattern: str = "*") -> list[Path]:
    """Documents in a directory (JSON or YAML), sorted by name."""
    d = Path(directory)
    out: set[Path] = set()
    for g in DOC_GLOBS:
        out |= set(d.glob(pattern + g[1:] if pattern != "*" else g))
    return sorted(out)


def to_json(data: Any) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False)


# ---------------------------------------------------------------- digests

def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str | os.PathLike) -> str:
    return sha256_bytes(Path(path).read_bytes())


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def digest_tree(root: str | os.PathLike, exclude: tuple[str, ...] = ()) -> dict[str, str]:
    """sha256 of every file under root, keyed by POSIX relative path (sorted)."""
    root = Path(root)
    out: dict[str, str] = {}
    for p in sorted(root.rglob("*")):
        if p.is_file() and not any(part.startswith(".") or part == "__pycache__" for part in p.relative_to(root).parts):
            rel = p.relative_to(root).as_posix()
            if rel in exclude:
                continue
            out[rel] = sha256_file(p)
    return out


# ---------------------------------------------------------------- repository discovery

def find_repo_root(start: str | os.PathLike | None = None) -> Path:
    """Locate a SCALE repository checkout (contains scale-release.yaml and releases/)."""
    env = os.environ.get("SCALE_REPO")
    if env:
        p = Path(env).resolve()
        if (p / "scale-release.yaml").exists():
            return p
        raise ScaleError(f"SCALE_REPO={env} is not a SCALE repository (no scale-release.yaml)")
    candidates = [Path(start or os.getcwd()).resolve()]
    # also the checkout this package was imported from (editable installs)
    candidates.append(Path(__file__).resolve().parents[1])
    for c in candidates:
        for p in [c, *c.parents]:
            if (p / "scale-release.yaml").exists() and (p / "releases").is_dir():
                return p
    # installed wheel: releases, skills and the synthetic examples are bundled as package data (see setup.py)
    bundled = Path(__file__).resolve().parent / "_data"
    if (bundled / "scale-release.yaml").exists():
        return bundled
    raise ScaleError("Could not find SCALE data. Reinstall the package, run inside a checkout, pass --repo, or set SCALE_REPO.")


# ---------------------------------------------------------------- text matching

_DASHES = dict.fromkeys(map(ord, "‐‑‒–—―−‒﹣－"), "-")


def normalize_for_match(text: str) -> str:
    """Normalize text for verbatim-evidence matching.

    PDF/HTML text extraction splits tokens ("NH 3", "h −1") and varies dashes,
    so matching ignores whitespace, case, compatibility forms and dash variants.
    HTML entities must already be unescaped by the caller (see docs/curation.md).
    Quote digests of released records depend on it: do not change it.
    """
    t = unicodedata.normalize("NFKC", text).translate(_DASHES)
    t = re.sub(r"\s+", "", t)
    return t.lower()


def match_text(text: str) -> str:
    """Normalization for scale-catal quote checks: as normalize_for_match, and hyphens ignored too,
    since page texts break words at line ends ("hydrox-\nides") and a quote may or may not keep the break."""
    return normalize_for_match(text.replace("\u00ad", "")).replace("-", "")      # soft hyphens too
