"""Changelog fragments: each pull request writes its entry to a file of its own under ``changelog.d/``.

Every change used to add its entry at the top of ``## Unreleased`` in CHANGELOG.md, so any two open pull requests
conflicted there, and resolving the conflict pushed a commit that dismissed the approval. A fragment is a new file, so
two pull requests never touch the same one. ``scale changelog show`` prints the unreleased entries (the fragments, then
what ``## Unreleased`` already holds); ``scale changelog collect``, a step of preparing a release, moves the fragments
under ``## Unreleased`` and deletes them.

A fragment is Markdown: one or more entries, each a list item (``- **What changed (area; schema change or not).**``
and its text, continued on indented lines), as CHANGELOG.md writes them. Its name is free (the branch is a good one,
``changelog.d/agent-my-change.md``); ``README.md`` in the folder is not a fragment.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

FOLDER = "changelog.d"
CHANGELOG = "CHANGELOG.md"
UNRELEASED = "## Unreleased\n"
_HEADING = re.compile(r"^#{1,6} ", re.M)


def fragments(repo: Path) -> list[Path]:
    """The fragments, newest first: by the time git first saw each (an uncommitted one is newest), then by name."""
    folder = Path(repo) / FOLDER
    if not folder.is_dir():
        return []
    paths = [p for p in folder.glob("*.md") if p.name != "README.md"]
    added = {p: _added(repo, p) for p in paths}
    return sorted(paths, key=lambda p: (-added[p], p.name))


def _added(repo: Path, path: Path) -> int:
    """The commit time at which ``path`` was added, or a time after every commit when it is not committed."""
    r = subprocess.run(["git", "log", "--diff-filter=A", "--format=%ct", "--", str(path.relative_to(repo))],
                       cwd=repo, capture_output=True, text=True)
    times = [int(t) for t in r.stdout.split()] if r.returncode == 0 else []
    return min(times) if times else 1 << 62


def problems(text: str) -> list[str]:
    """What is wrong with a fragment's text: empty, a heading, or a first line that is not a list item."""
    body = text.strip("\n")
    if not body.strip():
        return ["it is empty"]
    out = []
    if _HEADING.search(body):
        out.append("it has a heading (an entry is a list item under ## Unreleased)")
    if not body.startswith("- "):
        out.append("it does not start with a list item (`- **What changed (area; schema change or not).**`)")
    return out


def check(repo: Path) -> list[str]:
    """Every fragment's problems, as ``changelog.d/<name>: <problem>``."""
    return [f"{FOLDER}/{p.name}: {msg}" for p in fragments(repo) for msg in problems(p.read_text(encoding="utf-8"))]


def entries(repo: Path) -> str:
    """The fragments' entries, newest first, as they will stand under ``## Unreleased``."""
    return "".join(p.read_text(encoding="utf-8").strip("\n") + "\n" for p in fragments(repo))


def unreleased(repo: Path) -> str:
    """Every unreleased entry: the fragments', then what ``## Unreleased`` in CHANGELOG.md already holds."""
    text = (Path(repo) / CHANGELOG).read_text(encoding="utf-8")
    start = text.index(UNRELEASED) + len(UNRELEASED)
    nxt = re.search(r"^## ", text[start:], re.M)
    held = text[start:start + nxt.start()] if nxt else text[start:]
    return entries(repo) + held.strip("\n") + ("\n" if held.strip() else "")


def collect(repo: Path, dry_run: bool = False) -> dict:
    """Move every fragment under ``## Unreleased`` in CHANGELOG.md (newest first, above the entries there) and delete
    the fragments. Nothing changes when a fragment has a problem or with ``dry_run``."""
    repo = Path(repo)
    found = fragments(repo)
    bad = check(repo)
    if bad:
        return {"ok": False, "problems": bad, "fragments": [p.name for p in found]}
    path = repo / CHANGELOG
    text = path.read_text(encoding="utf-8")
    if UNRELEASED not in text:
        return {"ok": False, "problems": [f"{CHANGELOG} has no `{UNRELEASED.strip()}` heading"],
                "fragments": [p.name for p in found]}
    if found and not dry_run:
        head, tail = text.split(UNRELEASED, 1)
        rest = tail.lstrip("\n")
        path.write_text(head + UNRELEASED + "\n" + entries(repo) + ("\n" if rest.startswith("## ") else "") + rest,
                        encoding="utf-8")
        for p in found:
            p.unlink()
    return {"ok": True, "problems": [], "fragments": [p.name for p in found], "collected": bool(found) and not dry_run}
