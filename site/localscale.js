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
// The one line the menu's Copy button gives, to paste once into a terminal: it installs uv when it is missing, SCALE as a
// uv tool (the same source as SERVE_COMMAND), and `scale-catal serve --install` (tools/autostart.py), which starts SCALE
// now and with the computer from then on. The page then connects by itself and gives the server the graph it opens
// (provide), so the reader never names a file.
const FROM = SERVE_RELEASE ? `"scale-catal>=${SERVE_RELEASE}"` : "git+https://github.com/trace-ai-org/scale";
export const SETUP = {
  unix: "command -v uv >/dev/null || { curl -LsSf https://astral.sh/uv/install.sh || wget -qO- https://astral.sh/uv/install.sh; } | sh; export PATH=\"$HOME/.local/bin:$PATH\"; "
    + `uv tool install --force --from ${FROM} scale-catal && "$(uv tool dir --bin)/scale-catal" serve --install`,
  windows: "if (-not (Get-Command uv -ErrorAction SilentlyContinue)) { irm https://astral.sh/uv/install.ps1 | iex; "
    + "$env:Path = \"$env:USERPROFILE\\.local\\bin;$env:Path\" }; "
    + `uv tool install --force --from ${FROM} scale-catal; & "$(uv tool dir --bin)\\scale-catal.exe" serve --install`,
};
export const systemOf = (ua = globalThis.navigator?.userAgent || "") => (/Windows/i.test(ua) ? "windows" : "unix");
const TERMINAL = { unix: "Terminal", windows: "PowerShell" };
const SET_UP = "SCALE is not running on this computer: copy the setup line in Local SCALE and paste it once into a terminal; this page connects as soon as SCALE starts, and by itself from then on.";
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
    this.base = ""; this.info = null; this.error = ""; this.waiting = null;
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
        : `SCALE at ${base} stopped answering: is it still running? Restart your computer, or run the setup line in Local SCALE again (by hand: ${SERVE_COMMAND}).`);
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
    const run = `Local SCALE needs ${NEEDS} (\`scale serve --graph\`); copy the setup line in Local SCALE, or start it by hand with: ${SERVE_COMMAND}`;
    return answers
      ? `Something answers at ${base} but does not let this page read it: a SCALE older than Local SCALE, one started without --allow-origin for this page, or another program. ${run}`
      : `Nothing answered at ${base} (if the browser asked whether this page may reach apps on this device, allow it). ${SET_UP} (${NEEDS}; by hand: ${SERVE_COMMAND})`;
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
    this.stopWaiting();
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
    }. Connect again to give it this one, or start it with ${SERVE_COMMAND}, FILE this bundle's zip or the document itself.`);
    err.mismatch = true;
    throw err;
  }
  // The served document of this sha256, given to the server when it does not hold it: first asked for by its sha256
  // alone (one served, or given before and kept), then sent (body(): the document's bytes, or the kg-bundle zip that
  // ships it, as a Blob or File). A server older than POST /documents keeps serving() 's message.
  async provide(sha256, body, say = () => {}) {
    try { return this.serving(sha256); } catch (err) { if (!body) throw err; }
    const at = `${this.base}/documents/${sha256}`;
    let r;
    try { r = await this.fetch(at, { method: "POST" }); } catch { throw new Error(await this.unreachable(this.base)); }
    let out = await r.json().catch(() => null);
    if (r.status === 404 && out && out.held === false) {
      const blob = await body();
      say(`Giving SCALE on this computer the document (${Math.round((blob.size || 0) / 1e6).toLocaleString()} MB)…`);
      try { r = await this.fetch(at, { method: "POST", headers: { "content-type": "application/octet-stream" }, body: blob }); }
      catch { throw new Error(`SCALE at ${this.base} stopped answering while it was given the document.`); }
      out = await r.json().catch(() => null);
    }
    if (!r.ok) {
      if (r.status === 404) return this.serving(sha256);        // an older server: no POST /documents
      throw new Error(`SCALE at ${this.base} could not take the document: ${(out && out.error) || `HTTP ${r.status}`}`);
    }
    await this.connect(this.base);
    return this.serving(sha256);
  }
  // Connects as soon as a server answers at url (after the setup line is pasted): tries every `every` ms until it does
  // or `until` ms have passed or stop() is called; resolves true when connected.
  wait(url, { every = 2000, until = 15 * 60 * 1000, sleep = (ms) => new Promise((ok) => setTimeout(ok, ms)) } = {}) {
    this.stopWaiting();
    const token = (this.waiting = {});
    return (async () => {
      for (let t = 0; t < until && this.waiting === token; t += every) {
        try { await this.connect(url); this.waiting = null; return true; } catch { await sleep(every); }
      }
      if (this.waiting === token) this.waiting = null;
      return false;
    })();
  }
  stopWaiting() { this.waiting = null; }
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
  const os = env.system || systemOf(), other = os === "windows" ? "unix" : "windows";
  box.innerHTML = `
    <p class="gx-ownkey-note">For a graph too large for this browser: SCALE on your computer answers its questions, over
      the whole document; the page still draws it here. Nothing goes anywhere but your computer; answering with a model
      still asks before records that are not public are sent to it.</p>
    ${local.base ? "" : `<div class="gx-local-setup">
      <p class="gx-ownkey-note"><b>First time on this computer?</b> Copy this line, paste it into ${TERMINAL[os]} and press
        Return. It installs SCALE once; SCALE then starts with your computer, and this page connects by itself and gives
        it the graph you open.</p>
      <pre class="gx-local-cmd" id="local-setup-line">${esc(SETUP[os])}</pre>
      <div class="gx-ownkey-footer"><button class="gx-btn gx-btn-primary" type="button" id="local-copy">Copy setup line</button>
        <button class="gx-ownkey-act" type="button" id="local-other">${other === "windows" ? "On Windows?" : "On macOS or Linux?"}</button></div>
      ${local.waiting ? `<p class="gx-ownkey-note" role="status">Waiting for SCALE to start on this computer (paste the line into ${TERMINAL[os]} and press Return)… this page connects by itself.</p>` : ""}
      <details class="gx-ownkey-note"><summary>Or start it by hand with one graph</summary>
        <pre class="gx-local-cmd">${esc(SERVE_COMMAND)}</pre>
        FILE is the bundle's zip (or the scale-catal document itself).</details>
    </div>`}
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
    local.stopWaiting();                             // connecting by hand: not to an address waited for
    try { await local.connect(to); renderMenu(box, local, env); }
    catch (err) { renderMenu(box, local, env, err.message, to); wait(to); }
    env.changed();
  };
  // after a failed Connect or a copied setup line: connect as soon as SCALE answers
  const wait = (to) => {
    if (local.waiting) return;
    const on = local.wait(to);
    renderMenu(box, local, env, note || local.error, to);
    on.then((ok) => { if (ok) { renderMenu(box, local, env); env.changed(); } else if (!box.hidden) renderMenu(box, local, env, note, to); });
  };
  const copy = box.querySelector("#local-copy");
  if (copy) copy.onclick = async () => {
    wait(url.value);                                 // first: it redraws the menu, which the feedback below is on
    const b = box.querySelector("#local-copy");
    try { await navigator.clipboard.writeText(SETUP[os]); if (b) b.textContent = "✓ Copied: paste it into " + TERMINAL[os]; }
    catch { getSelection()?.selectAllChildren(box.querySelector("#local-setup-line")); if (b) b.textContent = "Selected: copy it (Ctrl/⌘+C)"; }
  };
  const otherBtn = box.querySelector("#local-other");
  if (otherBtn) otherBtn.onclick = () => renderMenu(box, local, { ...env, system: other }, note, tried);
  box.querySelector("#local-form").onsubmit = (e) => {
    e.preventDefault();
    if (!paint().connected) connect(url.value);      // already connected to this address: nothing to do
  };
  const again = box.querySelector("#local-recheck");
  if (again) again.onclick = () => connect(local.base);
  const off = box.querySelector("#local-off");
  if (off) off.onclick = () => { local.disconnect(); renderMenu(box, local, env); env.changed(); };
}
