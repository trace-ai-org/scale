"""Local SCALE for the graph explorer: ``scale serve --graph FILE`` serves a document from the reader's own computer and
the page (site/localscale.js) sends its tool calls there instead of to its worker. The server answers only allowed
pages (CORS for exactly that origin), only the explorer's reading tools, only the documents it serves, and only
requests addressed to a loopback name; the page uses a server only for a document whose sha256 is the one it opened,
and its results are the worker's, call for call."""

import hashlib
import json
import re
import shutil
import subprocess
import threading
import urllib.error
import urllib.request
import zipfile
from http.server import ThreadingHTTPServer

import pytest

from conftest import REPO
from scale import graphparts as gp
from scale.api import ScaleToolkit
from scale.cli import main
from scale.http_server import SITE_ORIGIN, make_handler, origin_allowed, serve_documents
from scale.util import ScaleError, load_yaml

LOCAL_JS = (REPO / "site/localscale.js").as_uri()
METHANOL = REPO / "graphs/methanol-synthesis-pre1966"
PLANS = sorted((METHANOL / "queries").glob("*.yaml"))[:3]


@pytest.fixture(scope="module")
def doc_file(tmp_path_factory):
    d = tmp_path_factory.mktemp("doc")
    p = d / "methanol.json"
    p.write_text(json.dumps(gp.build_folder(METHANOL), ensure_ascii=False), encoding="utf-8")
    return p


@pytest.fixture(scope="module")
def server(doc_file, tmp_path_factory):
    work = tmp_path_factory.mktemp("work")
    (work / "other.json").write_text(doc_file.read_text(encoding="utf-8"), encoding="utf-8")   # not served to a page
    page_tk = ScaleToolkit(workspace=work)
    docs = serve_documents(page_tk, [doc_file])
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(ScaleToolkit(workspace=work), "http://127.0.0.1",
                                documents=docs, page_toolkit=page_tk, origins=["https://lab.example"], loopback_only=True))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield {"base": f"http://127.0.0.1:{httpd.server_address[1]}", "docs": docs, "work": work}
    httpd.shutdown()


def http(url, body=None, headers=None, method=None):
    """(status, headers, JSON body) of a request, an error status included."""
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method=method or ("POST" if data is not None else "GET"),
                                 headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req) as r:
            raw = r.read()
            return r.status, r.headers, json.loads(raw) if raw else None
    except urllib.error.HTTPError as err:
        return err.code, err.headers, json.loads(err.read() or b"null")


def test_the_server_names_its_documents_by_sha256_and_their_stewardship(server, doc_file):
    st, _, out = http(server["base"] + "/documents")
    assert st == 200 and len(out["documents"]) == 1
    d = out["documents"][0]
    doc = json.loads(doc_file.read_text(encoding="utf-8"))
    assert d["name"] == "methanol.json" and d["sha256"] == hashlib.sha256(doc_file.read_bytes()).hexdigest()
    assert (d["nodes"], d["links"], d["bytes"]) == (len(doc["nodes"]), len(doc["links"]), doc_file.stat().st_size)
    assert "path" not in d                                  # the page never learns a file's place on the disk
    # the stewardship of each distinct record, so the page's egress gate reads the levels it would read in the worker
    assert d["access"]["graph"] == {"stewardship": doc["graph"].get("stewardship")} and d["access"]["nodes"]


def test_cors_answers_only_the_explorer_loopback_pages_and_allowed_origins(server):
    base = server["base"]
    for origin in (SITE_ORIGIN, "http://127.0.0.1:8000", "http://localhost:4000", "https://lab.example"):
        st, h, _ = http(base + "/documents", headers={"Origin": origin})
        assert st == 200 and h["Access-Control-Allow-Origin"] == origin and h["Vary"] == "Origin", origin
        assert h.get("Access-Control-Allow-Credentials") is None
        st, h, _ = http(base + "/tools/query", method="OPTIONS", headers={
            "Origin": origin, "Access-Control-Request-Method": "POST", "Access-Control-Request-Private-Network": "true"})
        assert st == 204 and h["Access-Control-Allow-Origin"] == origin and h["Access-Control-Allow-Private-Network"] == "true"
    plan = load_yaml(PLANS[0])
    for origin in ("https://evil.example", "null", "http://127.0.0.1.evil.example", "https://trace-ai-org.github.io.evil.example"):
        for method, path, body in (("GET", "/documents", None), ("OPTIONS", "/tools/query", None),
                                   ("POST", "/tools/query", {"plan": plan, "path": "methanol.json"})):
            st, h, out = http(base + path, body, {"Origin": origin}, method)
            assert st == 403 and h.get("Access-Control-Allow-Origin") is None, (origin, method)
            assert "rows" not in json.dumps(out)
    assert not origin_allowed("*") and not origin_allowed("http://localhost:abc")
    # a request addressed to another host name (a page reaching this machine through a name of its own) is refused
    st, _, out = http(base + "/documents", headers={"Host": "evil.example"})
    assert st == 403 and "127.0.0.1 or localhost" in out["error"]


