"""Private copies of papers: the mailbox (service/source-mailbox/worker.js) and what the explorer sends to it (site/sendfacts.js)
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
import crypto from "node:crypto";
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
  if (decodeURIComponent(url).endsWith("10.1234/down")) return new Response("{}", { status: 503 });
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
const sha = (b) => crypto.createHash("sha256").update(b).digest("hex");
const PIC = "%PDF-1.7 a micrograph", RECORD = { format: "scale-fact-record/0", facts: [{ id: "f1" }], figures: { kept: [{ file: "fig1a.pdf", sha256: sha(PIC) }] } };
const facts = async (meta = {}, { record = RECORD, pics = [["fig1a.pdf", PIC]], token = "good", origin = "https://trace-ai-org.github.io", e = env } = {}) => {
  const form = new FormData();
  form.set("record", typeof record === "string" ? record : JSON.stringify(record)); form.set("meta", JSON.stringify({ ...META, ...meta }));
  for (const [n, b] of pics) form.append("picture", new Blob([b]), n);
  const r = await worker.fetch(new Request("https://m.example/facts", { method: "POST", body: form, headers: { origin, authorization: `Bearer ${token}` } }), e);
  return [r.status, await r.json().catch(() => null)];
};
const out = {};
out.facts_refused = [];
for (const [m, o] of [[{}, { origin: "https://evil.example" }], [{}, { token: "bad" }], [{ agreed: false }, {}], [{}, { record: "{" }], [{}, { record: { facts: [] } }], [{}, { record: { ...RECORD, format: "x" } }],
  [{}, { pics: [["../a.pdf", PIC]] }], [{}, { pics: [["fig2.pdf", PIC]] }], [{}, { pics: [["fig1a.pdf", PIC + "changed"]] }], [{}, { pics: [["fig1a.pdf", "<html>"]] }]]) out.facts_refused.push((await facts(m, o))[0]);
out.facts_nothing_stored = store.size === 0;
const long = { ...RECORD, facts: [{ id: "f1", statement: "word ".repeat(1000) }] };
out.facts_more = [(await facts({ doi: "10.1234/open.1" }, { record: { ...RECORD, source: { doi: "10.1234/closed" } } }))[0], (await facts({}, { record: long }))[0], (await facts({}, { record: { ...RECORD, set_aside: { "1.1": ["word ".repeat(1000)] } } }))[0],
  (await facts({ doi: "10.1234/down" }))[0], (await facts({ doi: "10.1234/down" }, { pics: [] }))[0]];
store.clear();
out.facts_open = await facts({}, { record: { ...RECORD, source: { doi: "https://doi.org/10.1234/OPEN.1" } } }); out.facts_closed = await facts({ doi: "10.1234/closed" }, { record: { ...RECORD, title: "closed" } });
const at = (await (await ask("GET", "/facts", env.MAILBOX_KEY)).json()).facts;
out.facts_listed = at.length; out.facts_without_key = [(await ask("GET", "/facts")).status, (await ask("GET", `/facts/${at[0]}/record.json`)).status, (await ask("DELETE", `/facts/${at[0]}`)).status];
out.facts_picture = await (await ask("GET", `/facts/${at[0]}/fig1a.pdf`, env.MAILBOX_KEY)).text(); out.facts_meta = await (await ask("GET", `/facts/${at[0]}/meta.json`, env.MAILBOX_KEY)).json();
out.facts_apart = (await (await ask("GET", "/papers", env.MAILBOX_KEY)).json()).papers.length;
for (const p of at) await ask("DELETE", `/facts/${p}`, env.MAILBOX_KEY);
out.facts_emptied = store.size === 0;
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
const rec = { format: "scale-fact-record/0", source: { doi: "10.1234/Open.1", slug: "a" }, title: "Copper", facts: [{ id: "f1" }] };
const crossref = JSON.stringify({ message: { author: [{ given: "Marie", family: "Curie" }], issued: { "date-parts": [[2020, 1]] }, "container-title": ["J. Catal."] } });
let sent = null, says = { accepts: "open", facts: true }, status = 201;
globalThis.fetch = async (url, o) => { if (!o?.method) return Response.json(says); sent = { url, o }; return Response.json(status === 201 ? {} : { error: "sign in first" }, { status }); };
const out = { takes: await A.takesFacts("https://m.example") };
says = { accepts: "any" }; out.old = await A.takesFacts("https://m.example"); out.none = await A.takesFacts("");
out.about = A.aboutOf(rec, crossref, "0.8.7"); out.bare = A.aboutOf(rec, "not json");
await A.sendFacts("https://m.example", rec, out.about, "tok");
out.sent = { url: sent.url, auth: sent.o.headers.Authorization, fields: [...sent.o.body.keys()], record: JSON.parse(sent.o.body.get("record")), meta: JSON.parse(sent.o.body.get("meta")) };
status = 401; out.refused = await A.sendFacts("https://m.example", rec, out.about, "bad").catch((e) => e.message);
console.log(JSON.stringify(out));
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
def test_the_mailbox_takes_facts_of_any_paper_and_pictures_only_of_an_open_one(tmp_path):
    shutil.copy(REPO / "service/source-mailbox/worker.js", tmp_path / "worker.mjs")
    out = _node(tmp_path, WORKER, tmp_path / "worker.mjs")
    assert out["facts_refused"] == [403, 401, 403, 400, 400, 400, 400, 400, 400, 400] and out["facts_nothing_stored"]
    assert out["facts_more"] == [400, 400, 400, 503, 201]                          # another DOI, running text, no word from Crossref
    assert out["facts_open"][0] == 201 and out["facts_open"][1]["pictures"] == 1 and out["facts_open"][1]["not_taken"] == 0
    assert out["facts_closed"][0] == 201 and out["facts_closed"][1]["pictures"] == 0 and out["facts_closed"][1]["not_taken"] == 1
    assert out["facts_listed"] == 2 and out["facts_without_key"] == [401] * 3 and out["facts_apart"] == 0
    assert out["facts_picture"] == "%PDF-1.7 a micrograph" and out["facts_meta"]["pictures"] == ["fig1a.pdf"]
    assert out["facts_meta"]["github"] == "ada" and "secret" not in out["facts_meta"] and out["facts_emptied"]


@node
def test_the_page_sends_the_facts_and_what_identifies_the_paper_and_nothing_else(tmp_path):
    shutil.copy(REPO / "site/sendfacts.js", tmp_path / "sendfacts.mjs")
    out = _node(tmp_path, PAGE, tmp_path / "sendfacts.mjs")
    assert out["takes"] and not out["old"] and not out["none"]                 # a mailbox that knows no facts is offered none
    assert out["sent"]["url"] == "https://m.example/facts" and out["sent"]["auth"] == "Bearer tok" and out["sent"]["fields"] == ["record", "meta"]
    assert out["sent"]["record"]["facts"] == [{"id": "f1"}] and out["sent"]["meta"]["agreed"] is True and "not sent" in out["sent"]["meta"]["agreed_to"]
    assert out["about"]["doi"] == DOI and out["about"]["authors"] == ["Marie Curie"] and out["about"]["year"] == 2020 and out["about"]["venue"] == "J. Catal."
    assert out["bare"]["authors"] == [] and out["refused"] == "sign in first"


def test_the_page_names_one_https_mailbox_and_never_sends_a_paper():
    urls = re.findall(r'^window\.SCALE_MAILBOX_URL = "(.*)";$', (REPO / "site/config.js").read_text(), re.M)
    assert len(urls) == 1 and re.fullmatch(r"https://[a-z0-9.-]+", urls[0])
    pages = {p.name: p.read_text() for p in (REPO / "site").glob("*") if p.suffix in (".js", ".html")}
    assert not any("/papers`" in t or "/papers\"" in t or "keep-agree" in t for t in pages.values())
    assert "does not collect original papers" in pages["index.html"]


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
        if path in ("/papers", "/facts"):
            return json.dumps({path[1:]: sorted({k[len(path) + 1:].rsplit("/", 1)[0] for k in files if k.startswith(path + "/")})}).encode()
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


def fact(statement="CO selectivity", value="43"):
    return {"id": "f1", "type": "result", "cited": False, "subject": "Cu-1", "statement": statement, "value": value, "unit": "%",
            "context": "at 500 K", "sentences": ["1.2"], "page": 1}


def one_page(pages=1):
    pymupdf = pytest.importorskip("pymupdf")
    d = pymupdf.open()
    for _ in range(pages):
        d.new_page(width=100, height=100)
    return d.tobytes()


def record(pictures=None, **more):
    return {"format": "scale-fact-record/0", "source": {"doi": DOI, "slug": "a"}, "title": TITLE, "names": ["Cu-1 | the catalyst"], "facts": [fact()],
            "figures": {"kept": [{"file": n, "sha256": hashlib.sha256(b).hexdigest()} for n, b in (pictures or {}).items()]}, "complete": True, **more}


def waiting_facts(rec, pictures=None, login="ada", **meta):
    raw = json.dumps(rec).encode()
    sha = hashlib.sha256(raw).hexdigest()
    about = {"doi": DOI, "title": TITLE, "year": 2020, "authors": ["Marie Curie"], "source_id": "x:source/a", "slug": "a paper", "schema_version": "0.8.7",
             "licence": "", "github": login, "record_sha256": sha, "pictures": sorted(pictures or {}), **meta}
    return {f"/facts/{login}/{sha}/{k}": v for k, v in {"record.json": raw, "meta.json": json.dumps(about).encode(), **(pictures or {})}.items()}


def test_facts_are_filed_as_the_source_and_curated_again_from_their_own_text(tmp_path):
    good, long = one_page(), one_page(9)
    pictures = {"fig1a.pdf": good, "fig2.pdf": long}
    files, archive = waiting_facts(record(pictures), pictures), Archive(tmp_path / "papers")
    res = mailbox.collect(box(files), archive)
    assert not res["failed"] and not files and res["collected"][0]["pictures_not_kept"] == ["fig2.pdf"]    # nine pages: not a picture
    [m] = archive.entries()
    assert m["kept_as"] == "facts" and archive.pdf(m["sha256"]) is None and archive.facts(m["sha256"]) and m["rights"]["class"] == "in_copyright"
    assert [p.name for p in (archive.root / m["sha256"] / "pictures").iterdir()] == ["fig1a.pdf"]
    text = archive.pages(m["sha256"], tmp_path / "again").read_text()                 # what --recurate reads
    assert text.startswith("[page 1]") and "CO selectivity = 43 %" in text and archive.stale("0.9.0")
    [row] = csv.DictReader((archive.root / "index.csv").open(encoding="utf-8"))
    assert row["kept_as"] == "facts" and archive.mine("ada")[0]["facts"]
    assert archive.forget(m["sha256"], "ada") and not archive.entries()


def test_facts_of_another_paper_are_set_aside_and_a_changed_record_stays(tmp_path):
    other = waiting_facts(record(source={"doi": "10.1234/other"}))
    broken, odd = waiting_facts(record(), login="eve"), waiting_facts({"format": "scale-fact-record/0", "facts": [1]}, login="bob")
    broken[next(k for k in broken if k.endswith("record.json"))] += b" "
    files, archive = {**other, **broken, **odd}, Archive(tmp_path / "papers")
    res = mailbox.collect(box(files), archive)
    assert [r["kept"] for r in res["collected"]] == [False] and len(res["failed"]) == 2 and not archive.entries()
    assert set(files) == {*broken, *odd}


def test_a_mailbox_that_knows_no_facts_is_still_emptied_of_its_papers(tmp_path):
    files = waiting()

    def ask(method, path, old=box(files)):
        if path == "/facts":
            raise urllib.error.HTTPError(path, 404, "not found", None, None)
        return old(method, path)
    assert len(mailbox.collect(ask, Archive(tmp_path / "papers"))["collected"]) == 1


@pytest.mark.parametrize("change", [
    {"source": "x"}, {"figures": {"kept": [{"file": 1, "sha256": "a"}]}}, {"figures": {"kept": [{"file": "../a.pdf", "sha256": "a"}]}}, {"facts": [1]},
    {"facts": [fact(statement="a paper's text " * 1000)]}, {"facts": [{**fact(), "subject": 5}]}, {"title": "\ud800"}, {"names": "Cu"}, "nested", {"more": "a text " * 1000}, {"set_aside": {"1.1": ["a text " * 1000]}},
    {"facts": [{**fact(), "figure": "f" * 5000, "x": "t", "x_unit": "s", "points": [[1, 2]] * 100}]}])
def test_a_record_no_recorder_wrote_stays_and_holds_no_other_up(tmp_path, change):
    bad = waiting_facts(record(**(change if isinstance(change, dict) else {})), login="eve")
    if change == "nested":
        key, raw = next(k for k in bad if k.endswith("record.json")), b"[" * 200_000 + b"]" * 200_000
        sha = hashlib.sha256(raw).hexdigest()
        bad = {f"/facts/eve/{sha}/record.json": raw, f"/facts/eve/{sha}/meta.json": bad[key.replace("record", "meta")]}
    files, archive = {**bad, **waiting_facts(record(), login="zoe")}, Archive(tmp_path / "papers")
    res = mailbox.collect(box(files), archive)
    assert [r["kept"] for r in res["collected"]] == [True] and len(res["failed"]) == 1 and set(files) == set(bad)
    json.dumps(res).encode()


def test_a_picture_that_cannot_be_checked_leaves_the_record_waiting(tmp_path, monkeypatch):
    good = one_page()
    files, archive = waiting_facts(record({"fig1a.pdf": good}), {"fig1a.pdf": good}), Archive(tmp_path / "papers")
    whole = dict(files)
    files[next(k for k in files if k.endswith("fig1a.pdf"))] = good + b" "
    assert mailbox.collect(box(files), archive)["failed"] and len(files) == 3
    monkeypatch.setitem(sys.modules, "pymupdf", None)                                  # not installed
    assert "PyMuPDF" in mailbox.collect(box(whole), archive)["failed"][0]["why"] and len(whole) == 3 and not archive.entries()


def test_a_second_sender_takes_nothing_from_the_record_that_is_kept(tmp_path):
    good, archive = one_page(), Archive(tmp_path / "papers")
    first = record({"fig1a.pdf": good})
    for rec, pics, login in (first, {"fig1a.pdf": good}, "ada"), (record(complete=False), {}, "bob"), (first, {}, "eve"):
        assert mailbox.collect(box(waiting_facts(rec, pics, login)), archive)["collected"][0]["kept"]
    [m] = archive.entries()
    assert json.loads(archive.facts(m["sha256"]).read_text()) == first and (archive.root / m["sha256"] / "pictures/fig1a.pdf").read_bytes() == good
    assert [c["github"] for c in m["consents"]] == ["ada", "bob", "eve"]


def test_pictures_go_with_a_record_that_is_set_aside(tmp_path):
    good, archive = one_page(), Archive(tmp_path / "papers")
    res = mailbox.collect(box(waiting_facts(record({"fig1a.pdf": good}, source={"doi": "10.1234/other"}), {"fig1a.pdf": good})), archive)
    assert (archive.root / res["collected"][0]["folder"] / "pictures/fig1a.pdf").read_bytes() == good
    same = waiting_facts(record(source={"doi": "https://doi.org/" + DOI.upper()}))
    assert mailbox.collect(box(same), archive)["collected"][0]["kept"]                 # the same DOI, written as a link


def paper(tmp_path, extra=""):
    pymupdf = pytest.importorskip("pymupdf")
    d = pymupdf.open()
    d.new_page().insert_text((50, 72), f"{TITLE}. https://doi.org/{DOI}")
    d.new_page().insert_text((50, 72), "The Cu-1 catalyst gave 43 percent CO selectivity at 500 K in a fixed bed. " + extra)
    return d.tobytes()


def made(tmp_path, pdf, rec, pictures):
    """The folder as the commands make it (scale source start, then a record), with ``rec`` over the recorder's own."""
    from scale import curate, factrecord
    d = tmp_path / "made"
    (tmp_path / "in.pdf").write_bytes(pdf)
    curate.start(d, pdf=tmp_path / "in.pdf", slug="a")
    (d / "work/facts/figures").mkdir(parents=True)
    said = {"pdf_sha256": json.loads((d / "source.json").read_text())["read"]["pdf_sha256"], "text_sha256": factrecord.text_sha256(d)}
    rec["source"] = {**said, **rec["source"]}
    (d / "work/facts/record.json").write_text(json.dumps(rec))
    for n, b in pictures.items():
        (d / "work/facts/figures" / n).write_bytes(b)
    return d


