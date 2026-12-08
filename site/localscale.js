// Local SCALE: the reader runs SCALE on their own computer (`scale serve --graph FILE`, tools/http_server.py) and the
// page sends its tool calls there instead of to its worker. For a document larger than the browser's Python can hold:
// the page still draws windows from the bundle here, and every query, check and statistic runs over the whole document
// natively, with the same tools, the same arguments and the same results as the worker.
//
// The page sends a call here only for a document it has bound (bind), and binds one only when the server serves a file
// whose sha256 is the document's (bundle.json's scale_document.sha256, or the sha256 of a graph opened whole); a server
// that serves another document is refused with a message saying so. The address must be this computer's loopback
// (127.0.0.1, localhost, [::1]): what the page sends (a plan, a search) and what it receives (the document's rows) never
// leave the reader's machine, so a local SCALE is not a destination for the egress gate (egress.js,
// docs/private-data.md); what the page then sends to a model is gated as it always is, with the levels the server
// reports of the document's header and records.
export const DEFAULT_URL = "http://127.0.0.1:8765";
// The command the page tells the reader to run, from one fact: the first release of scale-catal whose `scale serve`
// takes --graph (and answers the explorer: CORS, the private-network preflight, GET /documents). Empty while none is
// set: release v0.4.0 refuses --graph (`uvx scale-catal` runs the latest release), so the command runs the repository's
// main branch. Once a release has it, set it here and in the commands docs/kg-bundle-format.md shows
// (tools/tests/test_local_scale.py checks them against releases/): the command then asks for that release or a later one.
export const SERVE_RELEASE = "";
export const SERVE_COMMAND = SERVE_RELEASE
  ? `uvx --from "scale-catal>=${SERVE_RELEASE}" scale-catal serve --graph FILE`
  : "uvx --from git+https://github.com/trace-ai-org/scale scale-catal serve --graph FILE";
const NEEDS = SERVE_RELEASE ? `SCALE ${SERVE_RELEASE} or later` : "a SCALE newer than release v0.4.0";
const LOOPBACK = new Set(["127.0.0.1", "localhost", "[::1]"]);
const KEY = "scale-local-url";

// The server's origin from what the reader typed, or an error: only http(s) on this computer's loopback.
export function baseOf(url) {
  let u;
  try { u = new URL(String(url || "").trim() || DEFAULT_URL); } catch { throw new Error("Give the address scale serve prints, such as http://127.0.0.1:8765."); }
  if (!["http:", "https:"].includes(u.protocol) || !LOOPBACK.has(u.hostname) || u.username || u.password)
    throw new Error("Local SCALE runs on this computer: give http://127.0.0.1:<port> or http://localhost:<port>, never another host.");
  return u.origin;
}
const short = (sha) => `${String(sha || "").slice(0, 12)}…`;

