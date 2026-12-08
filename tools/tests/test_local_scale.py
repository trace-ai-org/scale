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
import sys
import threading
import time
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


# `scale serve --graph` (with the explorer's CORS, private-network preflight and GET /documents) arrived after this
# release; it and every earlier one refuse --graph (checked against each release's own code when its tag is here).
LAST_WITHOUT_SERVE_GRAPH = (0, 4, 0)
MAIN = "git+https://github.com/trace-ai-org/scale"
UVX = re.compile(r"uvx (?:--from (?P<src>\"[^\"]+\"|'[^']+'|\S+) scale-catal|scale-catal(?:@(?P<at>[\w.]+))?) serve --graph")


def vtuple(v):
    return tuple(int(x) for x in v.lstrip("v").split("."))


def released():
    """The releases in releases/, oldest first."""
    found = [load_yaml(p) for p in (REPO / "releases").glob("v*/RELEASE.yaml")]
    return sorted((r["release"] for r in found if r.get("status") == "released"), key=vtuple)


def serve_takes_graph(ref):
    """Whether ``scale serve`` takes --graph in the SCALE ``ref`` names: "main" this checkout's, else a release's."""
    if ref == "main":
        import argparse

        from scale.cli import build_parser
        sub = next(a for a in build_parser()._actions if isinstance(a, argparse._SubParsersAction))
        return "--graph" in {o for a in sub.choices["serve"]._actions for o in a.option_strings}
    return vtuple(ref) > LAST_WITHOUT_SERVE_GRAPH


def runs(command):
    """The SCALE a ``uvx … serve --graph`` command runs: "main" (the repository's main branch) or the oldest release
    it may run (a pinned one, the lower bound of a range, or the latest release for plain ``uvx scale-catal``)."""
    m = UVX.search(command)
    assert m, command
    src = (m["src"] or "").strip("\"'")
    if src.startswith(MAIN):
        return "main"
    if src:
        bound = re.fullmatch(r"scale-catal(?:(?:>=|==)(\d+\.\d+\.\d+))?", src)
        assert bound, f"{command}: name the package as scale-catal, scale-catal>=X or scale-catal==X"
        return bound[1] or released()[-1].lstrip("v")
    return m["at"] if m["at"] and m["at"] != "latest" else released()[-1].lstrip("v")


def page_constants():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    run = subprocess.run([node, "--input-type=module", "-e",
                          f"import {{ SERVE_RELEASE, SERVE_COMMAND }} from {json.dumps(LOCAL_JS)};\n"
                          "console.log(JSON.stringify({ SERVE_RELEASE, SERVE_COMMAND }));"],
                         capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout)


def test_the_command_the_page_shows_runs_a_scale_whose_serve_takes_graph():
    """The Local SCALE menu told readers to run ``uvx scale-catal serve --graph FILE``, which runs the latest release,
    v0.4.0, whose ``scale serve`` refuses --graph: the page then said the server did not answer. The command the page
    shows, and every one the docs show, must run a SCALE whose ``scale serve`` takes --graph."""
    c = page_constants()
    cmd, since = c["SERVE_COMMAND"], c["SERVE_RELEASE"]
    assert cmd.endswith("serve --graph FILE") and serve_takes_graph(runs(cmd)), cmd
    if since:
        assert f"v{since}" in released() and serve_takes_graph(since), f"SERVE_RELEASE {since} is not a release that has it"
        assert runs(cmd) == since
    else:
        assert runs(cmd) == "main"
    # the rule that catches the command the page showed before: plain uvx scale-catal runs the latest release, which
    # while that is v0.4.0 refuses --graph
    assert runs("uvx scale-catal serve --graph FILE") == released()[-1].lstrip("v")
    assert not serve_takes_graph(runs("uvx scale-catal@0.4.0 serve --graph FILE"))
    assert not serve_takes_graph(runs('uvx --from "scale-catal>=0.4.0" scale-catal serve --graph FILE'))
    if released()[-1] == "v0.4.0":
        assert not serve_takes_graph(runs("uvx scale-catal serve --graph FILE"))
    # the docs show the page's command, and none shows one that cannot run it
    shown = 0
    for p in [REPO / "README.md", *(REPO / "docs").rglob("*.md"), *(REPO / "site").glob("*.*")]:
        text = p.read_text(encoding="utf-8", errors="replace")
        for m in UVX.finditer(text):
            line = text[m.start():].splitlines()[0]
            if "${" in line:
                continue                     # localscale.js's template, checked above through SERVE_COMMAND
            assert serve_takes_graph(runs(line)), f"{p.relative_to(REPO)}: {line}"
            shown += p.name == "kg-bundle-format.md" and line.startswith(cmd.removesuffix(" FILE"))
    assert shown, "docs/kg-bundle-format.md shows the page's command"