@pytest.mark.parametrize("change, why", [
    ({"rec": {"complete": False}}, "not complete"), ({"rec": {"facts": []}}, "no fact"), ({"pdf": "another"}, "not made from the kept PDF"),
    ({"rec": {"source": {"doi": "10.1234/other"}}}, "another DOI"), ({"rec": {"source": {"pdf_sha256": "0" * 64}}}, "not made from the kept PDF"),
    ({"rec": {"source": {"text_sha256": "0" * 64}}}, "not those the record was made from"),
    ({"pictures": {}}, "missing or changed"), ({"pictures": {"fig1a.pdf": b"changed"}}, "missing or changed"), ({"si": True}, "supporting information")])
def test_a_paper_is_never_deleted_for_a_record_that_cannot_stand_for_it(tmp_path, change, why):
    text = f"[page 1]\n{TITLE}\nhttps://doi.org/{DOI}\n" + ("\n[page S1]\nmore\n" if change.get("si") else "")
    archive, pdf = Archive(tmp_path / "papers"), paper(tmp_path)
    mailbox.collect(box(waiting(text=text, pdf=pdf)), archive)
    key, pics = archive.entries()[0]["sha256"], {"fig1a.pdf": b"%PDF- picture"}
    d = made(tmp_path, paper(tmp_path, change["pdf"]) if "pdf" in change else pdf, record(pics, **change.get("rec", {})), change.get("pictures", pics))
    with pytest.raises(ValueError, match=why):
        archive.to_facts(key, d, drop_paper=True)
    assert archive.pdf(key) and archive.facts(key) is None and TITLE in (archive.root / key / "pages.txt").read_text()


