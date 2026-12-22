"""Private copies of papers: the mailbox (service/source-mailbox/worker.js) and the explorer's question (site/privatecopy.js)
under Node with GitHub, Crossref and the bucket stood in for, and the collector (scaleweb/mailbox.py) offline."""

import csv
import hashlib
import json
import re
import shutil
import subprocess
import sys
import urllib.error

import pytest

from conftest import REPO

sys.path.insert(0, str(REPO / "service"))
from scaleweb import mailbox  # noqa: E402
from scaleweb.archive import Archive  # noqa: E402

node = pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
KEY = "k" * 40
DOI = "10.1234/open.1"
TITLE = "Copper as the active phase of methanol synthesis"

WORKER = r"""
const { default: worker } = await import(process.argv[2]);
const store = new Map();
const BUCKET = {
  put: async (k, v) => void store.set(k, typeof v === "string" ? v : Buffer.from(v)),
  get: async (k) => (store.has(k) ? { body: store.get(k) } : null),
  delete: async (ks) => void [ks].flat().forEach((k) => store.delete(k)),
  list: async ({ prefix }) => ({ objects: [...store.keys()].filter((k) => k.startsWith(prefix)).map((key) => ({ key })), truncated: false }),
};
const env = { BUCKET, MAILBOX_KEY: "k".repeat(40), ALLOWED_ORIGINS: "https://trace-ai-org.github.io" };
globalThis.fetch = async (url, init) => {
  if (url === "https://api.github.com/user") return new Response(JSON.stringify({ login: "Ada" }), { status: init.headers.Authorization === "Bearer good" ? 200 : 401 });
  const open = decodeURIComponent(url).endsWith("10.1234/open.1");
  return new Response(JSON.stringify({ message: { license: open ? [{ URL: "https://creativecommons.org/licenses/by/4.0/", "content-version": "vor", start: { "date-parts": [[2020, 1, 1]] } }] : [] } }));
};
const PDF = "%PDF-1.7 a paper", META = { doi: "10.1234/open.1", title: "T", year: 2020, authors: ["A. Curie"], agreed: true, agreed_to: "yes", secret: "x" };
const post = async (meta, { token = "good", origin = "https://trace-ai-org.github.io", pdf = PDF, e = env } = {}) => {
  const form = new FormData();
  form.set("pdf", new Blob([pdf]), "paper.pdf"); form.set("text", "[page 1]\nT"); form.set("meta", JSON.stringify({ ...META, ...meta }));
  return (await worker.fetch(new Request("https://m.example/papers", { method: "POST", body: form, headers: { origin, authorization: `Bearer ${token}` } }), e)).status;
};
const ask = (method, path, key) => worker.fetch(new Request("https://m.example" + path, { method, headers: key ? { authorization: `Bearer ${key}` } : {} }), env);
const out = {};
out.refused = { origin: await post({}, { origin: "https://evil.example" }), token: await post({}, { token: "bad" }), unagreed: await post({ agreed: false }),
  closed: await post({ doi: "10.1234/closed" }), no_doi: await post({ doi: "" }), not_pdf: await post({}, { pdf: "<html>" }) };
out.nothing_stored = store.size === 0;
out.taken = await post({});
out.any = await post({ doi: "10.1234/closed" }, { pdf: PDF + "2", e: { ...env, ACCEPT: "any" } });
const { papers } = await (await ask("GET", "/papers", env.MAILBOX_KEY)).json();
out.papers = papers.length;
out.without_key = [(await ask("GET", "/papers")).status, (await ask("GET", "/papers", "wrong")).status, (await ask("GET", `/papers/${papers[0]}/paper.pdf`)).status, (await ask("DELETE", `/papers/${papers[0]}`)).status];
out.short_key = (await worker.fetch(new Request("https://m.example/papers", { headers: { authorization: "Bearer short" } }), { ...env, MAILBOX_KEY: "short" })).status;
out.no_key_set = (await worker.fetch(new Request("https://m.example/papers", { headers: { authorization: "Bearer " } }), { ...env, MAILBOX_KEY: "" })).status;
out.pdf = await (await ask("GET", `/papers/${papers[0]}/paper.pdf`, env.MAILBOX_KEY)).text();
out.meta = await (await ask("GET", `/papers/${papers[0]}/meta.json`, env.MAILBOX_KEY)).json();
out.elsewhere = (await ask("GET", "/papers/../x", env.MAILBOX_KEY)).status;
for (const p of papers) await ask("DELETE", `/papers/${p}`, env.MAILBOX_KEY);
out.emptied = store.size === 0;
console.log(JSON.stringify(out));
"""