def test_a_page_reads_only_served_documents_with_the_explorers_reading_tools(server, doc_file):
    base, page = server["base"], {"Origin": "http://127.0.0.1:8000"}
    plan = load_yaml(PLANS[0])
    st, _, out = http(base + "/tools/query", {"plan": plan, "view": "summary", "path": "methanol.json"}, page)
    assert st == 200 and out["status"] == "answered"
    for path in ("other.json", str(doc_file), str(server["work"] / "other.json"), "../methanol.json"):
        st, _, out = http(base + "/tools/query", {"plan": plan, "path": path}, page)
        assert st == 404 and "methanol.json" in out["error"], path
    st, _, out = http(base + "/tools/search", {"query": "copper", "graphs": [{"path": "other.json"}]}, page)
    assert st == 404
    for tool in ("validate", "add_source", "migrate", "data_new", "source_start", "status"):
        st, _, out = http(base + f"/tools/{tool}", {"path": "methanol.json"}, page)
        assert st == 403 and "reading tools" in out["error"], tool
    # a request that is not a browser page's (no Origin) is answered as before: any document of the working directory
    st, _, out = http(base + "/tools/query", {"plan": plan, "view": "summary", "path": "other.json"})
    assert st == 200 and out["status"] == "answered"


def test_a_bundle_zip_serves_the_document_it_ships_checked_against_bundle_json(tmp_path):
    folder = tmp_path / "m"
    assert main(["graph", "export", str(METHANOL), "--to", "kg-bundle", "--public", "--bundle-id", "m", "--out",
                 str(folder), "--created", "2026-12-01T00:00:00Z", "--with-document"]) == 0
    want = json.loads((folder / "bundle.json").read_text())["scale_document"]["sha256"]

    def zipped(name, change=None):
        z = tmp_path / name
        with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as f:
            for p in sorted(folder.rglob("*")):
                if p.is_file():
                    data = p.read_bytes()
                    if change and p.name == "graph.json" and p.parent.name == "scale":
                        data = change(data)
                    f.writestr(f"m/{p.relative_to(folder).as_posix()}", data)
        return z
    tk = ScaleToolkit(workspace=tmp_path / "work")
    docs = serve_documents(tk, [zipped("m.zip")])
    (d,) = docs.values()
    assert d["sha256"] == want and d["name"] == f"{want}.json"
    with pytest.raises(ScaleError, match="sha256 differs"):
        serve_documents(ScaleToolkit(workspace=tmp_path / "work2"), [zipped("bad.zip", lambda b: b.replace(b'"nodes"', b'"nodes" ', 1))])
    shutil.rmtree(folder / "scale")
    bundle = json.loads((folder / "bundle.json").read_text())
    bundle.pop("scale_document")
    (folder / "bundle.json").write_text(json.dumps(bundle))
    with pytest.raises(ScaleError, match="--with-document"):
        serve_documents(ScaleToolkit(workspace=tmp_path / "work3"), [zipped("none.zip")])