def test_a_kept_paper_becomes_its_facts_and_does_not_come_back(tmp_path):
    archive, pics, pdf = Archive(tmp_path / "papers"), {"fig1a.pdf": b"%PDF- picture"}, paper(tmp_path)
    mailbox.collect(box(waiting(pdf=pdf)), archive)
    key = archive.entries()[0]["sha256"]
    d = made(tmp_path, pdf, record(pics), pics)
    assert not archive.to_facts(key, d)["paper_deleted"] and archive.pdf(key)               # beside the paper first
    assert archive.to_facts(key, d, drop_paper=True)["paper_deleted"]
    folder = archive.root / key
    text = (folder / "pages.txt").read_text()
    assert archive.pdf(key) is None and "CO selectivity = 43 %" in text and "https://doi.org" not in text
    m = archive.entries()[0]
    assert m["kept_as"] == "facts" and m["paper"]["sha256"] == hashlib.sha256(pdf).hexdigest() and (folder / "pictures/fig1a.pdf").is_file()
    assert archive.stale("0.9.0")
    files = waiting(pdf=pdf, login="bob")                                                    # the same paper, sent again
    assert mailbox.collect(box(files), archive)["collected"][0]["kept"] and not files
    assert archive.pdf(key) is None and (folder / "pages.txt").read_text() == text and len(archive.entries()[0]["consents"]) == 2