PAGE = r"""
const A = await import(process.argv[2]);
const DOI = "10.1234/open.1", record = (u, start = [2020]) => JSON.stringify({ message: { author: [{ given: "Marie", family: "Curie" }], license: [{ URL: u, "content-version": "vor", start: { "date-parts": [start] } }] } });
const doc = { nodes: [{ id: "x:source/a", label: "Source", props: { title: "Copper as the active phase of methanol synthesis", doi: DOI, year: 2020, kind: "article", text_sha256: "ab" } },
  { id: "x:source/b", label: "Source", props: { name: "a table", kind: "dataset" } }, { id: "x:c", label: "Catalyst", props: {} }] };
const [p] = A.papersOf(doc, { [DOI]: record("https://creativecommons.org/licenses/by/4.0/") });
console.log(JSON.stringify({ n: A.papersOf(doc).length, p, closed: A.papersOf(doc, { [DOI]: record("https://publisher.example/tdm") })[0].open,
  embargoed: A.papersOf(doc, { [DOI]: record("https://creativecommons.org/licenses/by/4.0/", [2999]) })[0].open,
  is: [A.isPaper(p, "ab", ""), A.isPaper(p, "cd", "[page 1]\nhttps://doi.org/10.1234/OPEN.1 "), A.isPaper(p, "cd", "Copper as the ac-\ntive phase of methanol synthesis"),
    A.isPaper(p, "cd", "10.1234/open.12"), A.isPaper(p, "cd", "another paper"), A.isPaper(p, "cd", "[page 1]\nother\n[page 4]\n10.1234/open.1")] }));
"""