def test_the_releases_that_lack_serve_graph_are_the_ones_the_page_says():
    """LAST_WITHOUT_SERVE_GRAPH against each release's own code, for the release tags this clone has (a shallow clone
    has none; the releases' directories ship no code)."""
    checked = 0
    for r in released():
        got = subprocess.run(["git", "-C", str(REPO), "show", f"{r}:tools/cli.py"], capture_output=True, text=True)
        if got.returncode:
            continue
        block = got.stdout.split('add("serve"', 1)[1].split("add(", 1)[0] if 'add("serve"' in got.stdout else ""
        assert ('"--graph"' in block) == serve_takes_graph(r.lstrip("v")), r
        checked += 1
    if not checked:
        pytest.skip("no release tag in this clone")


def test_the_page_says_why_local_scale_did_not_answer_and_what_to_run():
    """Nothing answering, something answering that does not let the page read it (an older SCALE sends no CORS
    headers, so a browser refuses its response), and a server without GET /documents each get their own message, with
    the command to run."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    script = (f"import {{ LocalScale, SERVE_COMMAND }} from {json.dumps(LOCAL_JS)};\n"
              "const refused = () => Promise.reject(new TypeError('Failed to fetch'));\n"
              "const opaque = { ok: false, status: 0, json: async () => { throw new Error('opaque'); } };\n"
              "const cases = {\n"
              "  none: refused,\n"
              "  nocors: (u, o = {}) => o.mode === 'no-cors' ? Promise.resolve(opaque) : refused(),\n"
              "  old: async () => ({ ok: false, status: 404, json: async () => ({ error: 'not found: /documents' }) }),\n"
              "};\n"
              "const out = { cmd: SERVE_COMMAND };\n"
              "for (const [k, f] of Object.entries(cases)) {\n"
              "  const local = new LocalScale({ fetch: f });\n"
              "  try { await local.connect('http://127.0.0.1:8765'); out[k] = 'connected'; } catch (e) { out[k] = e.message; }\n"
              "  out[k + '_base'] = local.base;\n"
              "}\n"
              # a server that answered, then stopped: a tool call says so, not that the version is too old
              "let up = true;\n"
              "const gone = new LocalScale({ fetch: async () => { if (!up) throw new TypeError('Failed to fetch');\n"
              "  return { ok: true, status: 200, json: async () => ({ version: 'x', documents: [] }) }; } });\n"
              "await gone.connect('http://127.0.0.1:8765'); up = false;\n"
              "try { await gone.call('stats', {}); } catch (e) { out.gone = e.message; }\n"
              "console.log(JSON.stringify(out));")
    run = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    got = json.loads(run.stdout)
    cmd = got["cmd"]
    for k in ("none", "nocors", "old"):
        assert cmd in got[k] and got[k + "_base"] == "", k          # the command to run; not connected
    assert got["none"].startswith("Nothing answered at http://127.0.0.1:8765 (") and "newer than release v0.4.0" in got["none"]
    assert "allow it" in got["none"]                                 # a browser may ask before a page reaches this device
    assert got["nocors"].startswith("Something answers at http://127.0.0.1:8765 but does not let this page read it")
    assert "--allow-origin" in got["nocors"] and "newer than release v0.4.0" in got["nocors"]
    assert got["old"].startswith("The server at http://127.0.0.1:8765 has no /documents")
    assert got["gone"].startswith("SCALE at http://127.0.0.1:8765 stopped answering") and "v0.4.0" not in got["gone"]
    js = (REPO / "site/localscale.js").read_text(encoding="utf-8")
    assert '<pre class="gx-local-cmd">${esc(SERVE_COMMAND)}</pre>' in js and "uvx scale-catal serve" not in js


def test_the_menu_button_says_connected_connect_or_try_again_and_never_judges_the_version(server):
    """While connected to the address typed, the button reads Connected (nothing to do); another address typed reads
    Connect; after an error, Try again. What a server can do is read from what it answers: a checkout of main reports
    the last release's version (0.4.0 here) and still serves the explorer."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    base = server["base"]
    script = (f"import {{ LocalScale, connectButton }} from {json.dumps(LOCAL_JS)};\n"
              "const f = (u, o = {}) => fetch(u, { ...o, headers: { ...(o.headers || {}), origin: 'http://127.0.0.1:8000' } });\n"
              "const local = new LocalScale({ fetch: f }), out = {};\n"
              "out.before = connectButton(local, 'http://127.0.0.1:8765');\n"
              f"out.info = await local.connect({json.dumps(base)});\n"
              f"out.same = connectButton(local, {json.dumps(base)});\n"
              f"out.same_typed = connectButton(local, {json.dumps(base + '/')});\n"
              "out.edited = connectButton(local, 'http://127.0.0.1:9999');\n"
              "out.garbage = connectButton(local, 'not an address');\n"
              f"out.error = connectButton(local, {json.dumps(base)}, 'Nothing answered');\n"
              "console.log(JSON.stringify(out));")
    run = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    got = json.loads(run.stdout)
    from scale import __version__
    assert got["info"]["version"] == __version__ and got["info"]["documents"]   # the package's version, and it serves
    assert got["same"] == got["same_typed"] == {"label": "✓ Connected", "connected": True}
    assert got["before"] == got["edited"] == got["garbage"] == {"label": "Connect", "connected": False}
    assert got["error"] == {"label": "Try again", "connected": False}
    js = (REPO / "site/localscale.js").read_text(encoding="utf-8")
    assert "Reconnect" not in js and "info?.version" not in js and 'id="local-recheck"' in js
    assert 'go.setAttribute("aria-disabled", String(s.connected))' in js