def test_an_axis_of_categories_and_a_legend_of_several_names_are_facts(tmp_path):
    bars = {**fact(), "subject": ["Cu-1", "Cu-2"], "figure": "fig1a:s1", "x": "catalyst", "x_unit": None, "points": [["Cu-1", 1.2], ["Cu-2", 2.4]]}
    archive = Archive(tmp_path / "papers")
    assert mailbox.collect(box(waiting_facts(record(facts=[bars]))), archive)["collected"][0]["kept"]
    assert "Cu-2" in (archive.root / archive.entries()[0]["sha256"] / "pages.txt").read_text()


def test_a_source_without_a_doi_is_filed_and_an_unanswered_licence_is_said(tmp_path):
    files = waiting_facts(record(source={"slug": "a"}, title=None))
    key = next(k for k in files if k.endswith("meta.json"))
    files[key] = json.dumps({**json.loads(files[key]), "doi": "", "title": "", "licence": "", "licence_checked": False}).encode()
    archive = Archive(tmp_path / "papers")
    assert mailbox.collect(box(files), archive)["collected"][0]["kept"]
    [m] = archive.entries()
    assert "did not answer" in m["rights"]["basis"] and m["about"]["identified"] is False


def test_a_broken_picture_is_replaced_and_a_dropped_paper_stays_gone_with_other_pages(tmp_path):
    good, archive = one_page(), Archive(tmp_path / "papers")
    rec = record({"fig1a.pdf": good})
    mailbox.collect(box(waiting_facts(rec, {"fig1a.pdf": good})), archive)
    at = archive.root / archive.entries()[0]["sha256"] / "pictures/fig1a.pdf"
    at.write_bytes(good[:20])                                                          # a copy stopped halfway
    mailbox.collect(box(waiting_facts(rec, {"fig1a.pdf": good}, "bob")), archive)
    assert at.read_bytes() == good
    archive, pdf = Archive(tmp_path / "more"), paper(tmp_path)
    mailbox.collect(box(waiting(pdf=pdf)), archive)
    key = archive.entries()[0]["sha256"]
    archive.to_facts(key, made(tmp_path, pdf, record(), {}), drop_paper=True)
    longer = f"[page 1]\n{TITLE}\nhttps://doi.org/{DOI}\n\n[page S1]\nmore\n"
    assert mailbox.collect(box(waiting(text=longer, pdf=pdf, login="eve")), archive)["collected"][0]["kept"]
    assert [m["sha256"] for m in archive.entries()] == [key] and archive.pdf(key) is None


