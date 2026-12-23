"""The repository's intake of a graph contributed by pull request, run by ``.github/workflows/commons-intake.yml``.

The graph explorer's *Contribute* (with no web service running) downloads the reader's graph, its quotes withheld
unless Crossref records its source in the public domain or under CC BY (``commons.contribution``), and
opens GitHub's upload page for ``graphs/catal-commons/incoming/``; signed in with GitHub, it commits one file per source
of the reader's graph to a branch of their fork and opens GitHub's pull request page. Either way GitHub opens the pull
request under the reader's own login, which is their credit. This intake then, for that pull request:

1. reads its files as data (never running anything from it), every page of them: only
   ``graphs/catal-commons/incoming/<name>.json``, each a scale-catal graph of one source, at most ``MAX_BYTES``
   (GitHub's limit for one file), as many as the contribution holds;
2. folds them into catal-commons one after the other in one working copy of the commons with ``scale graph
   contribute`` (``commons.contribute``, each result written before the next is folded, ``commons.write``), crediting
   the pull request's author: so a shared record (a species, a reaction) an earlier source added is matched by the later
   ones and its evidence grows, instead of being added again. Each source's licence is read from the Crossref record
   of its DOI (``crossref``, the intake's one request outside GitHub; only the DOI is sent): a source of the public
   domain or under CC BY for its published text keeps its quotes (``commons.licence_check``); any other, one without a
   DOI, or one Crossref does not answer for is taken as in copyright (``RIGHTS``), so no quote is kept, whatever
   licence the graph states. The commons must build and validate with it; a source the commons holds (on main, or from an
   earlier file of the same pull request), or that an open contribution proposes, is said and not added again; one
   that does not fold is said with the reason, and the others still fold;
3. opens ONE fold pull request with every source it folded (a ``contrib/<slug>`` branch for one source,
   ``contrib/pr-<number>`` for several; with the token of the intake's GitHub App, ``COMMONS_APP_TOKEN``, so the App is its
   author, any reviewer may approve it and the checks run on it; its commit names the contributor as co-author), for a
   person to review, and closes the contributor's pull request with a comment that links it and says, source by
   source, what was added, what was held already and what was not folded and why. It never merges.

Without the App's token it only comments what folding would add. ``python -m scaleweb.intake --pr N --repo O/R``.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import shutil
import sys
import tempfile
import urllib.parse
from pathlib import Path
from typing import Callable

from scale import commons
from scale.util import ScaleError, find_repo_root

from .github import BRANCH_PREFIX, RAW, Repo, http

COMMONS = "graphs/catal-commons"
INCOMING = re.compile(rf"{COMMONS}/incoming/[A-Za-z0-9][A-Za-z0-9._ ()-]{{0,150}}\.json")
MAX_BYTES = 100 * 2**20                            # GitHub refuses a file larger than 100 MiB
# A graph contributed by pull request whose source's licence Crossref does not record as public domain or CC BY (or
# that names no DOI): it is taken as in copyright.
RIGHTS = {"class": "in_copyright", "licence": "not verified",
          "basis": "contributed by pull request from a reader's own curation; the source's licence was not verified, so "
                   "it is taken as in copyright"}


def crossref(doi: str) -> str:
    """Crossref's record of a DOI, as text: the one request the intake sends outside GitHub, the DOI alone."""
    from scale import curate
    return curate.fetch(curate.CROSSREF + urllib.parse.quote(doi), {"Accept": "application/json"}).decode("utf-8")


def _credit(user: dict) -> str:
    """The commit trailer that credits the contributor on GitHub (governance/credit-and-authorship.md), in the no-reply
    form, which shows no address; none for a bot or when GitHub gives no id."""
    if not user.get("id") or user.get("type") == "Bot":
        return ""
    return f"\n\nCo-authored-by: {user['login']} <{user['id']}+{user['login']}@users.noreply.github.com>"


def _comment(repo: Repo, pr: int, body: str) -> None:
    repo._api("POST", f"/issues/{pr}/comments", {"body": body})


