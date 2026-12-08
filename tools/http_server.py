"""A dependency-free local HTTP interface to the SCALE tools.

``scale serve`` listens on 127.0.0.1 by default:

* ``GET  /tools``          — tool definitions (JSON Schema)
* ``POST /tools/{name}``   — call a tool; JSON body = arguments; JSON response
* ``GET  /openapi.json``   — OpenAPI 3.1 description, for frameworks that import tools from OpenAPI
* ``GET  /health``         — liveness
* ``GET  /documents``      — the documents served to the graph explorer (``--graph``): each one's name, sha256, size,
  record counts and the stewardship of its header and records (what the page's egress gate reads)
* ``POST /documents/{sha256}`` — serve the document of that sha256, the body being the document or a kg-bundle zip that
  ships it (empty: one served or kept before, else 404 ``{"held": false}``): how the explorer gives a server started
  without ``--graph`` (``scale serve --install``, tools/autostart.py) the graph it opens

Any system that can make an HTTP request can use SCALE this way. A tool that fails in a way it does not report as
an error of its own (a stored document it cannot read, such as one whose record ``props`` is not an object), or whose
result is not JSON (a stored document holding ``NaN``, a key that is not text), answers 503 with a generic error, and
a request whose ``Content-Length`` is not a length (ASCII digits only) answers 400: never a dropped connection, and
never the document's content or a traceback.

**Local SCALE for the graph explorer** (``scale serve --graph FILE``; docs/kg-bundle-format.md). The explorer runs SCALE
in the browser, whose memory a large document exceeds; a reader serves the document from their own machine and the
page sends its tool calls here instead of to its worker. A request a browser page makes carries an ``Origin``; such a
request is answered only for an allowed origin (the published explorer's, a page on this machine's loopback, and those
``--allow-origin`` names: CORS for exactly that origin, never ``*``, never credentials), runs only the reading tools
the explorer calls (:data:`BROWSER_TOOLS`), and reads only a document served with ``--graph``, named in ``path`` by
its served name: never a path of its own choosing, never another file. A page may give it a document
(``POST /documents/{sha256}``), kept in the working directory's ``.cache/served/`` only when its bytes are that
sha256, and served from then on, after a restart too. A server bound to a loopback address also
answers only requests addressed to a loopback host name (``Host``), so no web page reaches it through a name that
resolves to this machine (DNS rebinding). The explorer, not this server, gates what leaves the page for a model
(site/egress.js), as it does for the SCALE it runs in the browser; so the tools run for the page without this
process's egress gate, which still guards every request that does not come from a browser page.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from . import __version__
from .api import ScaleToolkit

MAX_BODY = 32 * 1024 * 1024
MAX_DOCUMENT = 64 * 1024 ** 3        # a document (or bundle) a page gives: on this computer's own disk
UNAVAILABLE = "the tool could not complete: a stored document or index it read is not in a form it can read"
SITE_ORIGIN = "https://trace-ai-org.github.io"      # the published graph explorer (docs/data.md)
LOOPBACK = ("127.0.0.1", "localhost", "::1")
# the reading tools the explorer's answer paths call (site/explorer.js: scale(), its made-question checks, Analyze)
BROWSER_TOOLS = frozenset({"search", "query", "stats", "plot_data", "describe", "ground", "explain", "profile",
                           "retrieve", "render_answer", "check_answer", "pattern", "ask_step", "graph_compute"})


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _from_bundle(zpath: Path, into: Path, want: str = "", limit: int = 0) -> Path:
    """The scale-catal document a kg-bundle zip ships (bundle.json's ``scale_document``), extracted once into
    ``into`` as ``<sha256>.json`` and checked against the sha256 bundle.json states; ``want``: only a document of that
    sha256 (another is refused before anything is extracted); ``limit``: no more bytes than that extracted."""
    from .util import ScaleError
    with zipfile.ZipFile(zpath) as z:
        names = [n for n in z.namelist() if not n.startswith("__MACOSX/")]
        man = sorted((n for n in names if n == "bundle.json" or n.endswith("/bundle.json")), key=len)
        if not man:
            raise ScaleError(f"{zpath.name}: no bundle.json: not a knowledge-graph bundle")
        d = json.loads(z.read(man[0])).get("scale_document") or {}
        member = man[0][: -len("bundle.json")] + str(d.get("file") or "")
        sha = str(d.get("sha256") or "")
        if not d.get("file") or member not in names or len(sha) != 64 or not all(c in "0123456789abcdef" for c in sha):
            raise ScaleError(f"{zpath.name}: the bundle ships no scale-catal document (export it with --with-document)")
        if want and sha != want:
            raise ScaleError(f"the bundle's document is not the one named (its sha256 is {sha[:12]}…)")
        into.mkdir(parents=True, exist_ok=True)
        out = into / f"{sha}.json"
        if not (out.is_file() and _sha256(out) == sha):
            tmp = out.with_suffix(f".{threading.get_ident()}.part")
            try:
                with z.open(member) as src, open(tmp, "wb") as dst:
                    if not limit:
                        shutil.copyfileobj(src, dst, 1 << 20)
                    else:
                        left = limit
                        while b := src.read(1 << 20):
                            left -= len(b)
                            if left < 0:
                                raise ScaleError(f"{zpath.name}: its document is larger than this server takes")
                            dst.write(b)
            except BaseException:
                tmp.unlink(missing_ok=True)
                raise
            if _sha256(tmp) != sha:
                tmp.unlink()
                raise ScaleError(f"{zpath.name}: its document is not the one bundle.json names (its sha256 differs)")
            tmp.replace(out)
    return out


def _access(doc: dict) -> dict:
    """The stewardship of a document's header and of each distinct record, in the form site/egress.js closedLevels
    reads; a record whose props is not an object, or that is not an object, kept as such, so that it fails closed."""
    seen, recs = set(), []
    for r in [*(doc.get("nodes") or []), *(doc.get("links") or [])]:
        if isinstance(r, dict):
            p = r.get("props")
            k = {"props": {"stewardship": p.get("stewardship")} if isinstance(p, dict) else
                 (None if p is None else "not an object")}
        else:
            k = None
        key = json.dumps(k, sort_keys=True, default=str)
        if key not in seen:
            seen.add(key)
            recs.append(k)
    g = doc.get("graph") if isinstance(doc.get("graph"), dict) else {}
    return {"graph": {"stewardship": g.get("stewardship")}, "nodes": recs, "links": []}


def serve_one(toolkit: ScaleToolkit, f, served: dict[str, dict], warm: bool = True) -> dict:
    """One document (or the one a kg-bundle zip ships) added to ``served``: loaded once into ``toolkit`` (kept there
    while its file is unchanged), its evidence indexed (``warm``), under a name no other served document has."""
    from .util import ScaleError
    p = Path(f).expanduser().resolve()
    if not p.is_file():
        raise ScaleError(f"{f}: no such file (give a scale-catal document or a kg-bundle zip)")
    if p.suffix.lower() == ".zip":
        print(f"scale serve: reading the document {p.name} ships…", file=sys.stderr)
        p = _from_bundle(p, toolkit.workspace / ".cache" / "served")
    print(f"scale serve: loading {p.name} ({p.stat().st_size / 1e6:,.0f} MB)…", file=sys.stderr)
    sha = _sha256(p)
    doc = toolkit._load(str(p))["doc"]
    if not isinstance(doc, dict) or not isinstance(doc.get("nodes"), list):
        raise ScaleError(f"{f}: not a scale-catal document (node-link JSON)")
    name, i = p.name, 1
    while name in served:
        i += 1
        name = f"{p.stem}-{i}{p.suffix}"
    if warm:                                     # the evidence index the first search would build, built now
        print("scale serve: indexing its evidence…", file=sys.stderr)
        toolkit.call("search", {"path": str(p), "query": "catalyst", "k": 1})
    g = doc.get("graph") if isinstance(doc.get("graph"), dict) else {}
    served[name] = {"path": str(p), "name": name, "sha256": sha, "bytes": p.stat().st_size,
                    "schema_version": g.get("schema_version"), "nodes": len(doc["nodes"]),
                    "links": len(doc.get("links") or []), "access": _access(doc)}
    return served[name]


def serve_documents(toolkit: ScaleToolkit, files, warm: bool = True) -> dict[str, dict]:
    """The documents ``--graph`` names, by the name a page gives in ``path`` (:func:`serve_one`, each in turn)."""
    served: dict[str, dict] = {}
    for f in files:
        serve_one(toolkit, f, served, warm)
    return served


def _held(into: Path, sha: str) -> Path | None:
    """A document given before (``POST /documents/<sha256>``), kept in ``into`` as ``<sha256>.json``, if its bytes
    still are that sha256."""
    p = into / f"{sha}.json"
    return p if p.is_file() and _sha256(p) == sha else None


def receive_document(stream, length: int, sha: str, into: Path) -> Path:
    """A document a page gives (``POST /documents/<sha256>``: the body is the scale-catal document, or a kg-bundle zip
    that ships it), written into ``into`` as ``<sha256>.json`` a piece at a time, only if its sha256 (a zip's
    document's) is the one named; a body of another sha256 is dropped and refused."""
    from .util import ScaleError
    into.mkdir(parents=True, exist_ok=True)
    tmp = into / f"{sha}.{threading.get_ident()}.part"
    h, head, left = hashlib.sha256(), b"", length
    try:
        with open(tmp, "wb") as out:
            while left > 0:
                b = stream.read(min(left, 1 << 20))
                if not b:
                    raise ScaleError("the document stopped before its length: send it again")
                head = head or b[:4]
                h.update(b)
                out.write(b)
                left -= len(b)
        if head.startswith(b"PK"):               # a kg-bundle zip: the document it ships, checked against bundle.json
            z = tmp.with_suffix(".zip")
            tmp.replace(z)
            tmp = z
            return _from_bundle(z, into, want=sha, limit=MAX_DOCUMENT)
        if h.hexdigest() != sha:
            raise ScaleError(f"the document given is not the one named (its sha256 is {h.hexdigest()[:12]}…)")
        out_path = into / f"{sha}.json"
        tmp.replace(out_path)
        return out_path
    finally:
        tmp.unlink(missing_ok=True)


def origin_allowed(origin: str, allowed=()) -> bool:
    """The published explorer, a page on this machine's loopback (any port: a site built with ``scale site build`` and
    served here), or an origin ``--allow-origin`` names; never ``null`` (a file:// page) nor another site."""
    if origin in allowed or origin == SITE_ORIGIN:
        return True
    try:
        u = urlsplit(origin)
        host = u.hostname or ""
        u.port                                   # noqa: B018 - a port that is not a number is no origin
    except ValueError:
        return False
    return u.scheme in ("http", "https") and host in LOOPBACK and not u.path and not u.username and not u.query


def make_handler(toolkit: ScaleToolkit, base_url: str, *, documents: dict | None = None, page_toolkit=None,
                 origins=(), loopback_only: bool = False):
    """The request handler. ``documents`` (:func:`serve_documents`) are what a browser page may read, through
    ``page_toolkit`` (no egress gate: the page gates what leaves it); ``origins`` the pages allowed besides the
    published explorer and loopback pages; ``loopback_only`` refuses a ``Host`` that is not a loopback name."""
    documents = {} if documents is None else documents       # a page adds to it (POST /documents/<sha256>)
    page_toolkit = page_toolkit or toolkit
    allowed = frozenset(origins)
    one_at_a_time = threading.Lock()          # a page's calls in turn, as the in-page worker runs them

    class Handler(BaseHTTPRequestHandler):
        server_version = f"scale/{__version__}"
        timeout = 300                           # a client that stops sending is dropped, never holds a thread for good

        def _cors(self) -> None:
            origin = self.headers.get("Origin")
            if origin and origin_allowed(origin, allowed):
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")

        def _refused(self) -> bool:
            """A request this server does not answer, answered 403 before anything runs: a ``Host`` that is not a
            loopback name (when bound there), or a browser page whose origin is not allowed."""
            if loopback_only:
                try:
                    host = urlsplit(f"//{self.headers.get('Host') or ''}").hostname or ""
                except ValueError:
                    host = ""
                if host not in LOOPBACK:
                    self._send(403, {"error": "this server answers requests addressed to 127.0.0.1 or localhost only"})
                    return True
            origin = self.headers.get("Origin")
            if origin is not None and not origin_allowed(origin, allowed):
                self._send(403, {"error": f"the page {origin} is not allowed: start scale serve with --allow-origin {origin}"})
                return True
            return False

        def _send(self, code: int, obj) -> None:
            try:            # strict JSON, made before anything is sent: a result that is not JSON is an error response
                body = json.dumps(obj, ensure_ascii=False, default=str, allow_nan=False).encode("utf-8")
            except (TypeError, ValueError, RecursionError) as exc:
                print(f"scale serve: {self.path}: the result is not JSON: {type(exc).__name__}", file=sys.stderr)
                code, body = 503, json.dumps({"error": UNAVAILABLE}).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self._cors()
            self.end_headers()
            self.wfile.write(body)

        def do_OPTIONS(self):  # noqa: N802 - a browser's preflight
            if self._refused():
                return
            self.send_response(204)
            self._cors()
            self.send_header("Access-Control-Allow-Methods", "GET, POST")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            if self.headers.get("Access-Control-Request-Private-Network") == "true":
                self.send_header("Access-Control-Allow-Private-Network", "true")   # a public page asking this machine
            self.send_header("Access-Control-Max-Age", "600")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self):  # noqa: N802
            if self._refused():
                return
            if self.path == "/documents":
                self._send(200, {"version": __version__, "documents": [
                    {k: v for k, v in d.items() if k != "path"} for d in list(documents.values())]})
            elif self.path == "/tools":
                self._send(200, toolkit.schemas())
            elif self.path == "/openapi.json":
                self._send(200, toolkit.openapi(base_url))
            elif self.path == "/health":
                self._send(200, {"ok": True, "version": __version__, "workspace": str(toolkit.workspace)})
            else:
                self._send(404, {"error": f"not found: {self.path}"})

        def _drain(self, length: int) -> None:
            """The body read and dropped, so the client is answered rather than cut off while it still sends."""
            while length > 0:
                b = self.rfile.read(min(length, 1 << 20))
                if not b:
                    break
                length -= len(b)

        def _document(self) -> None:
            """``POST /documents/<sha256>``: serve the document of that sha256 (Local SCALE gives the page's open graph
            to a server started without --graph). Served already, or given before and kept: served at once, the body
            unread. Else, with an empty body: 404 ``{"held": false}``, and the page sends it; with a body (the document,
            or a kg-bundle zip shipping it): kept if its sha256 is the one named, then served."""
            sha = self.path[len("/documents/"):]
            given = (self.headers.get("Content-Length") or "0").strip()
            if not (given.isascii() and given.isdigit()) or len(given.lstrip("0")) > len(str(MAX_DOCUMENT)):
                self.close_connection = True
                self._send(400, {"error": "Content-Length is not a length"})
                return
            length = int(given)
            if length > MAX_DOCUMENT:
                self.close_connection = True
                self._send(413, {"error": "document too large"})
                return
            if len(sha) != 64 or not all(c in "0123456789abcdef" for c in sha):
                self._drain(length)
                self._send(400, {"error": "name the document by its sha256 (64 lowercase hex digits)"})
                return
            into = page_toolkit.workspace / ".cache" / "served"
            from .util import ScaleError
            hit = next((d for d in list(documents.values()) if d["sha256"] == sha), None)
            try:
                if hit is None:
                    # read, written and checked before the lock the page's tool calls take: only serving takes it
                    p = _held(into, sha)
                    if p is None and not length:
                        self._send(404, {"held": False, "error": "this server does not hold that document: send it"})
                        return
                    if p is None:
                        p = receive_document(self.rfile, length, sha, into)
                        length = 0
                    with one_at_a_time:
                        hit = next((d for d in documents.values() if d["sha256"] == sha), None) \
                            or serve_one(page_toolkit, p, documents)
            except Exception as exc:  # noqa: BLE001 - said to the page; nothing of the document is sent
                print(f"scale serve: {self.path} failed: {type(exc).__name__}: {exc}", file=sys.stderr)
                self.close_connection = True
                self._send(422, {"error": str(exc) if isinstance(exc, ScaleError) else UNAVAILABLE})
                return
            self._drain(length)                 # served already: the body is not needed
            print(f"scale serve: serving {hit['name']} (sha256 {sha[:12]}…) to the graph explorer", file=sys.stderr)
            self._send(200, {k: v for k, v in hit.items() if k != "path"})

        def do_POST(self):  # noqa: N802
            if self._refused():
                return
            if self.path.startswith("/documents/"):
                self._document()
                return
            if not self.path.startswith("/tools/"):
                self._send(404, {"error": f"not found: {self.path}"})
                return
            # a length is ASCII digits only (RFC 9110: 1*DIGIT): int() also reads "1_0", "+10" and other scripts'
            # digits, and the handler would wait for a body that never comes
            given = (self.headers.get("Content-Length") or "0").strip()
            digits = given.lstrip("0") or "0"   # int() refuses more than ~4300 digits; a length that long is too large anyway
            if not (given.isascii() and given.isdigit()):
                length = -1
            elif len(digits) > len(str(MAX_BODY)):
                length = MAX_BODY + 1
            else:
                length = int(digits)
            if length < 0:
                self._send(400, {"error": "Content-Length is not a length"})
                return
            if length > MAX_BODY:
                self._send(413, {"error": "request body too large"})
                return
            raw = self.rfile.read(length) if length else b"{}"
            try:
                args = json.loads(raw or b"{}")
                if not isinstance(args, dict):
                    raise ValueError("arguments must be a JSON object")
            except ValueError as exc:
                self._send(400, {"error": f"invalid JSON arguments: {exc}"})
                return
            name, page = self.path[len("/tools/"):], self.headers.get("Origin") is not None
            if page:                    # a browser page: a reading tool, on a document served to it, by its name
                doc = documents.get(args.get("path")) if isinstance(args.get("path"), str) else None
                if name.removeprefix("scale_") not in BROWSER_TOOLS:
                    self._send(403, {"error": f"a page may not run {name} here (only the explorer's reading tools)"})
                    return
                if "graphs" in args or ("path" in args and doc is None):
                    self._send(404, {"error": "this server serves a page "
                                     + (", ".join(documents) if documents else "no document (the page gives it the one it opens)")
                                     + "; a page reads only those, by name"})
                    return
                if doc is not None:
                    args = {**args, "path": doc["path"]}
            try:
                if page:
                    with one_at_a_time:
                        result = page_toolkit.call(name, args)
                else:
                    result = toolkit.call(name, args)
            except Exception as exc:  # never drop the connection; nothing of the document is sent
                print(f"scale serve: {self.path} failed: {type(exc).__name__}", file=sys.stderr)
                self._send(503, {"error": UNAVAILABLE})
                return
            self._send(200, result)

        def log_message(self, fmt, *args):  # keep stdout clean; log to stderr
            print(f"scale serve: {fmt % args}", file=sys.stderr)

    return Handler


def serve(host: str = "127.0.0.1", port: int = 8765, workspace: str | None = None, graphs=(), origins=()) -> None:
    from .egress import EgressGate
    toolkit = ScaleToolkit(workspace=workspace, egress=EgressGate.from_env(), compact=True)
    page_toolkit = ScaleToolkit(workspace=workspace)
    documents = serve_documents(page_toolkit, graphs)
    base = f"http://{host}:{port}"
    httpd = ThreadingHTTPServer((host, port), make_handler(toolkit, base, documents=documents, page_toolkit=page_toolkit,
                                                            origins=origins, loopback_only=host in LOOPBACK))
    print(f"SCALE tools at {base}/tools (OpenAPI: {base}/openapi.json) — working directory {toolkit.workspace}", file=sys.stderr)
    if not documents:
        print("scale serve: no --graph: the graph explorer gives it the graph it opens (Local SCALE)", file=sys.stderr)
    for d in documents.values():
        print(f"scale serve: serving {d['name']} (sha256 {d['sha256'][:12]}…, {d['nodes'] + d['links']:,} records) to "
              f"the graph explorer: connect it to {base} (Local SCALE)", file=sys.stderr)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