def test_a_dropped_paper_stays_gone_as_another_download(tmp_path):
    archive, pdf = Archive(tmp_path / "papers"), paper(tmp_path)
    mailbox.collect(box(waiting(pdf=pdf)), archive)
    key = archive.entries()[0]["sha256"]
    archive.to_facts(key, made(tmp_path, pdf, record(), {}), drop_paper=True)
    marked = f"[page 1]\n{TITLE}\nhttps://doi.org/{DOI}\nDownloaded by a library\n"
    for more in ({"pdf": pdf + b"\n% other metadata"}, {"pdf": pdf + b"\n% watermark", "text": marked}):
        assert mailbox.collect(box(waiting(login="eve", **more)), archive)["collected"][0]["kept"]
        assert [m["sha256"] for m in archive.entries()] == [key] and archive.pdf(key) is None


def test_a_long_list_of_numbers_is_no_text_and_a_long_text_is():
    rec = record()
    numbers_ = ", ".join(f"{n}.{n:04d}" for n in range(600))
    assert mailbox.fact_record(json.dumps({**rec, "set_aside": {"S3.1": numbers_ + ": atomic coordinates"}}).encode())
    with pytest.raises(ValueError):
        mailbox.fact_record(json.dumps({**rec, "set_aside": {"S3.1": "a sentence of the paper " * 200}}).encode())