def _graphs(repo: Repo, pr: dict, request: Callable) -> tuple[list[tuple[str, dict]], list[str]]:
    """The pull request's contributed graphs, read as data, and what is wrong with its files."""
    files = repo.pull_files(pr["number"])
    head = pr["head"]
    out, problems = [], []
    for f in files:
        path = f["filename"]
        if not INCOMING.fullmatch(path) or f["status"] not in ("added", "modified", "renamed"):
            problems.append(f"`{path}`: a contribution adds graphs only, as `{COMMONS}/incoming/<name>.json`")
            continue
        url = f"{RAW}/{head['repo']['full_name']}/{head['sha']}/{urllib.parse.quote(path)}"
        text = request("GET", url, repo.token, None, raw=True)
        if len(text.encode("utf-8")) > MAX_BYTES:
            problems.append(f"`{path}`: larger than {MAX_BYTES // 2**20} MiB, GitHub's limit for one file")
            continue
        try:
            doc = json.loads(text)
        except ValueError as e:
            problems.append(f"`{path}`: not JSON ({e})")
            continue
        if not isinstance(doc, dict) or (doc.get("graph") or {}).get("schema") != "scale-catal" \
                or len(commons.sources_of(doc)) != 1:
            problems.append(f"`{path}`: not a scale-catal graph of one source")
            continue
        out.append((path, doc))
    if not out and not problems:
        problems.append("no graph found")
    return out, problems


BODY_CHARS = 60000                                 # GitHub keeps a pull request's description up to 65536 characters


def _line(text: object) -> str:
    """A contributor's title as one line for the fold's title, which its commit message opens with: a line break could
    forge a trailer (a co-author) there, and GitHub's marks for skipping the checks would skip them."""
    return re.sub(r"\[(skip ci|ci skip|no ci|skip actions|actions skip)\]", r"(\1)", " ".join(str(text).split()), flags=re.I)


def _name(doc: dict, slug: str) -> str:
    src = next(n for n in doc["nodes"] if n.get("label") == "Source").get("props") or {}
    return src.get("title") or (doc.get("graph") or {}).get("title") or slug


def _quotes_text(folded: list[tuple[str, dict, dict]], withheld: int) -> str:
    """The fold pull request's word on quotes: those kept, under the licence Crossref records for the source, and
    those withheld, the source taken as in copyright."""
    open_ = [r for _, _, r in folded if (r.get("licence") or {}).get("rights")]
    rest = len(folded) - len(open_)
    out = "**Quotes.** "
    if open_:
        kept = sum(r["quotes"]["kept"] for r in open_)
        out += (f"Crossref records {'the source' if len(folded) == 1 else f'{len(open_)} of the sources'} in the public "
                f"domain or under CC BY for the published text (`rights.yaml` gives the licence and its basis; check it on "
                f"the article), so {kept} quotes are kept. ")
    if rest:
        out += (f"{'For the other' if open_ else 'For the'} source{'s' if rest > 1 else ''}, Crossref records no "
                "public-domain or CC BY licence of the published text (or the source names no DOI, or Crossref did not "
                f"answer), so {'each is' if rest > 1 else 'it is'} taken as in copyright: "
                f"{withheld} quotes are withheld as sha256 and length{'' if open_ else ', none kept'} (a source in the "
                "public domain or under an open licence can have its quotes restored by a person who records its "
                "rights: `scale evidence rehydrate`).")
    return out.rstrip()