def _node(tmp_path, script, module):
    f = tmp_path / "run.mjs"
    f.write_text(script, encoding="utf-8")
    res = subprocess.run(["node", str(f), (REPO / module).as_uri()], capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, res.stderr
    return json.loads(res.stdout)


@node
def test_the_mailbox_takes_only_an_agreed_open_paper_and_gives_it_only_to_the_key(tmp_path):
    shutil.copy(REPO / "service/source-mailbox/worker.js", tmp_path / "worker.mjs")
    out = _node(tmp_path, WORKER, tmp_path / "worker.mjs")
    assert out["refused"] == {"origin": 403, "token": 401, "unagreed": 403, "closed": 403, "no_doi": 403, "not_pdf": 415}
    assert out["nothing_stored"] and out["taken"] == 201 and out["any"] == 201 and out["papers"] == 2
    assert out["without_key"] == [401] * 4 and out["short_key"] == 401 and out["no_key_set"] == 401 and out["elsewhere"] == 404
    m = out["meta"]
    assert m["github"] == "ada" and m["authors"] == ["A. Curie"] and m["agreed_to"] == "yes" and "secret" not in m
    assert m["pdf_sha256"] == hashlib.sha256(out["pdf"].encode()).hexdigest() and out["emptied"]


@node
def test_the_page_offers_a_copy_of_open_papers_only_and_knows_the_paper_by_its_first_pages(tmp_path):
    shutil.copy(REPO / "site/privatecopy.js", tmp_path / "privatecopy.mjs")
    out = _node(tmp_path, PAGE, tmp_path / "privatecopy.mjs")
    assert out["n"] == 1 and out["p"]["open"] and not out["closed"] and not out["embargoed"]
    assert out["p"]["authors"] == ["Marie Curie"] and out["p"]["year"] == 2020 and out["p"]["doi"] == DOI
    assert out["is"] == [True, True, True, False, False, False]


def test_the_page_names_one_https_mailbox_and_its_box_is_plain_and_easy_to_untick():
    urls = re.findall(r'^window\.SCALE_MAILBOX_URL = "(.*)";$', (REPO / "site/config.js").read_text(), re.M)
    assert len(urls) == 1 and re.fullmatch(r"https://[a-z0-9.-]+", urls[0])
    page = (REPO / "site/index.html").read_text()
    # ticked, plainly said and easy to untick; a missing PDF never holds the contribution up
    copy = (REPO / "site/privatecopy.js").read_text()
    assert 'id="keep-agree" checked>' in page and "Untick this box" in page and '$("keep-go").disabled' not in copy
    assert 'if ($("keep-agree").checked) chosen =' in copy and "ticked by default" in copy


def waiting(title=TITLE, doi=DOI, text=None, login="ada", pdf=b"%PDF-1.7 a paper"):
    text = (text if text is not None else f"[page 1]\n{TITLE}\nhttps://doi.org/{DOI}\n").encode()
    sha = hashlib.sha256(pdf).hexdigest()
    meta = {"doi": doi, "title": title, "year": 2020, "authors": ["Marie Curie", "Ada Lovelace"], "venue": "J. Catal.", "source_id": "x:source/a",
            "slug": "../../a paper", "schema_version": "0.8.7", "licence": "https://creativecommons.org/licenses/by/4.0/", "github": login,
            "agreed_at": "2026-12-21T00:00:00Z", "pdf_sha256": sha, "text_sha256": hashlib.sha256(text).hexdigest()}
    return {f"/papers/{login}/{sha}/{k}": v for k, v in (("paper.pdf", pdf), ("pages.txt", text), ("meta.json", json.dumps(meta).encode()))}


def box(files):
    def ask(method, path):
        if method == "DELETE":
            for k in [k for k in files if k.startswith(path + "/")]:
                del files[k]
            return b""
        if path == "/papers":
            return json.dumps({"papers": sorted({k[len("/papers/"):].rsplit("/", 1)[0] for k in files})}).encode()
        if path not in files:
            raise urllib.error.URLError("gone")
        return files[path]
    return ask


def test_a_paper_is_filed_with_what_an_index_finds_it_by_and_then_leaves_the_mailbox(tmp_path):
    files, archive = waiting(), Archive(tmp_path / "papers")
    res = mailbox.collect(box(files), archive)
    assert not res["failed"] and not files
    [m] = archive.entries()
    assert (m["doi"], m["title"], m["slug"]) == (DOI, TITLE, "a-paper") and m["rights"]["class"] == "open"
    assert archive.pdf(m["sha256"]).read_bytes() == b"%PDF-1.7 a paper" and archive.root.stat().st_mode & 0o077 == 0
    [row] = csv.DictReader((archive.root / "index.csv").open(encoding="utf-8"))
    assert (row["doi"], row["year"], row["authors"], row["folder"], row["github"]) == (DOI, "2020", "Marie Curie; Ada Lovelace", m["sha256"], "ada")
    assert archive.stale("0.9.0") and not archive.stale("0.8.7")            # what --recurate reads
    # the contributor asks for it to be deleted: gone, though its licence is open
    assert not archive.forget(m["sha256"], "someone") and archive.forget(m["sha256"], "ada") and not archive.entries()


def test_a_paper_that_cannot_be_checked_or_kept_stays_in_the_mailbox_and_the_rest_go_on(tmp_path):
    bad, good = waiting(login="eve", pdf=b"%PDF- other"), waiting()
    bad[next(k for k in bad if k.endswith("pages.txt"))] = b"changed on the way"
    files = {**bad, **good}
    res = mailbox.collect(box(files), Archive(tmp_path / "papers"))
    assert len(res["collected"]) == 1 and len(res["failed"]) == 1 and set(files) == set(bad)


def test_a_file_that_is_not_the_paper_it_was_sent_as_is_set_aside_for_a_person(tmp_path):
    files, archive = waiting(text="[page 1]\nA menu.\n"), Archive(tmp_path / "papers")
    [r] = mailbox.collect(box(files), archive)["collected"]
    assert r["kept"] is False and (archive.root / r["folder"] / "paper.pdf").is_file() and not archive.entries() and not files


def test_papers_and_the_key_are_never_kept_where_others_read_them(tmp_path, monkeypatch):
    with pytest.raises(SystemExit, match="https"):
        mailbox.client("http://mailbox.example", KEY)
    (tmp_path / "repo/.git").mkdir(parents=True)
    with pytest.raises(SystemExit, match="inside the repository"):
        mailbox._outside_git(tmp_path / "repo/papers")
    key = tmp_path / "key"
    key.write_text(KEY)
    key.chmod(0o644)
    monkeypatch.delenv("SCALE_MAILBOX_KEY", raising=False)
    monkeypatch.setenv("SCALE_MAILBOX_KEY_FILE", str(key))
    with pytest.raises(SystemExit, match="chmod 600"):
        mailbox._key()
    key.chmod(0o600)
    assert mailbox._key() == KEY