# ---------------------------------------------------------------- set up once, then connect by itself
def bare_server(work):
    """A server started without --graph, as ``scale serve --install`` registers it: the page gives it the graph."""
    page_tk = ScaleToolkit(workspace=work)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(ScaleToolkit(workspace=work), "http://127.0.0.1",
                                documents={}, page_toolkit=page_tk, loopback_only=True))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, f"http://127.0.0.1:{httpd.server_address[1]}"


def post(url, data: bytes, origin="http://127.0.0.1:8000"):
    req = urllib.request.Request(url, data=data, method="POST",
                                 headers={"Content-Type": "application/octet-stream", "Origin": origin})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read() or b"null")


def test_a_server_without_graph_is_given_the_page_s_document_and_keeps_it(doc_file, tmp_path):
    """A server started at login has no --graph: the page asks for its document by sha256 (404 held false), sends it,
    and the server serves it only if its bytes are that sha256; restarted, it serves it again without being sent it.
    A bundle zip is given the same way; a page from another origin is refused before anything is read."""
    raw = doc_file.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    httpd, base = bare_server(tmp_path)
    try:
        assert http(base + "/documents")[2]["documents"] == []
        assert post(f"{base}/documents/{sha}", b"") == (404, {"held": False, "error": "this server does not hold that document: send it"})
        assert post(f"{base}/documents/{'0' * 64}", raw)[0] == 422            # bytes of another sha256: refused
        assert post(f"{base}/documents/not-a-sha", raw)[0] == 400
        assert post(f"{base}/documents/{sha}", b"", origin="https://evil.example")[0] == 403
        assert not list((tmp_path / ".cache" / "served").glob("*.part"))
        code, d = post(f"{base}/documents/{sha}", raw)
        assert code == 200 and d["sha256"] == sha and d["nodes"] and "path" not in d
        assert [x["sha256"] for x in http(base + "/documents")[2]["documents"]] == [sha]
        assert post(f"{base}/documents/{sha}", b"")[0] == 200                  # served: nothing to send
        code, out, res = http(f"{base}/tools/stats", {"path": d["name"]}, {"Origin": "http://127.0.0.1:8000"})
        assert code == 200 and res["nodes"]
    finally:
        httpd.shutdown()
    httpd, base = bare_server(tmp_path)                                       # restarted: kept from before
    try:
        code, d = post(f"{base}/documents/{sha}", b"")
        assert code == 200 and d["sha256"] == sha
    finally:
        httpd.shutdown()
    zpath = tmp_path / "b.zip"                                                # a bundle zip, to a fresh server
    with zipfile.ZipFile(zpath, "w") as z:
        z.writestr("b/bundle.json", json.dumps({"scale_document": {"file": "scale/graph.json", "sha256": sha}}))
        z.writestr("b/scale/graph.json", raw)
    httpd, base = bare_server(tmp_path / "w2")
    try:
        assert post(f"{base}/documents/{'1' * 64}", zpath.read_bytes())[0] == 422
        code, d = post(f"{base}/documents/{sha}", zpath.read_bytes())
        assert code == 200 and d["sha256"] == sha
    finally:
        httpd.shutdown()