def _fold_text(author: str, pr: int, folded: list[tuple[str, dict, dict]], skipped: list[str]) -> tuple[str, str]:
    """The fold pull request's title and description: what it adds in all and source by source, who contributed it,
    what was not folded, and what the reviewer checks."""
    if len(folded) == 1:
        doc, res = folded[0][1], folded[0][2]
        name = _line((doc.get("graph") or {}).get("title") or _name(doc, res["slug"]))     # the concise title the page gave
        title = f"catal-commons: add {name[:70]}{'…' if len(name) > 70 else ''}"
    else:
        name = _line((folded[0][1].get("graph") or {}).get("title") or "")
        title = f"catal-commons: add {len(folded)} sources" + (f" ({name[:50]}{'…' if len(name) > 50 else ''})" if name else "")
    total = {k: sum(r["records"][k] for _, _, r in folded) for k in ("triples", "nodes", "links")}
    shared_added = sum(len(r["shared_added"]) for _, _, r in folded)
    shared_ev = len({i for _, _, r in folded for i in r["shared_with_new_evidence"]})
    withheld = sum(r["quotes"]["withheld"] for _, _, r in folded)
    rep_records = sum(len(r["repeats"]["records"]) for _, _, r in folded)
    rep_links = sum(r["repeats"]["links"] for _, _, r in folded)
    rep_values = sum(r["repeats"]["values"] for _, _, r in folded)
    conflicts = sum(len(r["conflicts"]) for _, _, r in folded)
    parts = ", ".join(f"`sources/{r['slug']}.json`" for _, _, r in folded) if len(folded) == 1 else \
        "one file each under `sources/`"
    head = [
        f"**What it adds.** {len(folded)} source{'s' if len(folded) > 1 else ''} to `{COMMONS}`: {total['triples']} "
        f"triples ({total['nodes']} records and {total['links']} links) in {parts}, {shared_added} new shared records "
        f"and {shared_ev} shared records with new evidence, {'each' if len(folded) > 1 else 'the'} source's entry in "
        f"`rights.yaml`, and the contribution{'s' if len(folded) > 1 else ''} in `contributors.yaml` (the leaderboard).",
        "",
        f"**Who.** Contributed by @{author} in #{pr}, from their own curation. Check its values against the sources.",
        "",
        _quotes_text(folded, withheld),
        "",
        f"**Repeats discarded.** {rep_records} shared records, {rep_links} links and {rep_values} values catal-commons "
        "holds already" + (" (or an earlier source of this contribution added)" if len(folded) > 1 else "") + "."
        + (f" **{conflicts} values differ from the held records**, left out for the reviewer." if conflicts else ""),
        "",
        "**Checked.** " + ("Each source was folded after the one before it, so shared records are matched across them; "
                           if len(folded) > 1 else "")
        + "the source" + ("s are" if len(folded) > 1 else " is") + " not in catal-commons on main (by DOI, identifier, "
        "text digest, or title and year) nor in an open contribution; the commons builds and validates with "
        + ("them" if len(folded) > 1 else "it") + " (`scale graph contribute`).",
    ]
    # by the id the commons gives it: the contributed one is the contributor's text
    unknown = [r["source"] for _, doc, r in folded if commons.unidentified(doc)]
    if unknown:                                     # a source find() could not match if it came again
        head += ["", (f"**Not recognizable if contributed again.** {', '.join(f'`{i}`' for i in unknown)}: no DOI, "
                      "identifier or file digest, and no title with a year beyond the file's name, so catal-commons cannot "
                      "tell this source from a new one. Before merging, add its `doi` (and `title`, `year`) to the Source "
                      "record.")]
    rows = [f"- `{r['source']}`: {r['records']['nodes']} records, {r['records']['links']} links, "
            f"{len(r['shared_added'])} new shared records" for _, _, r in folded] if len(folded) > 1 else []
    tail = ([""] + ["**Not folded.**"] + skipped if skipped else []) + [
        "", f"Closes #{pr}. Opened by the commons intake (`service/scaleweb/intake.py`); a person reviews and merges it."]
    body = "\n".join(head + ([""] + ["**Sources.**"] + rows if rows else []) + tail)
    while len(body) > BODY_CHARS and rows:          # GitHub's limit: the list is cut, the commit holds every file
        rows = rows[:len(rows) // 2]
        body = "\n".join(head + ["", "**Sources.**"] + rows
                         + [f"- and {len(folded) - len(rows)} more (the commit lists every file)"] + tail)
    return title, body


def intake(pr_number: int, repo_name: str, read_token: str, bot_token: str = "", repo_root: Path | None = None,
           request: Callable = http, today: str | None = None, registry: Callable[[str], str] | None = None) -> dict:
    """Fold the graphs a pull request contributes into catal-commons, all in one fold pull request (module
    docstring); returns what was done: ``{state, opened, lines, sources: [{file, outcome, ...}]}``. ``registry`` asks
    Crossref for a DOI (``crossref``); without it no licence is read, and every source is taken as in copyright."""
    repo_root = Path(repo_root) if repo_root else find_repo_root()
    today = today or datetime.date.today().isoformat()
    reader = Repo(repo_name, read_token, COMMONS, request)
    writer = Repo(repo_name, bot_token or read_token, COMMONS, request)
    pr = reader._api("GET", f"/pulls/{pr_number}")
    author = pr["user"]["login"]
    graphs, problems = _graphs(reader, pr, request)
    if problems:
        _comment(writer, pr_number, "**Not folded into catal-commons.**\n\n" + "\n".join(f"- {p}" for p in problems)
                 + "\n\nContribute from the graph explorer (its *Contribute* button prepares the file), or see "
                 f"`{COMMONS}/incoming/README.md`.")
        return {"state": "refused", "problems": problems}
    d = Path(tempfile.mkdtemp(prefix="scale-intake-"))
    lines, opened, report, folded, files, skipped = [], [], [], [], {}, []
    try:
        base_sha = reader.fetch_folder(d)
        proposed = reader.open_contributions()
        mine: dict[str, str] = {}                    # a part this contribution added: its file -> the incoming file
        for path, doc in graphs:
            licence = commons.licence_check(commons.sources_of(doc)[0], registry, today)
            try:
                res = commons.contribute(doc, d, licence["rights"] or {**RIGHTS, "basis": f"{RIGHTS['basis']} ({licence['why']})"}, repo_root, contributor=author,
                                         on=today)
            except ScaleError as e:
                lines.append(f"- `{path}`: not folded: {e}")
                skipped.append(lines[-1])
                report.append({"file": path, "outcome": "not_folded", "reason": str(e)})
                continue
            if res.get("already"):
                earlier = [mine[h["file"]] for h in res["already"] if h["file"] in mine]
                lines.append(f"- `{path}`: " + (f"the same source as `{earlier[0]}` of this pull request." if earlier else
                             "catal-commons holds this source already (" + ", ".join(
                                 f"`{h['file']}`, the same {', '.join(h['by'])}" for h in res["already"]) + ")."))
                report.append({"file": path, "outcome": "already", "held": [h["file"] for h in res["already"]]})
                continue
            hit = next((p for p in proposed if commons.find(doc, {"sources": p["sources"]})), None)
            if hit:
                lines.append(f"- `{path}`: proposed already in #{hit['number']}.")
                report.append({"file": path, "outcome": "proposed", "pull_request": hit["number"]})
                continue
            commons.write(res, d)                    # the next source is folded into the commons with this one in it
            files.update(res["files"])               # shared.json, rights.yaml, contributors.yaml: the latest holds all
            mine[next(f for f in res["files"] if f.endswith(f"sources/{res['slug']}.json"))] = path
            res["licence"] = licence                 # what Crossref said, for the fold pull request
            folded.append((path, doc, res))
            report.append({"file": path, "outcome": "added", "source": res["source"], "slug": res["slug"],
                           "records": res["records"], "shared_added": len(res["shared_added"]),
                           "shared_with_new_evidence": len(res["shared_with_new_evidence"]),
                           "repeats": {"records": len(res["repeats"]["records"]), "links": res["repeats"]["links"],
                                       "values": res["repeats"]["values"]},
                           "conflicts": len(res["conflicts"]), "class": res["class"],
                           "quotes_kept": res["quotes"]["kept"], "quotes_withheld": res["quotes"]["withheld"]})
            lines.append(f"- `{path}`: " + ("would add" if not bot_token else "adds")
                         + f" `{res['source']}`, {res['records']['triples']} triples ({res['records']['nodes']} records, "
                         f"{res['records']['links']} links), crediting @{author}; "
                         + (f"its {res['quotes']['kept']} quotes kept: {licence['why']}." if licence["rights"]
                            else f"its quotes withheld: {licence['why']}."))
        if folded and bot_token:
            title, body = _fold_text(author, pr_number, folded, skipped)
            branch = f"{BRANCH_PREFIX}{folded[0][2]['slug']}" if len(folded) == 1 else f"{BRANCH_PREFIX}pr-{pr_number}"
            try:
                opened.append(writer.open_pull_request(base_sha, branch, files, title, body,
                                                       f"{title}\n\nContributed by @{author} in #{pr_number}."
                                                       + _credit(pr["user"])))
            except FileExistsError as e:
                lines.append(f"- {e}")
    finally:
        shutil.rmtree(d, ignore_errors=True)
    if folded and not bot_token:
        lines.append(f"\nOne fold pull request would carry the {len(folded)} source{'s' if len(folded) > 1 else ''} "
                     "above; it opens once the commons intake's GitHub App is set up.")
    if opened:
        lines.append(f"\nThe {'source' if len(folded) == 1 else f'{len(folded)} sources'} added above "
                     f"{'is' if len(folded) == 1 else 'are'} folded into #{opened[0]['number']}, credited to @{author}.")
    head = "**Thank you.** " if opened else "**catal-commons intake.** "
    _comment(writer, pr_number, head + _cut("\n".join(lines)) + (
        "\n\nThis pull request closes: the fold pull request carries the contribution, for a person to review."
        if opened else ""))
    if opened:
        writer._api("PATCH", f"/pulls/{pr_number}", {"state": "closed"})
    return {"state": "folded" if opened else "commented", "opened": opened, "lines": lines, "sources": report}


def _cut(text: str) -> str:
    """A comment within GitHub's limit (the per-source lines cut at the end, which the intake's log keeps whole)."""
    return text if len(text) <= BODY_CHARS else text[:BODY_CHARS].rsplit("\n", 1)[0] + "\n- … (cut: GitHub's limit)"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--pr", type=int, required=True)
    ap.add_argument("--repo", required=True)
    a = ap.parse_args(argv)
    res = intake(a.pr, a.repo, os.environ["GITHUB_TOKEN"], os.environ.get("COMMONS_APP_TOKEN", ""), registry=crossref)
    print(json.dumps(res, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