def test_the_page_routes_calls_to_local_scale_with_the_workers_results(server, doc_file, tmp_path):
    """The page's route (localscale.js): a call on a bound document goes to the server, anything else to the worker;
    the server's results are the worker's (scale_call in worker.js: the toolkit's result through json.dumps), call for
    call; a server serving another document is refused with a message that says so; an address off this computer is
    refused before any request."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    sha = hashlib.sha256(doc_file.read_bytes()).hexdigest()
    calls = [("query", {"plan": load_yaml(p), "view": "summary"}) for p in PLANS] + [
        ("query", {"plan": load_yaml(PLANS[0]), "view": "model"}), ("stats", {}), ("search", {"query": "copper zinc", "k": 5}),
        ("plot_data", {"suggest": True})]
    script = (f"import {{ LocalScale, baseOf }} from {json.dumps(LOCAL_JS)};\n"
              # a browser sends its page's Origin; node's fetch is given it
              "const f = (u, o = {}) => fetch(u, { ...o, headers: { ...(o.headers || {}), origin: 'http://127.0.0.1:8000' } });\n"
              "const local = new LocalScale({ fetch: f }), worker = [];\n"
              "const toWorker = async (m) => { worker.push(m); return 'worker'; };\n"
              f"const calls = {json.dumps(calls)};\n"
              "const before = await local.route({ op: 'call', tool: 'stats', args: { path: 'b.scale.json' } }, toWorker);\n"
              f"await local.connect({json.dumps(server['base'])});\n"
              "let mismatch = '';\n"
              "try { local.serving('0'.repeat(64)); } catch (e) { mismatch = e.mismatch && e.message; }\n"
              f"local.bind('b.scale.json', local.serving({json.dumps(sha)}));\n"
              "const results = [];\n"
              "for (const [tool, args] of calls) results.push(await local.route({ op: 'call', tool, args: { ...args, path: 'b.scale.json' } }, toWorker));\n"
              "const other = await local.route({ op: 'call', tool: 'stats', args: { path: 'other.json' } }, toWorker);\n"
              "const table = await local.route({ op: 'table', args: { path: 'b.scale.json', text: '' } }, toWorker);\n"
              "const far = []; for (const u of ['http://example.org:8765', 'http://192.168.1.2:8765', 'file:///x']) { try { baseOf(u); } catch (e) { far.push(e.message); } }\n"
              "local.disconnect();\n"
              "const after = await local.route({ op: 'call', tool: 'stats', args: { path: 'b.scale.json' } }, toWorker);\n"
              "console.log(JSON.stringify({ before, mismatch, results, other, table, far, after, worker }));")
    run = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=300)
    assert run.returncode == 0, run.stderr
    got = json.loads(run.stdout)
    # the worker's results: the same toolkit on the same document, through json.dumps(default=str) as worker.js does
    tk = ScaleToolkit(workspace=tmp_path)
    want = [json.loads(json.dumps(tk.call(tool, {**args, "path": str(doc_file)}), default=str)) for tool, args in calls]
    assert got["results"] == want
    assert got["results"][0]["status"] == "answered" and got["results"][4]["nodes"] and len(got["results"][5]["hits"]) == 5
    # not connected, not bound, or disconnected: the worker
    assert (got["before"], got["other"], got["after"]) == ("worker", "worker", "worker")
    assert [m["args"]["path"] for m in got["worker"]] == ["b.scale.json", "other.json", "", "b.scale.json"]
    assert got["worker"][2]["op"] == "table"                # a linked data file is read in the worker, without the document
    assert "does not serve this document (sha256 000000000000…)" in got["mismatch"] and "methanol.json" in got["mismatch"]
    assert len(got["far"]) == 3 and all("runs on this computer" in m or "address" in m for m in got["far"])


def test_the_explorer_routes_every_tool_call_through_local_scale_when_connected():
    """The page's one route: every SCALE call (scale(), the made-question checks, Analyze) goes through local.route; a
    bundle's document is bound to the server before it is loaded here, a graph opened whole when its sha256 matches."""
    from scale import site
    js = (REPO / "site/explorer.js").read_text(encoding="utf-8")
    page = (REPO / "site/index.html").read_text(encoding="utf-8")
    assert 'import { LocalScale, renderMenu as localMenu } from "./localscale.js";' in js
    assert "const rpc = (msg) => local.route(msg, toWorker);" in js and len(re.findall(r"(?<![.\w])worker\.postMessage\(", js)) == 1
    assert "if (await localDocument(bd)) return;" in js and "if (await localGraph(g, text)) return;" in js
    assert "levels: closedLevels(s.access)" in js             # the egress gate reads the levels the server reports
    assert 'id="local-btn"' in page and 'id="local-menu"' in page
    assert "localscale.js" in site.PAGES and '"./localscale.js"' in site.STAMPED["explorer.js"]