def test_the_page_gives_its_graph_to_a_server_started_without_one(doc_file, tmp_path):
    """provide(): a document the server does not hold is sent once and then bound; calls on it run there."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    sha = hashlib.sha256(doc_file.read_bytes()).hexdigest()
    httpd, base = bare_server(tmp_path)
    script = (f"import {{ readFileSync }} from 'node:fs';\nimport {{ LocalScale }} from {json.dumps(LOCAL_JS)};\n"
              "const f = (u, o = {}) => fetch(u, { ...o, headers: { ...(o.headers || {}), origin: 'http://127.0.0.1:8000' } });\n"
              "const local = new LocalScale({ fetch: f }), said = [];\n"
              f"await local.connect({json.dumps(base)});\n"
              f"const text = readFileSync({json.dumps(str(doc_file))});\n"
              "let sent = 0;\n"
              f"const d = await local.provide({json.dumps(sha)}, async () => {{ sent++; return new Blob([text]); }}, (t) => said.push(t));\n"
              "local.bind('g.json', d);\n"
              "const stats = await local.route({ op: 'call', tool: 'stats', args: { path: 'g.json' } }, async () => 'worker');\n"
              f"const again = await local.provide({json.dumps(sha)}, async () => {{ sent++; return new Blob([text]); }});\n"
              "console.log(JSON.stringify({ d, sent, said, nodes: stats.nodes, again: again.name }));")
    try:
        run = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=300)
    finally:
        httpd.shutdown()
    assert run.returncode == 0, run.stderr
    got = json.loads(run.stdout)
    assert got["d"]["sha256"] == sha and got["sent"] == 1 and got["nodes"] and got["again"] == got["d"]["name"]
    assert got["said"] and got["said"][0].startswith("Giving SCALE on this computer the document")


def test_the_setup_line_installs_the_scale_the_page_s_command_runs_and_registers_it():
    """The one line the menu copies, for each system: uv (installed when missing), SCALE from the same source as the
    command shown by hand, and serve --install; the menu shows it with a Copy button and waits for SCALE to start."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    run = subprocess.run([node, "--input-type=module", "-e",
                          f"import {{ SETUP, SERVE_COMMAND, systemOf }} from {json.dumps(LOCAL_JS)};\n"
                          "console.log(JSON.stringify({ SETUP, SERVE_COMMAND, win: systemOf('Mozilla/5.0 (Windows NT 10.0)'), "
                          "mac: systemOf('Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)') }));"],
                         capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    got = json.loads(run.stdout)
    src = UVX.search(got["SERVE_COMMAND"])["src"]
    for line in got["SETUP"].values():
        assert f"uv tool install --force --from {src} scale-catal" in line and line.rstrip().endswith("serve --install")
        assert "astral.sh/uv/install" in line
    assert got["SETUP"]["unix"].startswith("command -v uv >/dev/null ||")
    assert (got["win"], got["mac"]) == ("windows", "unix")
    js = (REPO / "site/localscale.js").read_text(encoding="utf-8")
    assert 'id="local-copy"' in js and "local.wait(" in js