export class LocalScale {
  constructor({ fetch: f = (...a) => globalThis.fetch(...a), storage = null } = {}) {
    this.fetch = f; this.storage = storage;
    this.base = ""; this.info = null; this.error = "";
    this.bound = new Map();          // the page's file name for a document -> the name the server serves it by
  }
  get saved() { try { return this.storage?.getItem(KEY) || ""; } catch { return ""; } }
  async request(base, path, body) {
    let r;
    try {
      r = await this.fetch(base + path, body === undefined ? {} : { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
    } catch {
      // connecting (GET /documents): why, as far as the page can tell; a tool call: the server it used has gone
      throw new Error(path === "/documents" ? await this.unreachable(base)
        : `SCALE at ${base} stopped answering: is it still running? Start it again with: ${SERVE_COMMAND}`);
    }
    let out = null;
    try { out = await r.json(); } catch { /* reported below */ }
    // a server without GET /documents cannot serve the explorer: a SCALE older than Local SCALE, or another program
    if (r.status === 404 && path === "/documents")
      throw new Error(`The server at ${base} has no /documents: it is not a SCALE that serves the explorer (an older one, or another program). Local SCALE needs ${NEEDS}; start it with: ${SERVE_COMMAND}`);
    if (!r.ok) throw new Error(`SCALE at ${base}: ${(out && out.error) || `HTTP ${r.status}`}`);
    return out;
  }
  // Why a request failed, as far as the page can tell. A browser does not say why it refused a response; a request in
  // no-cors mode, which reads nothing back, still tells whether anything answers at that address.
  async unreachable(base) {
    let answers = false;
    try { await this.fetch(base + "/health", { mode: "no-cors" }); answers = true; } catch { /* nothing answers */ }
    const run = `Local SCALE needs ${NEEDS} (\`scale serve --graph\`); start it with: ${SERVE_COMMAND}`;
    return answers
      ? `Something answers at ${base} but does not let this page read it: a SCALE older than Local SCALE, one started without --allow-origin for this page, or another program. ${run}`
      : `Nothing answered at ${base} (if the browser asked whether this page may reach apps on this device, allow it). ${run}`;
  }
  // Connects to the server at url: its version and the documents it serves ({name, sha256, bytes, nodes, links, access}).
  async connect(url) {
    const base = baseOf(url);
    try {
      this.info = await this.request(base, "/documents");
    } catch (err) { this.error = err.message; throw err; }
    if (this.base !== base) this.bound.clear();
    this.base = base; this.error = "";
    try { this.storage?.setItem(KEY, base); } catch { /* not kept */ }
    return this.info;
  }
  disconnect() {
    this.base = ""; this.info = null; this.error = ""; this.bound.clear();
    try { this.storage?.removeItem(KEY); } catch { /* none */ }
  }
  // The served document whose sha256 is the one given, or an error that says what the server serves instead.
  serving(sha256) {
    const docs = this.info?.documents || [];
    const hit = sha256 && docs.find((d) => d.sha256 === sha256);
    if (hit) return hit;
    const err = new Error(`SCALE at ${this.base} does not serve this document (sha256 ${short(sha256)}): it serves ${
      docs.length ? docs.map((d) => `${d.name} (sha256 ${short(d.sha256)})`).join(", ") : "no document"
    }. Start it with ${SERVE_COMMAND}, FILE this bundle's zip or the document itself.`);
    err.mismatch = true;
    throw err;
  }
  bind(file, doc) { this.bound.set(file, doc.name); }
  holds(file) { return !!this.base && this.bound.has(file); }
  call(tool, args) { return this.request(this.base, `/tools/${encodeURIComponent(tool)}`, args || {}); }
  // The page's one route for SCALE: a tool call on a bound document goes to the server (its path the served name);
  // everything else to the worker (toWorker). A linked data file is read in the worker, without the document's rows.
  route(msg, toWorker) {
    const path = msg && msg.args && msg.args.path;
    if (msg.op === "call" && this.holds(path)) return this.call(msg.tool, { ...msg.args, path: this.bound.get(path) });
    if (msg.op === "table" && this.holds(path)) return toWorker({ ...msg, args: { ...msg.args, path: "" } });
    return toWorker(msg);
  }
}

// The menu's button, from the state alone: "Connected" (nothing to do) while connected to the address typed; "Try
// again" after an error; "Connect" otherwise (not connected, or another address typed). The page reads what a server
// can do from what it answers (GET /documents), never from its version: a checkout of main reports the version of the
// last release until the next one is built.
export function connectButton(local, typed, failed = "") {
  let at = "";
  try { at = baseOf(typed); } catch { /* not an address: Connect says why */ }
  if (failed) return { label: "Try again", connected: false };
  if (local.base && at === local.base) return { label: "✓ Connected", connected: true };
  return { label: "Connect", connected: false };
}

// The menu beside the API key: connect to a local SCALE, see what it serves, disconnect. env: { esc, changed() }.
export function renderMenu(box, local, env, note = "", tried = "") {
  const { esc } = env, docs = local.info?.documents || [];
  const mb = (n) => `${Math.round(n / 1e6).toLocaleString()} MB`;
  const typed = tried || local.base || local.saved || DEFAULT_URL;     // after an error, the address that failed
  box.innerHTML = `
    <p class="gx-ownkey-note">For a graph too large for this browser: run SCALE on your computer with the graph, and
      questions are answered there, over the whole document. The page still draws it here.</p>
    <pre class="gx-local-cmd">${esc(SERVE_COMMAND)}</pre>
    <p class="gx-ownkey-note">FILE is the bundle's zip (or the scale-catal document itself). Nothing goes anywhere but
      your computer; answering with a model still asks before records that are not public are sent to it.</p>
    ${note || local.error ? `<p class="gx-account-note gx-err" role="alert">${esc(note || local.error)}</p>` : ""}
    ${local.base ? `<div class="gx-local-on"><b>Connected</b> to ${esc(local.base)}
      ${docs.length ? `<ul>${docs.map((d) => `<li>${esc(d.name)} · ${(d.nodes + d.links).toLocaleString()} records · ${mb(d.bytes)}
        · <span title="sha256 ${esc(d.sha256)}">${esc(short(d.sha256))}</span></li>`).join("")}</ul>` : "<p>It serves no document: start it with --graph FILE.</p>"}</div>` : ""}
    <form class="gx-ownkey-form" id="local-form" aria-label="Connect to SCALE on this computer">
      <label>Address<input type="text" id="local-url" autocomplete="off" spellcheck="false" value="${esc(typed)}"></label>
      <button class="gx-btn" type="submit" id="local-go"></button>
    </form>
    ${local.base ? `<div class="gx-ownkey-footer"><button class="gx-ownkey-act" type="button" id="local-recheck" title="Read again what the server serves (after restarting it with another file)">Check again</button>
      <button class="gx-ownkey-act" type="button" id="local-off">Disconnect: answer in this browser</button></div>` : ""}`;
  const url = box.querySelector("#local-url"), go = box.querySelector("#local-go");
  let failed = note || local.error;
  const paint = () => {
    const s = connectButton(local, url.value, failed);
    go.textContent = s.label;
    go.classList.toggle("gx-btn-primary", !s.connected);
    go.classList.toggle("gx-local-done", s.connected);
    go.setAttribute("aria-disabled", String(s.connected));
    return s;
  };
  paint();
  url.oninput = () => { failed = ""; paint(); };
  const connect = async (to) => {
    try { await local.connect(to); renderMenu(box, local, env); }
    catch (err) { renderMenu(box, local, env, err.message, to); }
    env.changed();
  };
  box.querySelector("#local-form").onsubmit = (e) => {
    e.preventDefault();
    if (!paint().connected) connect(url.value);      // already connected to this address: nothing to do
  };
  const again = box.querySelector("#local-recheck");
  if (again) again.onclick = () => connect(local.base);
  const off = box.querySelector("#local-off");
  if (off) off.onclick = () => { local.disconnect(); renderMenu(box, local, env); env.changed(); };
}