def test_serve_install_registers_scale_serve_with_the_computer_for_this_user(tmp_path, monkeypatch):
    """What --install writes on each system runs the installed scale-catal's ``serve``; a uvx cache is refused."""
    from scale import autostart
    exe = "/Users/me/.local/bin/scale-catal"
    mac = autostart.plan(tmp_path, "macos", exe)
    assert mac["file"] == tmp_path / "Library/LaunchAgents/org.trace-ai.scale-serve.plist"
    assert f"<string>{exe}</string>\n    <string>serve</string>" in mac["text"] and "<key>RunAtLoad</key>" in mac["text"]
    assert mac["run"][0][:2] == ["launchctl", "bootstrap"]
    lin = autostart.plan(tmp_path, "linux", exe)
    assert f"ExecStart={exe} serve\n" in lin["text"] and lin["run"][-1] == ["systemctl", "--user", "enable", "--now", "scale-serve.service"]
    xdg = autostart.plan(tmp_path, "linux", exe, systemd=False)
    assert xdg["file"].name == "scale-serve.desktop" and xdg["start"] == [exe, "serve"]
    win = autostart.plan(tmp_path, "windows", r"C:\Users\me\.local\bin\scale-catal.exe")
    assert win["file"].name == "scale-serve.vbs" and '""serve""' in win["text"] and ", 0, False" in win["text"]
    assert autostart.plan(tmp_path, "linux", exe, 9000)["text"].count("--port 9000") == 1
    # install, with the system's commands recorded instead of run
    ran, started = [], []
    monkeypatch.setattr(autostart.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(autostart, "_system", lambda: "macos")
    monkeypatch.setattr(autostart, "executable", lambda: exe)
    monkeypatch.setattr(autostart, "_run", lambda argv, check=True, retry=False: ran.append(argv))
    monkeypatch.setattr(autostart, "_detach", lambda argv: started.append(argv))
    out = autostart.install()
    assert (tmp_path / "Library/LaunchAgents/org.trace-ai.scale-serve.plist").is_file()
    assert ran[0][:2] == ["launchctl", "bootout"] and ran[-1][:2] == ["launchctl", "bootstrap"] and not started
    assert out["address"] == "http://127.0.0.1:8765"
    assert autostart.uninstall()["removed"] and not (tmp_path / "Library/LaunchAgents/org.trace-ai.scale-serve.plist").exists()
    monkeypatch.setattr(autostart, "executable", lambda: "/Users/me/.cache/uv/archive-v0/abc/bin/scale-catal")
    with pytest.raises(ScaleError, match="uv's cache"):
        autostart.install()
    with pytest.raises(SystemExit):
        main(["serve", "--install", "--uninstall"])
    # the options given to --install are the server's, never --install itself
    cmd = autostart.command(exe, 9000, str(tmp_path), ["https://lab.example"])
    assert cmd == [exe, "serve", "--port", "9000", "--workspace", str(tmp_path.resolve()), "--allow-origin", "https://lab.example"]


def test_installing_or_removing_stops_the_server_never_the_installer(tmp_path):
    """--install and --uninstall first stop a server already running. Stopping every command line with
    ``scale-catal serve`` in it stopped the installer too (``scale-catal serve --install``) on Windows and on Linux
    without systemd, before it registered anything; the patterns match the server's command line only."""
    from scale import autostart
    server = ["/home/me/.local/share/uv/tools/scale-catal/bin/python /home/me/.local/bin/scale-catal serve",
              "/home/me/.local/bin/scale-catal serve --port 9000 --workspace /w",
              '"C:\\Users\\me\\.local\\bin\\scale-catal.exe" serve']
    installer = ["/home/me/.local/bin/scale-catal serve --install", "/home/me/.local/bin/scale-catal serve --uninstall",
                 '"C:\\Users\\me\\.local\\bin\\scale-catal.exe" serve --port 9000 --install']
    for line in server:
        assert re.search(autostart.SERVER_PATTERN, line), line
    for line in installer:
        assert not re.search(autostart.SERVER_PATTERN, line) and not re.search(autostart.SERVER_ERE, line), line
    assert re.search(autostart.SERVER_ERE, server[0]) and re.search(autostart.SERVER_ERE, server[1])
    assert '"' not in autostart.SERVER_PATTERN + autostart.SERVER_ERE      # Windows escapes a quote on its way
    win = autostart.plan(tmp_path, "windows", "C:/x/scale-catal.exe")["stop"][0][-1]
    assert "$_.ProcessId -ne $PID" in win and autostart.SERVER_PATTERN in win
    assert autostart.plan(tmp_path, "linux", "/x/scale-catal", systemd=False)["stop"] == [["pkill", "-f", autostart.SERVER_ERE]]
    pkill = shutil.which("pkill")
    if not pkill or sys.platform == "win32":
        return
    exe = tmp_path / "scale-catal"                       # the real pkill: a stand-in server stops, an installer lives
    exe.write_text("#!/bin/sh\nsleep 30\n")
    exe.chmod(0o755)
    srv, ins = subprocess.Popen([str(exe), "serve"]), subprocess.Popen([str(exe), "serve", "--install"])
    try:
        time.sleep(0.5)
        subprocess.run([pkill, "-f", autostart.SERVER_ERE + ""], check=False)
        srv.wait(timeout=5)
        assert ins.poll() is None
    finally:
        srv.kill()
        ins.kill()


def test_a_bundle_given_for_another_sha256_extracts_nothing_and_a_document_beyond_the_limit_is_refused(doc_file, tmp_path,
                                                                                                       monkeypatch):
    """A zip whose bundle.json names another document than the one asked for is refused before anything is extracted
    (it once left that document in .cache/served/); a document beyond what the server takes is not written whole."""
    import io
    from scale import http_server as hs
    raw = doc_file.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("bundle.json", json.dumps({"scale_document": {"file": "graph.json", "sha256": sha}}))
        z.writestr("graph.json", raw)
    body = buf.getvalue()
    into = tmp_path / "served"
    with pytest.raises(ScaleError, match="not the one named"):
        hs.receive_document(io.BytesIO(body), len(body), "1" * 64, into)
    assert sorted(p.name for p in into.iterdir()) == []
    monkeypatch.setattr(hs, "MAX_DOCUMENT", len(raw) // 2)
    with pytest.raises(ScaleError, match="larger than this server takes"):
        hs.receive_document(io.BytesIO(body), len(body), sha, into)
    assert sorted(p.name for p in into.iterdir()) == []


def test_the_explorer_never_gives_a_bundle_s_display_graph_as_its_document():
    """A bundle opened without its document (noDocument) shows its own display graph; that graph is not the document,
    so Local SCALE is never given it as one (its sha256 would match what it is sent, and the page would say it answers
    over the whole document)."""
    js = (REPO / "site/explorer.js").read_text(encoding="utf-8")
    body = js.split("async function localGraph(g, text) {", 1)[1].split("\n}\n", 1)[0]
    assert "if (!local.base || g.entry.noDocument) return false;" in body
    assert "local.wait(local.saved" in js
