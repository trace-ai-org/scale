// The graph explorer. Pick a graph of this repository (data/graphs.json, written by `scale site build`) or open a file:
// the whole graph is drawn by a force layout (circle area by connectivity, colour by label), its labels and
// relationship types filter it, and a node's properties, evidence and neighbours show on the right. "Search by asking"
// lists the evidence that matches; signed in, the SCALE service answers in words by SCALE's query-graph skill, within
// its own budget. A reader may instead give their own API key (Anthropic, OpenAI or another provider): the page then calls that
// provider's API itself (the key goes nowhere else) and runs the model's query plans here, by the same skill. Curating needs the service.
// Search, query plans and descriptions run SCALE's own code in a worker (worker.js).
import { readBundle, readBundleDocument, streamDocument, documentFits, notAnsweredHere, outOfMemory } from "./bundle.js";
import { closedLevels, openness, todayISO, gate as egressGate, approve as egressApprove } from "./egress.js";
import { addSource, labs, privateGraphIn, readZip } from "./addsource.js";
import { questionsFor, verifyQuestions } from "./questions.js";
import { privateCopies } from "./privatecopy.js";
import { makeFacts, factsView, recordFile } from "./facts.js";
import { LocalScale, renderMenu as localMenu } from "./localscale.js";
import { draw as drawChart, specFrom, choices, csvHeader, sha256Hex, digestCheck, splitFacets, targetOf, shown as shownValue } from "./analyze.js";
const $ =(id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
// a single ~ is literal: an id shortened with ~ (~us1681751a/...) or "~250 °C" is never a strikethrough (marked reads
// ~a~ as one); ~~ and code spans are left as written
const tildes = (s) => s.split(/(`+[^`]*`+)/).map((x, i) => (i % 2 ? x : x.replace(/(?<![~\\])~(?!~)/g, "\\~"))).join("");
const md = (s) => DOMPurify.sanitize(marked.parse(tildes(String(s || ""))));
const KIND_PALETTE = ["#5b8def", "#f59e0b", "#10b981", "#ef4444", "#8b5cf6", "#06b6d4", "#f43f5e", "#84cc16", "#0ea5e9", "#d946ef", "#fbbf24", "#22c55e"];
const EDGE_PALETTE = ["#7c3aed", "#0891b2", "#ea580c", "#16a34a", "#db2777", "#0284c7", "#ca8a04", "#9333ea", "#0d9488", "#dc2626", "#65a30d", "#2563eb"];
const NODE_R_MIN = 7, NODE_R_MAX = 40, NODE_R_STEP = 3.3;   // a node's radius from its own links only
const BIG_GRAPH = 400;            // past this, names hide when seen from far (arrowheads stay)
const HUGE_GRAPH = 1000;          // past this, the layout runs in slices
const CANVAS_GRAPH = 10000;       // past this, drawn on a canvas and laid out off the page's thread (layout.js)
const DRAW_DEFAULT = 30000;       // a bundle's window: how many records, until the reader sets another
const FAR_ZOOM = 0.6;
const LABELS_AUTO_MAX = 400;      // relationship names shown by default up to this many links
const PROVENANCE_KIND = "Source", PROVENANCE_EDGE = "REPORTED_IN";   // hidden until asked for, as the evidence is on each node

const STEWARD_EDGE = "PARTICIPATES_IN";
// Whose graph it is, not what it says: the project and institutions its stewardship names (a local graph's my-project and
// my-lab), when nothing but each other links to them. Hidden until asked for, by their label or link type.
function stewardRecords(doc) {
  const named = new Set();
  for (const st of [doc.graph?.stewardship, ...[...doc.nodes, ...doc.links].map((r) => r.props?.stewardship)])
    if (st && typeof st === "object") for (const id of [st.project, ...[st.contributed_by || []].flat()]) if (id) named.add(id);
  const linked = new Set();
  for (const e of doc.links) if (named.has(e.source) !== named.has(e.target)) linked.add(e.source).add(e.target);
  return new Set([...named].filter((id) => !linked.has(id)));
}

let G = null;                     // the graph: {entry, doc, byId, out, inn, labels, rels, sha, props}
let manifest = [];
let folded = false;               // the open graph's facts are folded under its row (its caret)
const kindColour = new Map(), edgeColour = new Map();
const S = {                       // what the canvas shows
  kind: null, rel: null, sources: false, hidden: new Set(), extra: new Set(), match: null,
  selected: null, layout: "force", linkLabels: "auto", viewMoved: false,
  sim: null, zoom: null, settleGen: 0, pos: new Map(), nodes: [], links: [], degree: new Map(), minDeg: 0, maxDeg: 0, draw: null,
};

// ------------------------------------------------------------------------------------------ the worker (SCALE)
const worker = new Worker("worker.js");
const pending = new Map();
let seq = 0, pythonReady = false;
worker.onmessage = (e) => {
  const m = e.data;
  if (m.status) {
    pythonReady = m.status === "ready";
    status(pythonReady ? (G && G.loaded ? ready() : "SCALE is ready in this browser.") : m.status);
    return;
  }
  const p = pending.get(m.id);
  if (!p) return;
  pending.delete(m.id);
  m.ok ? p.resolve(m.result) : p.reject(new Error(m.error));
};
const toWorker = (msg) => new Promise((resolve, reject) => { const id = ++seq; pending.set(id, { resolve, reject }); worker.postMessage({ id, ...msg }); });
// SCALE on the reader's computer (localscale.js), when connected: a tool call on a document it serves goes there
const local = new LocalScale({ storage: (() => { try { return localStorage; } catch { return null; } })() });
const rpc = (msg) => local.route(msg, toWorker);
const scale = (tool, args) => rpc({ op: "call", tool, args: { ...args, ...(tool === "describe" ? {} : { path: G.file }) } });
const status = (t) => { $("status").textContent = t; };
const ready = () => "Search, queries and answers run in this browser.";

// ------------------------------------------------------------------------------------------ the graphs rail
// Two facts of a graph, never mixed (docs/data.md). Its ORIGIN, where it comes from, is the badge beside its title
// in the rail: the shared commons, an example the site ships, or a graph made or opened in
// this browser. Its VISIBILITY, who may read it, is the details' Visibility (and the Curate a source picker): the
// strictest access of its header and records, as the egress gate reads it (closedLevels), whatever its origin; a
// document the page cannot read is Private, unverified, as the gate fails closed.
const ORIGINS = {
  commons: { label: "Commons", colour: "var(--green)", tip: "Origin: the shared Catal-Commons graph, each source reviewed before it joined" },
  example: { label: "Example", colour: "var(--blue)", tip: "Origin: an example graph this site ships" },
  local: { label: "Local", colour: "var(--violet)", tip: "Origin: a graph made or opened in this browser (a source you added, a paper you curated, a file you opened)" },
};
function originKey(e) {
  const from = e.from || "";
  if (labOf(e) || (own && own.entry === e)) return "local";
  if (e.id === "catal-commons" || from === "graphs/catal-commons") return "commons";
  return /^(graphs|examples|domain)(\/|$)/.test(from) ? "example" : "local";
}
const synthetic = (e) => e.data_status === "synthetic_example" || /^domain(\/|$)/.test(e.from || "");
const SYNTHETIC_TIP = "Synthetic: made up to show the format, not evidence about the world";
// [label, colour, tooltip, key] of a graph's origin; a synthetic example says so in its tooltip
function originOf(e) {
  const k = originKey(e), O = ORIGINS[k];
  return [O.label, O.colour, O.tip + (synthetic(e) ? ` · ${SYNTHETIC_TIP}` : ""), k];
}
// the origin's badge
const originBadge = (e) => {
  const [label, , tip] = originOf(e);
  return `<span class="gx-graph-scope" title="${esc(tip)}">${esc(label)}</span>`;
};
const icon = (d) => `<svg class="gx-vis-icon" viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${d}</svg>`;
const GLOBE = icon(`<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/>`);
const PEOPLE = icon(`<circle cx="9" cy="8" r="3"/><path d="M3 20a6 6 0 0 1 12 0"/><circle cx="17" cy="9" r="2.5"/><path d="M16 14.2a5 5 0 0 1 5 5.8"/>`);
const LOCK = icon(`<rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>`);
const SCOPE_TIP = "; the strictest access of the graph's header and records";
const VISIBILITY = {
  public: ["Public", GLOBE, `Access: anyone may read it (public)${SCOPE_TIP}`],
  consortium: ["Consortium", PEOPLE, `Access: any institution in a project of the graph (consortium)${SCOPE_TIP}`],
  project: ["Team", PEOPLE, `Access: the members of the graph's project (project)${SCOPE_TIP}`],
  institution: ["Private", LOCK, `Access: the contributing institutions only, your lab (institution, or embargoed until its date)${SCOPE_TIP}`],
  unverified: ["Private (unverified)", LOCK, "Access unverified: the page cannot read this graph's access, so it is treated as Private"],
};
const accessCache = new WeakMap();
function docOf(e) {
  const L = labOf(e);
  if (L) return L.doc;
  if (own && own.entry === e) { try { return own.doc || (own.doc = JSON.parse(own.text)); } catch { return null; } }
  const B = G && (G.base || G);
  return B && B.entry === e ? B.doc : null;
}
// who may read a graph: public, consortium, project, institution (an active embargo reads as institution), or
// unverified when its document is not at hand
function accessKey(e) {
  const doc = docOf(e);
  if (!doc) return "unverified";
  if (!accessCache.has(doc)) accessCache.set(doc, closedLevels(doc).at(-1) || "public");
  return accessCache.get(doc);
}
const visibilityOf = (e) => VISIBILITY[accessKey(e)];
const visibilityText = (e) => { const [label, ic, tip] = visibilityOf(e); return `<span class="gx-vis" title="${esc(tip)}">${ic}${esc(label)}</span>`; };
// every graph of this browser has Contribute, except a bundle's window or display graph, which is not the bundle's
// scale-catal document; only one whose every record is public goes to catal-commons, a public repository, so a private
// one is contributed as a public copy its reader makes (contribute)
const canOffer = (e) => originKey(e) === "local" && !e.windowed && !e.noDocument;
const canContribute = (e) => canOffer(e) && accessKey(e) === "public";
const CARET = `<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 6 L15 12 L9 18"/></svg>`;

// ------------------------------------------------------------------------------------------ curating a source
const SERVICE = (window.SCALE_SERVICE_URL || "").replace(/\/$/, "");
let token = "", login = "";
// Signing in is one transaction, kept in this tab: a random nonce, where it was started (the toolbar, Curate, a search)
// and an expiry. The service carries the nonce and this page's address, its fragment (#g=…, the graph open) included,
// through GitHub and back; a token is taken only with the nonce this tab is waiting for, so a sign-in started anywhere
// else (someone's link, another tab, an abandoned one) never signs this tab in.
const SIGNIN = "scale-signin";
function signIn(from) {
  const n = Array.from(crypto.getRandomValues(new Uint8Array(18)), (b) => b.toString(16).padStart(2, "0")).join("");
  if (!store.set(SIGNIN, JSON.stringify({ n, from, exp: Date.now() + 15 * 60e3 }))) {
    const note = "Signing in needs this site's storage in your browser, which keeps the sign-in to this tab; allow it and try again.";
    return from === "curate" ? curateAccount(note) : accountMenu(note);
  }
  const back = location.origin + location.pathname + location.search + location.hash;
  location.assign(`${SERVICE}/auth/login?return=${encodeURIComponent(back)}&nonce=${n}`);
}
// every sign-in link carries data-signin="<where>"; caught before any menu stops the click
document.addEventListener("click", (e) => {
  const a = e.target.closest?.("[data-signin]");
  if (!a) return;
  e.preventDefault(); e.stopPropagation();
  signIn(a.dataset.signin);
}, true);
function readSignIn() {                          // the service returns from GitHub with #token=…&nonce=… (or why not)
  const p = new URLSearchParams(location.hash.slice(1));
  if (!p.has("token") && !p.has("signin")) return;
  const got = p.get("token"), why = p.get("signin"), n = p.get("nonce");
  for (const k of ["token", "signin", "login", "nonce"]) p.delete(k);
  history.replaceState(null, "", location.pathname + location.search + (p.toString() ? `#${p}` : ""));
  let tx = null;
  try { tx = JSON.parse(store.take(SIGNIN) || "null"); } catch { /* not a transaction */ }
  if (!tx || !n || tx.n !== n || !(tx.exp > Date.now())) {
    setTimeout(() => accountMenu("That sign-in was not started in this tab, or it took too long, so it was not used. Sign in again here."), 0);
    return;
  }
  if (got) { token = got; store.set("scale-token", token); }
  const note = why === "not-allowed" ? "This GitHub account is not admitted by the service yet; ask a maintainer to add it."
    : why ? "GitHub sign-in failed; try again." : "";
  if (tx.from === "curate") setTimeout(() => (why ? (openCurate(), curateAccount(note)) : openCurate()), 0);
  else if (why) setTimeout(() => accountMenu(note), 0);
}
function signOut() {
  token = ""; login = ""; store.set("scale-token", "");
  renderAccount();
  if (!$("account-menu").hidden) accountMenu();      // an open menu offers sign-in again, not the account just left
  if ($("curate-dialog").open) curateAccount();
}
// The toolbar's account: "Sign in" with GitHub, or the reader's avatar and login with a menu (what the service allows
// today, sign out). Without a service the button says why sign-in is not available yet.
let me = null;
async function renderAccount() {
  const btn = $("account-btn"), label = $("account-label");
  btn.hidden = !SERVICE;                          // nothing to sign in to without the service
  btn.classList.remove("is-signed-in");
  btn.querySelector("img")?.remove();
  btn.querySelector("svg").removeAttribute("hidden");
  if (!SERVICE || !token) { me = null; label.textContent = "Sign in"; btn.title = SERVICE ? "Sign in with GitHub" : "Sign-in opens once the SCALE service is running"; return; }
  try { me = await call("GET", "/me"); } catch { return; }       // a 401 signs out in call()
  login = me.login;
  const img = Object.assign(document.createElement("img"), { src: `https://github.com/${encodeURIComponent(me.login)}.png?size=64`, alt: "", className: "gx-avatar" });
  img.onerror = () => img.remove();
  btn.querySelector("svg").setAttribute("hidden", "");
  btn.prepend(img);
  btn.classList.add("is-signed-in");
  label.textContent = me.login;
  btn.title = `Signed in with GitHub as ${me.login}`;
}
function accountMenu(note = "") {
  const box = $("account-menu"), warn = note ? `<p class="gx-account-note gx-err">${esc(note)}</p>` : "";
  const open = `<p class="gx-account-note gx-subtle">Viewing, filtering and searching the graphs need no account.</p>`;
  if (!SERVICE) box.innerHTML = `<p class="gx-account-note">Sign-in with GitHub opens once the SCALE service is running; curating will
    need it.</p>${open}`;
  else if (!me) box.innerHTML = `${warn}<p class="gx-account-note">Curating a source needs a GitHub sign-in, as do contributing it to
    catal-commons and having questions answered in words. Free: the service reads only your GitHub login, never your
    repositories.</p>${open}
    <a class="gx-btn gx-btn-primary gx-account-go" href="#" role="button" data-signin="toolbar">Continue with GitHub</a>`;
  else box.innerHTML = `${warn}<p class="gx-account-note">Signed in as <b>${esc(me.login)}</b><br><span class="gx-subtle">${
    me.tokens_left_today === 0 ? "The service's budget for today is spent." : "Curating and questions are open to you today."}</span></p>
    <a class="gx-menu-item" href="https://github.com/${encodeURIComponent(me.login)}" target="_blank" rel="noopener">Your GitHub profile</a>
    <button class="gx-menu-item" type="button" id="account-board">Contributors to catal-commons</button>
    <button class="gx-menu-item" type="button" id="account-signout">Sign out</button>`;
  $("account-signout")?.addEventListener("click", signOut);
  $("account-board")?.addEventListener("click", () => $("board-open")?.click());
  box.hidden = false;
  $("account-btn").setAttribute("aria-expanded", "true");
}
async function call(method, path, body, headers = {}) {
  if (!SERVICE) throw new Error("the curation service is not configured (site/config.js)");
  const h = { ...headers };
  if (token) h.Authorization = `Bearer ${token}`;
  if (body !== undefined && !(body instanceof Blob)) { h["Content-Type"] = "application/json"; body = JSON.stringify(body); }
  const r = await fetch(SERVICE + path, { method, headers: h, body });
  const data = await r.json().catch(() => ({}));
  if (r.status === 401) { signOut(); }
  if (!r.ok) throw Object.assign(new Error(data.error || `the service answered ${r.status}`), { status: r.status });
  return data;
}
// Who curates: the reader's own key, in this browser, when one is set (as questions are answered); else the service,
// with a GitHub sign-in. The dialog's terms say which, for the provider and model that will read the source.
const SERVICE_TERMS = $("curate-terms").innerHTML;
const curateMode = () => ownKey ? "own" : SERVICE ? "service" : "";
function curateTerms() {
  const own = curateMode() === "own";
  $("curate-terms").innerHTML = own ? `
    <li><b>Private.</b> The PDF is read in your browser, and the graph opens here for you alone.</li>
    <li><b>Read by a model.</b> Its text goes to ${esc(providerName())} (${esc(modelLabel())}) with your key, and to no one else.</li>` : SERVICE_TERMS;
  $("curate-details").hidden = own;
}
async function curateAccount(note = "") {
  const el = $("curate-account");
  const warn = note ? `<span class="gx-err">${esc(note)}</span>` : "";
  curateTerms();
  if (curateMode() === "own") {
    el.innerHTML = warn;                                  // the key is the toolbar's: nothing to say about it here
    syncCurate();
    return;
  }
  if (!SERVICE) {
    el.innerHTML = `<span class="gx-warn">Set your API key to curate in this browser.</span>
      <button type="button" class="gx-btn gx-btn-tiny gx-btn-primary" id="curate-key">Set an API key</button>${warn}`;
    $("curate-key").onclick = () => { $("curate-dialog").close(); openOwnKeyMenu(); };
    syncCurate();
    return;
  }
  if (!token) {
    el.innerHTML = `<a class="gx-btn gx-btn-primary" id="curate-signin" href="#" role="button" data-signin="curate">Sign in with GitHub</a>
      <span class="gx-subtle">Free; the service needs only your login.</span>${warn}`;
    syncCurate();
    return;
  }
  try {
    const me = await call("GET", "/me");
    login = me.login;
    el.innerHTML = `<span>Signed in as <b>${esc(me.login)}</b></span><span class="gx-subtle">· ${esc(me.model || "")}</span>`
      + `${me.tokens_left_today === 0 ? `<span class="gx-err">· the service's budget for today is spent</span>` : ""}`
      + `<button type="button" class="gx-btn gx-btn-tiny" id="curate-signout">Sign out</button>${warn}`;
    $("curate-signout").onclick = signOut;
    syncCurate();
  } catch { /* curateAccount ran again on 401 */ }
}
async function openCurate() {
  if (!curating && $("curate-dialog").classList.contains("is-done")) curateReset();
  if (!$("curate-dialog").open) $("curate-dialog").showModal();
  curateAccount();
  if (curateMode() !== "service") { $("curate-schema").textContent = ""; return; }
  try {
    const h = await call("GET", "/health");
    $("curate-schema").textContent = `Curated under SCALE Catalysis, schema scale-catal v${h.schema_version} (scale-catal ${h.scale_catal}).`;
    $("curate-keep-row").hidden = !h.keeps_texts;
    if (h.contact) $("curate-contact").innerHTML = `A rights holder can ask for a source's records or kept copy to be removed: <a href="mailto:${esc(h.contact)}">${esc(h.contact)}</a>.`;
    if (h.keeps_texts && token) showKept();
    // with an inbox, Claude Code curates on the service's own computer, in turn with the other sources sent
    if (h.inbox) $("curate-time").textContent = "Claude Code curates each source on the service's computer, in turn with the others sent, which can take an hour; you can close the page and come back.";
    if (h.inbox && token) showInbox();
  } catch (e) { $("curate-schema").innerHTML = `<span class="gx-err">The service did not answer: ${esc(e.message)}</span>`; }
}
// The leaderboard: catal-commons' contributors ranked by their score, the sum of the points of each paper they
// added (tools/commons.py, points and SCORING); the nodes, rels and props are shown, not scored. The site's copy is data/leaderboard.json, the service's /leaderboard.
let boardData = null, boardTab = "contributors";
const BOARD_TOP = 20;
const num = (x) => Number(x || 0).toLocaleString();
// the rules in reading order (the published file sorts them by name); one not named here comes last
const HOW = ["score", "1 point", "facts", "completeness", "example", "counted", "nodes, rels, props", "recent"];
const howAt = (k) => (HOW.includes(k) ? HOW.indexOf(k) : HOW.length);
const score1 = (s) => Number(s || 0).toLocaleString(undefined, { minimumFractionDigits: 1, maximumFractionDigits: 1 });
// a paper's points in words, on its score: what they come from
const pointsOf = (c) => `${num(c.facts)} facts, completeness ${Number(c.completeness || 0).toFixed(2)}`;
// a contributed source: its title, and its DOI or patent number as a link to it
function boardSource(c) {
  const link = /^https?:\/\//.test(c.url || "") ? `<a href="${esc(c.url)}" target="_blank" rel="noopener">${esc(c.ref || c.url)}</a>` : "";
  return `<span title="${esc(c.source)}">${esc(c.title || c.source)}</span>${link}`;
}
// one contributor: a row of the table (rank, user, nodes, rels, props, score), which opens their sources below it
function boardRow(r) {
  const mine = login && r.github.toLowerCase() === login.toLowerCase();
  const sources = (r.contributions || []).map((c) => `<tr><td>${boardSource(c)}</td><td>${esc(c.added)}</td>
    <td>${num(c.nodes)}</td><td>${num(c.rels)}</td><td>${num(c.props)}</td><td title="${esc(pointsOf(c))}">${score1(c.score)}</td></tr>`).join("");
  return `<tr class="gx-board-row${mine ? " is-me" : ""}" tabindex="0" aria-expanded="false" title="Show their sources">
      <td class="gx-board-rank">${esc(r.rank)}</td>
      <td class="gx-board-who"><a href="https://github.com/${esc(r.github)}" target="_blank" rel="noopener"><img src="https://github.com/${esc(r.github)}.png?size=40" alt="" loading="lazy">${esc(r.github)}</a>${mine ? ` <span class="gx-board-you">you</span>` : ""}</td>
      <td>${num(r.nodes)}</td><td>${num(r.rels)}</td><td>${num(r.props)}</td>
      <td class="gx-board-score" title="${esc(boardData.formula || "")}">${score1(r.score)}</td></tr>
    <tr class="gx-board-more" hidden><td colspan="6"><table class="gx-board-sources"><tr><th>Source</th><th>Merged</th><th>Nodes</th><th>Rels</th><th>Props</th><th>Score</th></tr>${sources}</table></td></tr>`;
}
function drawBoard() {
  const rows = boardData[boardTab] || [];
  if (!rows.length) {
    $("board").innerHTML = `<p class="gx-muted">${boardTab === "recent" ? "Nothing that counts here was merged in the last 90 days." : "No source that counts here is merged yet: the first one you contribute that is not open access puts you at the top."}</p>`;
    return;
  }
  const top = rows.slice(0, BOARD_TOP);
  const me = login && rows.find((r, i) => i >= BOARD_TOP && r.github.toLowerCase() === login.toLowerCase());
  $("board").innerHTML = `<p class="gx-board-formula">Score = ${esc(boardData.formula || "")}</p>
    <table class="gx-board-table"><thead><tr><th class="gx-board-rank">#</th><th class="gx-board-who">User</th><th>Nodes</th><th>Rels</th><th>Props</th><th>Score</th></tr></thead>
    <tbody>${top.map(boardRow).join("")}${me ? `<tr class="gx-board-gap"><td colspan="6">…</td></tr>${boardRow(me)}` : ""}</tbody></table>`
    + (rows.length > BOARD_TOP && !me ? `<p class="gx-subtle">${rows.length - BOARD_TOP} more contributors.</p>` : "");
  $("board").querySelectorAll("tr.gx-board-row").forEach((row) => {
    const toggle = (e) => {
      if (e.target.closest("a")) return;
      const more = row.nextElementSibling, open = more.hidden;
      more.hidden = !open; row.setAttribute("aria-expanded", String(open));
    };
    row.onclick = toggle;
    row.onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggle(e); } };
  });
}
document.querySelectorAll(".gx-board-tab").forEach((b) => (b.onclick = () => {
  boardTab = b.dataset.board;
  document.querySelectorAll(".gx-board-tab").forEach((x) => x.classList.toggle("is-on", x === b));
  if (boardData) drawBoard();
}));
$("board-open").onclick = async () => {
  $("board-dialog").showModal();
  try {
    try { boardData = await call("GET", "/leaderboard"); } catch { boardData = await (await fetch("data/leaderboard.json")).json(); }
    const s = boardData.scoring || {};
    $("board-how").innerHTML = Object.entries(s).sort(([a], [b]) => howAt(a) - howAt(b)).map(([k, v]) => `<dt>${esc(k.replace(/_/g, " "))}</dt><dd>${esc(v)}</dd>`).join("");
    drawBoard();
  } catch { $("board").innerHTML = `<p class="gx-muted">The leaderboard is published with the site.</p>`; }
};
$("board-curate").onclick = () => { $("board-dialog").close(); addUI.open(); };
// The sources the service keeps because this reader agreed, each with a way to withdraw.
async function showKept() {
  try {
    const r = await call("GET", "/kept");
    $("curate-kept").innerHTML = (r.kept || []).length ? `<details><summary>Sources kept with your agreement (${r.kept.length})</summary><ul>${r.kept.map((k) =>
      `<li>${esc(k.title || k.doi || k.sha256.slice(0, 12))} <button type="button" class="gx-btn gx-btn-tiny" data-forget="${esc(k.sha256)}">Withdraw</button></li>`).join("")}</ul></details>` : "";
    $("curate-kept").querySelectorAll("[data-forget]").forEach((b) => (b.onclick = async () => {
      b.disabled = true;
      try { await call("POST", "/kept/forget", { sha256: b.dataset.forget }); showKept(); } catch (e) { b.disabled = false; alert(e.message); }
    }));
  } catch { $("curate-kept").innerHTML = ""; }
}
// The sources this reader sent to the inbox, each with its state; a curated one opens again, with its receipt.
async function showInbox() {
  try {
    const jobs = ((await call("GET", "/inbox")).jobs || []).slice(0, 10);
    const open = jobs.some((j) => !["done", "failed"].includes(j.state));
    $("curate-inbox").innerHTML = jobs.length ? `<details${open ? " open" : ""}><summary>Your sources in the inbox (${jobs.length})</summary><ul>${jobs.map((j) =>
      `<li>${esc(j.filename || j.doi || j.id.slice(0, 8))} · ${esc(j.state)} <button type="button" class="gx-btn gx-btn-tiny" data-follow="${esc(j.id)}">${j.state === "done" ? "Open" : "Follow"}</button></li>`).join("")}</ul></details>` : "";
    $("curate-inbox").querySelectorAll("[data-follow]").forEach((b) => (b.onclick = () => { $("curate-job").hidden = false; followJob(b.dataset.follow, true); }));
  } catch { $("curate-inbox").innerHTML = ""; }
}
// One drop zone: the source's PDF.
// Curate is grey until there is something to curate: a PDF, the statement ticked, a key (or a service sign-in), and
// no curation under way.
function syncCurate() {
  const mode = curateMode();
  $("curate-start").disabled = curating || !$("curate-pdf").files[0] || !$("curate-attest").checked
    || !mode || (mode === "service" && !token);
}
$("curate-attest").addEventListener("change", syncCurate);
const pdfName = () => { const f = $("curate-pdf").files[0]; $("curate-pdf-name").textContent = f ? f.name : "Drop a PDF here, or choose one (several files, or a table, go to the batch)"; $("curate-drop").classList.toggle("has-file", !!f); $("curate-attest-row").hidden = !f; syncCurate(); };
const onePaper = (fs) => fs.length === 1 && (fs[0].type === "application/pdf" || /\.(pdf|txt)$/i.test(fs[0].name));
function curateOrAdd(fs) {                       // a single paper stays here; anything else is a batch for Curate a source
  if (!fs.length || onePaper(fs)) return false;
  if (curating) { status("A curation is under way here: add the other files when it ends."); return true; }
  $("curate-dialog").close();
  addUI.take(fs);
  return true;
}
$("curate-pdf").onchange = () => { const fs = [...$("curate-pdf").files]; if (curateOrAdd(fs)) { $("curate-pdf").value = ""; return; } pdfName(); };
for (const ev of ["dragenter", "dragover"]) $("curate-drop").addEventListener(ev, (e) => { e.preventDefault(); $("curate-drop").classList.add("over"); });
for (const ev of ["dragleave", "drop"]) $("curate-drop").addEventListener(ev, () => $("curate-drop").classList.remove("over"));
$("curate-drop").addEventListener("drop", (e) => {
  e.preventDefault();
  const fs = [...(e.dataTransfer?.files || [])];
  if (curateOrAdd(fs)) return;
  const f = fs[0];
  if (f) { const dt = new DataTransfer(); dt.items.add(f); $("curate-pdf").files = dt.files; pdfName(); }
});
async function startCuration(again = false) {
  if (curateMode() === "own") return curateOwnKey();
  const job = $("curate-job");
  job.hidden = false;
  try {
    if (!token) throw new Error("sign in with GitHub first");
    const f = $("curate-pdf").files[0];
    if (!f) throw new Error("give the source's PDF");
    if (!$("curate-attest").checked) throw new Error("tick the statement that you have lawful access to this PDF");
    const keep = !$("curate-keep-row").hidden && $("curate-keep").checked;
    const q = new URLSearchParams({ ...(again ? { again: "1" } : {}), ...(keep ? { keep: "1" } : {}), filename: f.name, attest: "1" });
    const res = await call("POST", `/jobs?${q}`, f, { "Content-Type": "application/pdf" });
    if (res.known) { showKnown(res.known); return; }
    curating = true; syncCurate();
    await followJob(res.job, !!res.inbox);
  } catch (e) { job.innerHTML = `<span class="gx-err">${esc(e.message)}</span>`; }
  curating = false; syncCurate();
}
$("curate-start").onclick = () => startCuration();
// Curating with the reader's own key, all in this browser: pdf.js reads the PDF's text layer page by page, SCALE starts
// the source's folder in Pyodide (scale source start), and the model fills the graph by
// the curate-corpus skill with scale.curation_tools (the service's own tools), through modelLoop, until it calls done.
// The graph then opens on the canvas, as one the service curated would, without a receipt: it is the reader's.
const PDFJS = "https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/";
const PDFJS_SRI = { "pdf.min.js": "sha384-/1qUCSGwTur9vjf/z9lmu/eCUYbpOTgSjmpbMQZ1/CtX2v/WcAIKqRv+U1DUCG6e",
  "pdf.worker.min.js": "sha384-SnzOobpRMLXZ52iJvZm/C0fYw0OQemTXzTjIsdsfMcrCtCEe9qgzxTd3RSklO5x2" };
let pdfjs = null;
function loadPdfjs() {                                     // loaded when first needed, each file checked against its digest
  pdfjs ||= new Promise((resolve, reject) => {
    const el = Object.assign(document.createElement("script"), { src: PDFJS + "pdf.min.js", integrity: PDFJS_SRI["pdf.min.js"], crossOrigin: "anonymous" });
    el.onload = async () => {
      try {
        const w = await fetch(PDFJS + "pdf.worker.min.js", { integrity: PDFJS_SRI["pdf.worker.min.js"] });
        window.pdfjsLib.GlobalWorkerOptions.workerSrc = URL.createObjectURL(new Blob([await w.text()], { type: "text/javascript" }));
        resolve(window.pdfjsLib);
      } catch (err) { reject(err); }
    };
    el.onerror = () => reject(new Error("pdf.js could not be loaded"));
    document.head.append(el);
  });
  pdfjs.catch(() => { pdfjs = null; });
  return pdfjs;
}
async function plainText(file) {                          // a text file: its form feeds are its pages
  const pages = (await file.text()).split("\f");
  const text = pages.map((p, i) => `[page ${i + 1}]\n${p.trim()}\n\n`).join("");
  return { text, pages: pages.length, chars: pages.join("").trim().length };
}
async function fileSha256(file) {
  try { return [...new Uint8Array(await crypto.subtle.digest("SHA-256", await file.arrayBuffer()))].map((b) => b.toString(16).padStart(2, "0")).join(""); } catch { return ""; }
}
let paper = null;                                          // the publication curated in this page, for Curate a source
// What the source is, before it is curated: its DOI as printed on its first pages (the article's own, in its header or
// footer, most often after doi.org/ or "DOI"), confirmed by Crossref when the title Crossref gives is printed there too.
// Only the DOI is sent, to Crossref; the paper's text never leaves the page. Without a confirmed DOI, the model is asked
// to fill the Source from the title page (curate.py's brief), and Contribute warns.
const DOI_RE = /\b(10\.\d{4,9}\/[^\s"<>]+)/gi;
function doiCandidates(text) {
  const head = text.split(/\[page 3\]/)[0];      // the first two pages
  const seen = new Map();
  for (const m of head.matchAll(DOI_RE)) {
    const doi = m[1].replace(/[.,;:)\]}>'"]+$/, "").toLowerCase();
    const before = head.slice(Math.max(0, m.index - 12), m.index).toLowerCase();
    const score = (seen.get(doi) || 0) + 1 + (/doi\.org\/$|doi:?\s*$/.test(before) ? 2 : 0);
    seen.set(doi, score);
  }
  return [...seen.entries()].sort((a, b) => b[1] - a[1]).map(([d]) => d).slice(0, 3);
}
const letters = (s) => String(s || "").toLowerCase().replace(/[^a-z0-9]+/g, "");
async function crossrefRecord(doi) {               // Crossref's answer for a DOI, as text (only the DOI is sent); null
  try {                                            // when offline, blocked or unknown
    const ctl = new AbortController(), t = setTimeout(() => ctl.abort(), 10000);
    const r = await fetch(`https://api.crossref.org/works/${encodeURIComponent(doi)}`, { signal: ctl.signal, headers: { Accept: "application/json" } });
    clearTimeout(t);
    return r.ok ? await r.text() : null;
  } catch { return null; }
}
// The Crossref records of a graph's sources, {doi: Crossref's answer}, for the contribution (tools/commons.py
// contribution): a source Crossref records in the public domain or under CC BY for its published text keeps its quotes,
// and the intake reads the record again before folding it in. Only the DOIs are sent, four at a time; a source without
// a DOI, or one Crossref does not answer for, is left out, and its quotes are withheld. A DOI as rights.doi_of reads it.
const DOI_IN = /10\.\d{4,9}\/\S+/;
async function licenceRecords(doc) {
  const doiOf = (p) => [p?.doi, p?.identifiers?.doi].map((v) => (String(v || "").match(DOI_IN) || [""])[0]).find(Boolean);
  const dois = [...new Set((doc.nodes || []).filter((n) => n.label === "Source")
    .map((n) => (doiOf(n.props) || "").toLowerCase().replace(/\.+$/, "")).filter(Boolean))];
  const out = {};
  for (let i = 0; i < dois.length; i += 4) {
    await Promise.all(dois.slice(i, i + 4).map(async (doi) => { const body = await crossrefRecord(doi); if (body) out[doi] = body; }));
  }
  return out;
}
// Crossref's titles carry markup (CO<sub>2</sub>, &amp;), which no page prints
const plainTitle = (t) => String(t || "").replace(/<sup>\s*[\d*†‡,\s]+<\/sup>/gi, "").replace(/\s+(?=<su[bp]\b)/gi, "").replace(/<[^>]*>/g, "").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&amp;/g, "&").replace(/\s+/g, " ").trim();
async function identifySource(text) {
  for (const doi of doiCandidates(text)) {
    const body = await crossrefRecord(doi);
    if (!body) return { doi, crossref: null, confirmed: false };   // offline, blocked: the DOI alone, unconfirmed
    let title = "";
    try { title = plainTitle((JSON.parse(body).message?.title || [""])[0]); } catch { /* not Crossref's answer */ }
    const head = letters(text.split(/\[page 3\]/)[0]);
    if (title && letters(title).length >= 12 && head.includes(letters(title).slice(0, 60))) return { doi, crossref: body, confirmed: true, title };
  }
  return { doi: null, crossref: null, confirmed: false };
}
// A Source catal-commons could not recognize if it came again (tools/commons.py unidentified): no DOI, identifier or
// file digest, and no title with a year beyond the file's name.
function unrecognizable(doc) {
  return (doc?.nodes || []).filter((n) => n.label === "Source").filter((n) => {
    const p = n.props || {}, slug = n.id.split("/").pop();
    const titled = p.year && letters(p.title || p.name) !== letters(slug) && letters(p.title || p.name).length >= 12;
    return !(p.doi || p.identifiers?.doi || p.text_sha256 || Object.values(p.identifiers || {}).some(Boolean) || titled);
  }).map((n) => n.id);
}
// A paper's own title, before it is curated: the one the PDF's metadata gives, when its first pages print it (metadata
// often holds a file name or a manuscript number instead); with `lookup`, else the one Crossref gives its DOI. "" when
// neither says it.
async function paperTitle(file, lookup = false) {
  try {
    let head = "", meta = "";
    if (/\.pdf$/i.test(file.name) || file.type === "application/pdf") {
      const pdf = await (await loadPdfjs()).getDocument({ data: new Uint8Array(await file.arrayBuffer()) }).promise;
      meta = plainTitle((await pdf.getMetadata().catch(() => null))?.info?.Title);
      for (let i = 1; i <= Math.min(2, pdf.numPages); i++) {
        const c = await (await pdf.getPage(i)).getTextContent();
        head += `[page ${i}]\n${c.items.map((it) => it.str + (it.hasEOL ? "\n" : "")).join("")}\n\n`;
      }
    } else head = (await plainText(file)).text;
    if (/\s/.test(meta) && letters(meta).length >= 12 && letters(head).includes(letters(meta).slice(0, 60))) return meta;
    return lookup ? (await identifySource(head)).title || "" : "";
  } catch { return ""; }
}
async function pdfText(file) {                            // "[page N]" and the page's text, as scale source start writes it
  const lib = await loadPdfjs();
  const pdf = await lib.getDocument({ data: new Uint8Array(await file.arrayBuffer()) }).promise;
  let text = "", chars = 0;
  for (let i = 1; i <= pdf.numPages; i++) {
    const c = await (await pdf.getPage(i)).getTextContent();
    const page = c.items.map((it) => it.str + (it.hasEOL ? "\n" : "")).join("").replace(/[ \t]+\n/g, "\n").trim();
    chars += page.length;
    text += `[page ${i}]\n${page}\n\n`;
  }
  return { text, pages: pdf.numPages, chars };
}
// A supporting PDF as the pages the model reads after the paper's own (S1, S2 …), or why it cannot be read.
async function pdfPages(file) {
  const { text, chars } = await pdfText(file);
  if (chars < 200) return { why: "it has no text layer to read (a scan or pictures)" };
  return { sha256: await fileSha256(file), pages: text.split(/^\[page \d+\]\n/m).slice(1).map((t) => t.trimEnd()) };
}
let curating = false, finishNow = false, commonsVersion = "";   // the schema catal-commons pins: curated under it
const CARRY_ON = "The curation is not finished. Go on with the tools: read the pages not read yet, write what the source reports with upsert, run check, and call done when it is complete.";
// Whether a curation recorded anything: the source, its steward and its project are there before the model starts.
const curatedAny = (doc) => doc.nodes.some((n) => !["Source", "Institution", "Project"].includes(n.label));
// What a curation needs of a model, and what to do when one is not up to it. An error the reader can mend by choosing
// another model (modelFault) says which, and the Curate dialog then offers to change it; a refused key, a rate limit
// or a service that cannot be reached is not the model's fault and says nothing of the kind.
const NEEDS = "a large context window (200,000 tokens or more) and tool calling";
function betterModel() {
  const p = PROVIDERS[ownProvider] || {};
  if (p.small?.test(ownModel)) return `On ${p.name}, use ${p.model}.`;
  return ownProvider === "anthropic" ? "Try again, or choose Claude Opus." : `Try again, or choose a model with ${NEEDS}.`;
}
const modelFault = (why) => Object.assign(new Error(`${why} ${betterModel()}`), { changeModel: true });
// Said before a paper is curated: a warning for a model known to read too little at once, a reminder for one not known.
function modelNote() {
  const p = PROVIDERS[ownProvider] || {};
  if (!ownKey || ownProvider === "anthropic" || ownModel === p.model && !p.small?.test(ownModel)) return null;
  return p.small?.test(ownModel) ? { warn: true, text: `${ownModel} may stop before it finishes a paper: it reads little at once. ${betterModel()}` }
    : { warn: false, text: `Curating a paper needs a model with ${NEEDS}. If ${ownModel} is smaller, it may stop before it finishes.` };
}
const FINISH_UP = "The reader asked you to finish now. Write no more new records: run check, fix what it reports, then call done "
  + "saying what was curated and what was left out.";
// Where a curation is, and about how long it has left. Four stages; the model's stage advances with the pages it has
// read (most of the work), then with each check it runs; the time left is the elapsed time scaled by what is left,
// a rough estimate from the page count until enough is done to measure.
const STAGES = [["read", "Read the PDF"], ["prepare", "Prepare SCALE in your browser"], ["curate", "Curate: read every page and write records"],
  ["check", "Check every quote against the PDF and fix"]];
const mmss = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
function curateProgress(job) {
  const st = { stage: "read", detail: "", pages: 0, seen: new Set(), main: 0, records: 0, checks: 0, errors: null, t0: Date.now(), log: [], frac: 0 };
  job.hidden = false;
  job.innerHTML = `<div class="gx-cj-head"><b id="cj-title">Curating</b><span class="gx-subtle" id="cj-time"></span></div>
    <div class="gx-cj-bar"><span id="cj-bar"></span></div>
    <ol class="gx-cj-steps" id="cj-steps"></ol>
    <div class="gx-cj-detail" id="cj-detail"></div>
    <details class="gx-cj-log"><summary id="cj-logsum">Activity</summary><ol id="cj-log"></ol></details>
    <div id="cj-end"></div>
    <button type="button" class="gx-btn gx-btn-tiny" id="curate-finish" title="Write no more records: check, fix and finish" hidden>Finish now</button>`;
  $("curate-finish").onclick = (e) => { finishNow = true; e.target.disabled = true; e.target.textContent = "Finishing…"; st.note("Asked the model to check, fix and finish"); };
  const order = STAGES.map(([k]) => k);
  st.frac = () => {
    if (st.stage === "read") return 0.02;
    if (st.stage === "prepare") return 0.06;
    if (st.stage === "curate") return 0.1 + 0.6 * (st.pages ? st.seen.size / st.pages : 0);
    if (st.stage === "check") return Math.min(0.97, 0.75 + 0.2 * (1 - 0.6 ** st.checks));
    return 1;
  };
  st.render = () => {
    const i = order.indexOf(st.stage), f = st.frac(), el = (Date.now() - st.t0) / 1000;
    $("cj-steps").innerHTML = STAGES.map(([k, label], j) =>
      `<li class="${j < i || st.stage === "done" ? "done" : j === i ? "now" : ""}">${esc(label)}</li>`).join("");
    $("cj-bar").style.width = `${Math.round(f * 100)}%`;
    let left = "";
    if (st.stage === "done" || st.stage === "failed") left = "";
    else if (f > 0.15 && el > 30) left = ` · about ${Math.max(1, Math.round(el * (1 - f) / f / 60))} min left`;
    else if (st.pages) left = ` · usually ${Math.max(2, Math.round(st.pages * 0.7))}–${Math.max(5, Math.round(st.pages * 2))} min for ${st.pages} pages`;
    $("cj-time").textContent = `${mmss(el)} elapsed${left}`;
    $("cj-detail").textContent = st.detail;
  };
  st.note = (line) => { st.log.push(`${mmss((Date.now() - st.t0) / 1000)} ${line}`); $("cj-log").innerHTML = st.log.map((l) => `<li>${esc(l)}</li>`).join(""); $("cj-logsum").textContent = `Activity (${st.log.length})`; };
  st.go = (stage, detail) => {
    st.stage = stage; st.detail = detail; st.note(detail); st.render();
    if (stage === "curate" && $("curate-finish")) $("curate-finish").hidden = false;   // the model's stages only
  };
  st.timer = setInterval(st.render, 1000);
  st.end = (title, html) => {
    clearInterval(st.timer);
    $("cj-title").textContent = title;
    $("curate-finish")?.remove();
    $("cj-end").innerHTML = html;
    st.render();
  };
  // what each tool the model calls says about where it is
  st.tool = (tool, args, result) => {
    if (tool === "read_pages") {
      for (let n = Number(args.first); !args.supplementary && n <= Math.min(Number(args.last), st.main || st.pages); n++) st.seen.add(String(n));
      for (const m of String(result).matchAll(/^\[page (S\d+)\]/gm)) st.seen.add(m[1]);   // the supporting files' pages it was given
      st.detail = `Read ${st.seen.size} of ${st.pages} pages · ${st.records} records written`;
    } else if (tool === "upsert") {
      try { const r = JSON.parse(result); st.records = r.nodes + r.links; } catch { /* an error, said to the model */ }
      st.detail = `Read ${st.seen.size} of ${st.pages} pages · ${st.records} records written`;
    } else if (tool === "check") {
      st.checks++; st.stage = "check";
      try { const r = JSON.parse(result); st.errors = r.errors.length + (r.errors_not_shown || 0); } catch { /* as above */ }
      st.detail = st.errors ? `Check ${st.checks}: ${st.errors} problems to fix · ${st.records} records` : `Check ${st.checks}: no errors · ${st.records} records`;
    } else if (tool === "describe") st.detail = "Reading the schema";
    else if (tool === "remove") st.detail = `Removing records · ${st.records} records`;
    st.note(st.detail);
    st.render();
  };
  return st;
}
// Done: the form gives way to what was curated, in a few numbers, and what to do next: explore the graph (it is open
// on the canvas, and questions now go to it), contribute it to catal-commons, or curate another source.
// What the curated paper is known by, as catal-commons will match it: its DOI, title and year, or a warning
function identityLine(doc) {
  const src = (doc.nodes || []).find((n) => n.label === "Source");
  if (!src) return "";
  const p = src.props || {};
  if (unrecognizable(doc).length) return `<p class="gx-card-warn">No DOI was found or read for this paper, so catal-commons
    could not recognize it if it were contributed again. It is known only by its file's name.</p>`;
  return `<p class="gx-subtle">Identified as ${p.doi ? `DOI <a href="https://doi.org/${esc(p.doi)}" target="_blank" rel="noopener">${esc(p.doi)}</a>` : "its file"}${p.title ? `: ${esc(p.title)}` : ""}${p.year ? ` (${esc(p.year)})` : ""}.</p>`;
}
function curateDone({ doc, check, r, pages, secs, title, log, into = null }) {
  const by = {};
  for (const n of doc.nodes) by[n.label] = (by[n.label] || 0) + 1;
  const skip = new Set(["Source", "Institution", "Project", "Person"]);
  const kinds = Object.entries(by).filter(([l]) => !skip.has(l)).sort((x, y) => y[1] - x[1]).slice(0, 8);
  const evidenced = [...doc.nodes, ...doc.links].filter((x) => (x.props?.evidence || []).length).length;
  const problems = check.ok ? 0 : check.errors.length + (check.errors_not_shown || 0);
  const tile = (n, label) => `<div><b>${Number(n).toLocaleString()}</b><span>${esc(label)}</span></div>`;
  $("curate-dialog").classList.add("is-done");
  $("curate-job").hidden = false;
  $("curate-job").innerHTML = `<div class="gx-done-head"><span class="gx-done-mark">✓</span><div><b>Curated</b><div class="gx-subtle">${esc(title)}</div></div></div>
    <div class="gx-done-stats">${tile(doc.nodes.length, "records")}${tile(doc.links.length, "links")}${tile(evidenced, "with evidence")}${tile(pages, "pages read")}</div>
    <div class="gx-done-kinds">${kinds.map(([l, n]) => `<span class="gx-chip">${esc(l)} <b>${n}</b></span>`).join("")}</div>
    ${identityLine(doc)}
    <p class="${problems ? "gx-card-warn" : "gx-subtle"}">${problems ? `${problems} problems the check still reports: the graph is open, and a reviewer sees them.` : "The check passes: every quote was found in the PDF."}
      Took ${mmss(secs)}${r.stopped ? `; ${esc(r.stopped)}` : ""}.</p>
    <details><summary>What the model curated</summary><div class="gx-done-summary">${idLinks(md(r.stopInput?.summary || r.text || ""))}</div>
      ${problems ? `<p><b>Problems left</b></p><ul>${check.errors.slice(0, 20).map((e) => `<li>${esc(typeof e === "string" ? e : (e.record ? `${e.record}: ` : "") + (e.message || JSON.stringify(e)))}</li>`).join("")}</ul>` : ""}
      <p class="gx-subtle">${esc(accountLine(r))}.</p></details>
    <details><summary>Activity (${log.length})</summary><ol>${log.map((l) => `<li>${esc(l)}</li>`).join("")}</ol></details>
    ${into?.lab ? `<p class="gx-add-remind" role="alert"><b>Added to the private graph ${esc(into.lab.entry.title)}.</b> It lives in this tab and a
      working copy in this browser's storage, which the browser can clear: download it to keep it.
      <button type="button" class="gx-btn gx-btn-tiny gx-btn-primary" id="done-lab-download">Download</button></p>`
      : into?.error ? `<p class="gx-card-warn">It was not added to the private graph: ${esc(into.error)}</p>` : ""}
    <div class="gx-done-next">
      <button type="button" class="gx-btn gx-btn-primary" id="done-explore">Explore the graph</button>
      <button type="button" class="gx-btn" id="done-contrib">Contribute to catal-commons</button>
      <button type="button" class="gx-btn" id="done-private" title="Its graph into a private graph of this page, so that the tables you add link to it">Add to a private graph</button>
      <button type="button" class="gx-btn" id="done-again">Add another</button>
    </div>`;
  $("done-explore").onclick = () => {
    $("curate-dialog").close();
    $("search-input").placeholder = "Ask a question about this graph...";
    $("search-input").focus();
  };
  $("done-contrib").onclick = () => { $("curate-dialog").close(); contribute(); };
  $("done-again").onclick = () => curateReset();
  $("done-private").hidden = !paper || !!into?.lab;
  if ($("done-lab-download")) $("done-lab-download").onclick = async () => { await addUI.download(into.lab.id); $("done-lab-download").textContent = "Downloaded"; };
  $("done-private").onclick = () => { $("curate-dialog").close(); addUI.open(); addUI.paperStep(); };
  $("done-explore").focus();
}
function curateReset() {                         // the form again, empty
  $("curate-dialog").classList.remove("is-done");
  $("curate-pdf").value = "";
  $("curate-attest").checked = false;
  $("curate-job").hidden = true;
  $("curate-job").innerHTML = "";
  pdfName();
}
// A curated graph's title: the source's own, so that every graph is named the same way; else the one the model gives
// when it calls done, else the PDF's name. Cut at a word before 200 characters (its card shortens it on screen).
function graphTitle(given, doc, filename) {
  const src = doc.nodes.find((n) => n.label === "Source")?.props || {};
  const slug = (doc.graph?.graph_id || "").split("/").pop();
  const pick = [src.title !== slug ? src.title : "", given, filename.replace(/\.pdf$/i, "")].find((t) => t && String(t).trim()) || "Curated source";
  const t = String(pick).replace(/\s+/g, " ").trim();
  if (t.length <= 200) return t;
  const cut = t.slice(0, 200).replace(/\s+\S*$/, "").replace(/[\s,;:–—-]+$/, "");
  return `${cut}…`;
}
// One publication curated with the reader's key in this browser (pdf.js or the text, scale source start in Pyodide,
// the model by the curate-corpus skill), its progress drawn in `job`: the Curate dialog's and each paper of an Add a
// source batch. `bound`: the stewardship of the private graph it goes into (its egress then gated; one approval per
// provider and access level holds for the page). `supporting`: the files that go with it, read ({name, sha256, pages}). Sets `paper` (for Curate a source) and returns what was curated.
async function curateCore(f, job, bound = null, supporting = []) {
  let st = null;
  try {
    curating = true; finishNow = false; syncCurate();
    st = curateProgress(job);
    st.go("read", `Reading ${f.name}`);
    const src = /\.pdf$/i.test(f.name) || f.type === "application/pdf" ? await pdfText(f) : await plainText(f);
    if (src.chars < 200) throw new Error("the PDF has no text layer to read (a scan?); curating it needs text, which OCR would give");
    const extra = supporting.reduce((n, s) => n + s.pages.length, 0);
    st.main = src.pages;
    st.pages = src.pages + extra;
    st.go("prepare", `${src.pages} pages of text read${supporting.length ? `, and ${extra} of ${supporting.length} supporting ${supporting.length === 1 ? "file" : "files"}` : ""}. Preparing SCALE in your browser (the first time, up to a minute)`);
    const stem = f.name.replace(/\.(pdf|txt|md)$/i, "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 60) || "source";
    const isPdf = /\.pdf$/i.test(f.name) || f.type === "application/pdf";
    const who = await identifySource(src.text);
    st.go("prepare", who.doi ? `DOI ${who.doi} found on the first pages${who.confirmed ? ", confirmed by Crossref (only the DOI was sent)" : " (not confirmed by Crossref)"}. Preparing SCALE in your browser`
      : `No DOI found on the first pages: the model will read the title page for it. Preparing SCALE in your browser`);
    if (isPdf) copies?.hold(f, supporting);                    // in this tab's memory only, should the reader agree to a private copy
    const s = await rpc({ op: "curate_start", text: src.text, name: `${stem}.txt`, version: commonsVersion, ...(bound ? { stewardship: bound } : {}),
      ...(who.doi ? { doi: who.doi } : {}), ...(who.crossref ? { crossref: who.crossref } : {}), ...(isPdf ? { pdf_sha256: await fileSha256(f) } : {}), ...(supporting.length ? { supporting } : {}) });
    $("curate-schema").textContent = `Curated under SCALE Catalysis, schema scale-catal v${s.started.schema_version}, in this browser.`;
    st.go("curate", `Read 0 of ${st.pages} pages · waiting for the model`);
    // egress: what the loop sends (the source's text, the curation graph's records) goes only where the graph may go
    const levels = closedLevels(await rpc({ op: "curate_graph" }));
    const gate = egressGate(levels, ownProvider, providerName(), egressApprovals);
    try { gate(); } catch (err) {                 // a private graph's records: the reader approves the provider, or nothing is sent
      if (!confirm(`${err.message}\n\nSend this source's text${supporting.length ? ", its supporting files' text" : ""} and its curation (access ${levels.join(", ")}) to ${providerName()} (${modelLabel()}) from this page?`)) throw err;
      egressApprove(levels, ownProvider, egressApprovals);
    }
    const r = await modelLoop({ system: s.system, tools: s.tools, first: s.first, stop: "done", gate,
      run: async (tool, args) => {
        const out = await rpc({ op: "curate_call", tool, args });
        st.tool(tool, args, out);
        return out;
      },
      wrapUp: FINISH_UP, carryOn: CARRY_ON, stopNow: () => finishNow, progress: () => {}, alive: () => true });
    if (!curatedAny(await rpc({ op: "curate_graph" }))) throw r.stopped === "finished early, on request"
      ? new Error("You finished it before the model had recorded anything, so nothing was added.")
      : modelFault(`${modelLabel()} recorded nothing from this source, so nothing was added. Why: ${
        r.stopped === "the reply ran out of room" ? "it used up its whole reply before it could start, usually by thinking too long" : r.stopped || "it said it was done without recording anything"
      } (${r.calls} model call${r.calls === 1 ? "" : "s"}, ${r.outTok.toLocaleString()} output tokens).`);
    st.go("check", "Final check");
    const check = JSON.parse(await rpc({ op: "curate_call", tool: "check", args: {} }));
    const doc = await rpc({ op: "curate_graph" });
    curating = false;
    clearInterval(st.timer);
    const title = graphTitle(r.stopInput?.title, doc, f.name);
    doc.graph = { ...(doc.graph || {}), title };
    paper = { title, slug: stem.replace(/[^a-z0-9-]/g, "-").replace(/^-+/, "").slice(0, 60) || "source", source_id: doc.nodes.find((n) => n.label === "Source")?.id || "",
      about: { file: f.name, sha256: await fileSha256(f), pages: st.main, ...(s.supporting?.length ? { supporting: s.supporting } : {}), model: modelLabel(), schema_version: doc.graph.schema_version,
        how: "curated in the reader's browser with the reader's own key, by the curate-corpus skill (scale.curation_tools)" } };
    syncCurate();
    const own = doc.nodes.find((n) => n.label === "Source"), said = own?.props?.title || "";
    return { doc, check, r, st, title, sourceTitle: said !== own?.id.split("/").pop() ? said : "", stem, pages: st.pages, secs: (Date.now() - st.t0) / 1000 };
  } catch (e) {
    curating = false;
    if (st) { st.stage = "failed"; st.end("Failed", `<div class="gx-err">${esc(e.message || String(e))}</div>`); }
    else { job.hidden = false; job.innerHTML = `<div class="gx-err">${esc(e.message || String(e))}</div>`; }
    syncCurate();
    throw e;
  }
}
async function curateOwnKey() {
  const job = $("curate-job");
  const f = $("curate-pdf").files[0];
  if (!f) { job.hidden = false; job.innerHTML = `<div class="gx-err">give the source's PDF</div>`; return; }
  if (!$("curate-attest").checked) { job.hidden = false; job.innerHTML = `<div class="gx-err">tick the statement that you have lawful access to this PDF</div>`; return; }
  let c;
  try { c = await curateCore(f, job); } catch { return; }
  await openOwn({ id: `curated-${c.stem}`, title: c.title, from: "own-key" }, JSON.stringify(c.doc), null, c.doc);
  curateDone({ doc: c.doc, check: c.check, r: c.r, pages: c.pages, secs: c.secs, title: c.title, log: c.st.log });
}
// The paper's facts instead of its graph (facts.js): made in this page with the reader's key, kept nowhere, sent to no
// one but the provider that reads the text. On Anthropic a small model writes and a larger one checks and reads the tables' pictures, whatever model
// the key is set to: the text is read many times over, and the check is what finds a wrong value.
const FACT_MODELS = { write: "claude-haiku-5-5", look: "claude-sonnet-5-6", check: "claude-sonnet-5-6" };
async function factCall(provider, q) {
  if (q.role !== "look") return factAsk(provider, q);
  try { return await factAsk(provider, q); } catch (e) {   // a model that reads no images: the table is listed as not read
    const picture = /image|vision|visual|multi-?modal|must be a string|too (?:long|large)|context/i.test(e.message);
    const account = /api.?key|credit|billing|quota|balance|permission|model.{0,40}(?:not (?:found|exist)|does not exist)/i.test(e.message);
    if (account || !e.changeModel && !([400, 404, 413, 415, 422].includes(e.status) && picture)) throw e;   // the key or the model's name: asked again when put right
    return { error: e.message };
  }
}
async function factAsk(provider, q) {
  if (provider === "anthropic") {
    const r = await claude({ model: FACT_MODELS[q.role], max_tokens: OWN_OUTPUT, output_config: { effort: "low" },
      ...(q.system ? { system: [{ type: "text", text: q.system, cache_control: { type: "ephemeral" } }] } : {}),
      messages: [{ role: "user", content: q.image ? [{ type: "image", source: { type: "base64", media_type: "image/png", data: q.image } }, { type: "text", text: q.user }] : q.user }] });
    const u = r.usage || {}, read = u.cache_read_input_tokens || 0, wrote = u.cache_creation_input_tokens || 0;
    const usage = { model: FACT_MODELS[q.role], prompt: (u.input_tokens || 0) + read + wrote, cached: read, cache_written: wrote, completion: u.output_tokens || 0 };
    const text = (r.content || []).filter((b) => b.type === "text").map((b) => b.text).join("");
    return r.stop_reason === "end_turn" && text.trim() ? { text, usage }
      : { error: `the model gave no whole answer (${r.stop_reason})`, usage, ...(r.stop_reason === "max_tokens" ? { partial: text } : {}) };
  }
  const p = PROVIDERS[provider], model = ownModel;
  const r = await chat(provider, { model, messages: [...(q.system ? [{ role: "system", content: q.system }] : []),
    { role: "user", content: q.image ? [{ type: "text", text: q.user }, { type: "image_url", image_url: { url: `data:image/png;base64,${q.image}` } }] : q.user }], [p.limit]: p.output || OWN_OUTPUT });
  const c = r.choices?.[0] || {}, text = typeof c.message?.content === "string" ? c.message.content : (c.message?.content || []).map((x) => x.text || "").join("");
  const usage = { model, prompt: r.usage?.prompt_tokens || 0, cached: r.usage?.prompt_tokens_details?.cached_tokens || 0, completion: r.usage?.completion_tokens || 0 };
  return text.trim() && !c.message?.refusal && !["length", "content_filter"].includes(c.finish_reason) ? { text, usage }
    : { error: `the model gave no whole answer (${c.finish_reason || "empty"})`, usage, ...(c.finish_reason === "length" ? { partial: text } : {}) };
}
let factsRun = null, factsBusy = false;                   // the run under way or stopped short, so that it can go on
function syncFacts() {
  $("facts-start").disabled = factsBusy || !$("facts-pdf").files[0] || !$("facts-attest").checked || !ownKey;
  $("facts-pdf").disabled = factsBusy;
  $("facts-who").textContent = ownKey ? `${providerName()}, with your key` : "the model provider whose API key you set (none is set yet)";
}
async function startFacts(again = false) {
  const job = $("facts-job"), f = $("facts-pdf").files[0], provider = ownProvider;
  job.hidden = false;
  const say = (line, halt = false) => {
    job.innerHTML = `<div class="gx-cj-head"><b>Making facts</b></div><div class="gx-cj-detail" role="status">${esc(line)}</div>
      <button type="button" class="gx-btn gx-btn-tiny" id="facts-stop"${halt ? " disabled" : ""}>Stop</button>`;
    $("facts-stop").onclick = () => { factsRun?.stop(); say("Stopping after the calls under way…", true); };
  };
  factsBusy = true; syncFacts();
  try {
    if (!again) {
      factsRun = null;
      say(`Reading ${f.name}`, true);
      const who = await identifySource((await pdfText(f)).text);
      factsRun = makeFacts({ file: f, name: f.name, doi: who.doi, crossref: who.crossref, version: commonsVersion, call: (q) => factCall(provider, q), say });
    }
    const rec = await factsRun.go();
    factsRun = null;
    factsView(job, rec, { esc, save: () => download(recordFile(rec, f.name), new Blob([JSON.stringify(rec, null, 1)], { type: "application/json" })) });
  } catch (e) {
    const on = factsRun?.begun();
    job.innerHTML = `<div class="gx-err">${esc(e.message || String(e))}</div>${on ? `<p class="gx-subtle">The answers so far are kept in this tab.</p>
      <button type="button" class="gx-btn gx-btn-tiny gx-btn-primary" id="facts-on">Go on</button>` : ""}`;
    if (on) $("facts-on").onclick = () => startFacts(true);
  } finally { factsBusy = false; syncFacts(); }
}
$("facts-start").onclick = () => startFacts();
$("facts-row").addEventListener("toggle", syncFacts);
for (const id of ["facts-pdf", "facts-attest"]) $(id).addEventListener("change", syncFacts);
// The commons holds the source already, or an open contribution adds it: nothing was curated and nothing spent.
function showKnown(k) {
  const commons = manifest.find((e) => e.id === "catal-commons");
  $("curate-job").innerHTML = (k.in_commons
    ? `<div class="gx-state">Already in catal-commons</div><div>${k.in_commons.map((h) => `<a href="${esc(h.url)}" target="_blank" rel="noopener">${esc(h.file)}</a>`).join(", ")}</div>`
    : k.proposed ? `<div class="gx-state">Already proposed</div><div><a href="${esc(k.proposed.url)}" target="_blank" rel="noopener">#${esc(k.proposed.number)} ${esc(k.proposed.title)}</a>, waiting for review.</div>`
    : `<div class="gx-state">Already curated for you</div><div>You sent this source before (the same ${esc((k.same_as.by || []).map((b) => ({ text_sha256: "PDF", doi: "DOI", title_year: "title and year" })[b] || b.replace("identifier:", "")).join(", "))}); its graph is in your inbox.</div>`)
    + `<div class="gx-subtle">Nothing was curated, so nothing was spent.</div><p>`
    + (commons && k.in_commons ? `<button type="button" class="gx-btn gx-btn-tiny gx-btn-primary" id="known-open">Open catal-commons</button> ` : "")
    + (k.same_as ? `<button type="button" class="gx-btn gx-btn-tiny gx-btn-primary" id="known-mine">Open it</button> ` : "")
    + `<button type="button" class="gx-btn gx-btn-tiny" id="known-again">Curate it anyway</button></p>`;
  $("known-open")?.addEventListener("click", () => { $("curate-dialog").close(); location.hash = "g=catal-commons"; });
  $("known-mine")?.addEventListener("click", () => followJob(k.same_as.job, true));
  $("known-again").onclick = () => startCuration(true);
}
// A job under way is kept in this tab (its id), so that following it survives a reload or a sign-in; a reply lost on
// the way is asked for again, and the service forgets the result only when the page says it has it. An inbox job
// (inbox) waits its turn on the service's computer and stays readable in the reader's inbox, so it is followed more
// slowly and never forgotten from here.
const JOB = "scale-job";
async function followJob(id, inbox = false) {
  const job = $("curate-job");
  store.set(JOB, JSON.stringify({ id, inbox }));
  for (let misses = 0; ;) {
    let j;
    try { j = await call("GET", `/jobs/${id}`); misses = 0; } catch (e) {
      const lost = e.status === 404 || e.status === 401;
      if (e.status === 404) store.set(JOB, "");
      if (lost || ++misses > 10) {
        job.innerHTML = `<span class="gx-err">${esc(e.message)}${e.status === 401 ? "; sign in again to see the job" : ""}</span>`;
        return;
      }
      job.innerHTML = `<div class="gx-subtle">The service did not answer (${esc(e.message)}); asking again…</div>`;
      await new Promise((r) => setTimeout(r, Math.min(3000 * misses, 30000)));
      continue;
    }
    const log = (j.log || []).slice(-12).map((l) => `<li>${esc(l.t)} s · ${esc(l.msg)}</li>`).join("");
    const src = j.source ? `<div class="gx-subtle">${esc(j.source.pages)} pages · rights: ${esc(j.source.rights_class)} · schema ${esc(j.source.schema_version)}</div>` : "";
    const wait = j.position ? `<div class="gx-subtle">${esc(j.position)} ${j.position > 1 ? "sources wait" : "source waits"} before yours</div>` : "";
    job.innerHTML = `<div class="gx-state">${esc(j.state)}</div>${src}${wait}<ol>${log}</ol>`;
    if (j.known) { store.set(JOB, ""); showKnown(j.known); return; }
    if (j.state === "done") {
      job.innerHTML += `<div>${esc(j.summary || "")}</div>`
        + (j.withheld ? `<div class="gx-subtle">${esc(j.withheld)} quotes withheld for the source's rights (their sha256 kept).</div>` : "")
        + `<div class="gx-subtle">The graph is open on the canvas and private to you. Its card on the left downloads it or contributes it to catal-commons.</div>`;
      await openCurated(j.graph, j.receipt);
      collected(id, inbox);
      return;
    }
    if (j.state === "failed") {
      job.innerHTML += `<div class="gx-err">${esc(j.error)}</div>`;
      collected(id, inbox);
      return;
    }
    await new Promise((r) => setTimeout(r, inbox ? 10000 : 3000));
  }
}
function collected(id, inbox) {
  store.set(JOB, "");
  if (!inbox) call("POST", `/jobs/${id}/done`).catch(() => { /* the service forgets it within the hour anyway */ });
}
// The reader's own graph (curated by the service just now, or opened from a file) is kept in this tab with the
// service's receipt, and the address names it like any other (#g=…): a sign-in, which leaves the page and comes back,
// or a reload opens it again, and it stays in the list when another graph is opened.
const OWN = "scale-own";
let own = null;                                      // { entry, text, receipt, doc }
async function openOwn(entry, text, receipt = null, doc = null) {
  doc ||= JSON.parse(text);
  if (!Array.isArray(doc.nodes) || !Array.isArray(doc.links)) throw new Error("no nodes and links");
  own = { entry, text, receipt, doc };
  store.set(OWN, "");                                 // a graph too large to keep must not leave an older one behind
  // false when it is too large for the tab's storage (a few MB), which a larger one is not even tried in
  own.kept = !!text && text.length < 4e6 && store.set(OWN, JSON.stringify({ entry, text, receipt }));
  if (new URLSearchParams(location.hash.slice(1)).get("g") !== entry.id) history.pushState(null, "", `#g=${encodeURIComponent(entry.id)}`);
  await showOwn();
}
async function showOwn() {
  if (own.prUrl && /\/upload\//.test(own.prUrl)) { own.contributed = null; own.prUrl = ""; }   // by hand: GitHub alone knows
  // a graph curated before titles were concise carries its file's slug: give it its source's title
  if (own.entry.from === "own-key" && !own.entry.renamed && !/\s/.test(own.entry.title)) own.entry.title = graphTitle("", own.doc || JSON.parse(own.text), own.entry.title);
  await openGraph(own.entry, own.text, own.doc);
  G.receipt = own.receipt;
  renderGraphs();
  if (!own.kept && !own.entry.windowed) status("This graph is too large to keep in this tab: download it before you sign in or reload.");
  if (token && store.take(CONTRIB_PENDING) === own.entry.id) contribute();   // back from the sign-in a click asked for
}
// A graph the service just curated, with its receipt, which alone lets it be contributed (only that graph, unchanged,
// by the user it was curated for).
async function openCurated(doc, receipt) {
  if (!doc) return;
  const title = doc.graph?.title || "Curated source";
  const entry = { id: `curated-${title.toLowerCase().replace(/\W+/g, "-").slice(0, 40)}`, title, from: "service" };
  await openOwn(entry, JSON.stringify(doc), receipt || null);
}
// Contributing: one click. Signed out, the click signs the reader in with GitHub (their login is their credit) and the
// contribution goes on by itself when they come back; signed in, the service is asked whether catal-commons holds the
// source already (or an open pull request proposes it) and, if not, the pull request opens at once, for a person to
// review. A graph the service curated carries its receipt; one curated in this browser says so (curated_in_browser).
const CONTRIB_PENDING = "scale-contrib-pending";
let contribBusy = false;
// Contributed: a pull request to catal-commons exists (opened by the page or the service). The by-hand route says
// nothing about it, since only GitHub knows whether the reader uploaded the file.
const sentToCommons = () => !!(own?.contributed && own.prUrl && !/\/upload\//.test(own.prUrl));
function contribButton(lab = false, isPublic = true) {   // on a local graph's open card, under its facts
  if (!isPublic && (lab || own)) return `<button type="button" class="gx-graph-contrib" id="contrib-go"${contribBusy ? ' aria-disabled="true"' : ""}
    title="Contribute this private graph to catal-commons: you choose which sources may be public, a public copy is made of them, and a pull request opens under your GitHub login, for a person to review; this graph stays private">${contribBusy ? "Contributing…" : "Contribute"}</button>`;
  if (lab) return `<button type="button" class="gx-graph-contrib" id="contrib-go"${contribBusy ? ' aria-disabled="true"' : ""}
    title="Sign in with GitHub, and a pull request to catal-commons opens with this graph attached, one file per source (its quotes withheld unless Crossref records the source in the public domain or under CC BY), under your login (your credit), for a person to review">${contribBusy ? "Contributing…" : "Contribute"}</button>`;
  if (!own) return "";
  if (sentToCommons()) return "";                // its label says catal-commons now, linking the pull request
  if (!SERVICE) return `<button type="button" class="gx-graph-contrib" id="contrib-go"${contribBusy ? ' aria-disabled="true"' : ""}
    title="${GH_LOGIN ? "Sign in with GitHub, and the pull request to catal-commons opens with your graph attached, under your login (your credit)" : "GitHub's upload page opens and the graph downloads: drop it there, then Propose changes (your login is your credit)"}">${contribBusy ? "Contributing…" : "Contribute"}</button>`;
  return `<button type="button" class="gx-graph-contrib" id="contrib-go"${contribBusy ? ' aria-disabled="true"' : ""}
    title="${token ? "Contribute it to catal-commons: a pull request under your GitHub login, for a person to review" : "Contribute it to catal-commons: sign in with GitHub (your credit), and a pull request opens for a person to review"}">${contribBusy ? "Contributing…" : "Contribute"}</button>`;
}
const contribBody = (B) => ({ graph: B.doc, ...(B.receipt ? { receipt: B.receipt } : { curated_in_browser: true }) });
function wireContrib() {
  const b = $("contrib-go");
  if (!b) return;
  b.onclick = (ev) => {
    ev.stopPropagation();
    const L = labOf((G.base || G).entry);
    if (L) { if (b.getAttribute("aria-disabled") !== "true" && !L.prUrl) contribute(); return; }
    if (own?.prUrl) { window.open(own.prUrl, "_blank", "noopener"); return; }
    if (b.getAttribute("aria-disabled") !== "true" && !own?.contributed) contribute();
  };
}
function contributed(html, url = "", lab = null) {   // the outcome, the card's Visibility, kept through a reload or sign-in
  if (lab) {                                      // a private graph: its pull request kept with its working copy
    contribBusy = false;
    if (url) addUI.contributed(lab.id, url).catch(() => {});
    renderGraphs();
    return;
  }
  if (own) {
    own.contributed = html; own.prUrl = url;
    store.set(OWN, JSON.stringify({ entry: own.entry, text: own.text, receipt: own.receipt, contributed: html, prUrl: url }));
  }
  contribBusy = false;
  renderGraphs();
}
// Without the service, a contribution is a pull request the reader opens on GitHub: the page downloads the graph with
// its quotes withheld unless Crossref records its source in the public domain or under CC BY (the repository keeps no
// text of a source in copyright, nor under terms its CC-BY-4.0 records cannot carry) and opens GitHub's upload page for
// graphs/catal-commons/incoming/; GitHub forks the repository and opens the pull request under the reader's login,
// their credit. The commons intake (.github/workflows/commons-intake.yml) folds it into catal-commons and opens the
// fold pull request for a person to review.
const REPO = window.SCALE_REPO || "trace-ai-org/scale";
async function contributeOnGitHub() {
  const B = G.base || G;
  const tab = window.open(`https://github.com/${REPO}/upload/main/graphs/catal-commons/incoming`, "_blank");   // in the click, so no
  if (tab) tab.opener = null;                                                                             // blocker stops it
  contribBusy = true; renderGraphs();
  try {
    status("Contributing to catal-commons: reading the source's licence at Crossref (only its DOI is sent)…");
    const { files } = await rpc({ op: "contribution", text: JSON.stringify(B.doc), registry: await licenceRecords(B.doc) });
    const c = files[0];
    if (files.length !== 1) throw new Error(`this graph holds ${files.length} sources: sign in with GitHub to contribute them`);
    const file = `${c.slug}.json`;
    download(file, new Blob([JSON.stringify(c.doc, null, 1)], { type: "application/json" }));
    contribBusy = false; renderGraphs();
    status((c.licence ? `Its ${c.kept} quotes are kept (Crossref records ${c.licence}). ` : `Its quotes are withheld (${c.why}). `)
      + (tab ? `On the GitHub tab: drop ${file} (just downloaded), then Propose changes and Create pull request.`
      : `Your browser blocked the GitHub tab: open github.com/${REPO}/upload/main/graphs/catal-commons/incoming and drop ${file} there.`));
  } catch (e) { contribBusy = false; renderGraphs(); status(`Contributing failed: ${e.message}`); }
}
// With a GitHub sign-in (service/github-login: a window opens on GitHub, and its token comes back to this page only,
// kept in memory for this one contribution and never saved), the page opens the pull request itself, the graph
// attached: it forks the repository (or brings the reader's fork up to date), adds the graph on a new branch of the
// fork, and opens GitHub's pull request page for it, the graph attached and the title and description filled in, for
// the reader to review and create under their login.
const GH_API = "https://api.github.com";
const GH_LOGIN = (window.SCALE_GITHUB_LOGIN || "").replace(/\/$/, "");
let ghToken = "";                                // this contribution's token, forgotten when it ends
function githubSignIn() {                        // called in the click itself, so that no blocker stops the window
  return new Promise((resolve, reject) => {
    const nonce = Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, "0")).join("");
    const w = window.open(`${GH_LOGIN}/login?origin=${encodeURIComponent(location.origin)}&nonce=${nonce}`, "scale-github", "width=640,height=760");
    if (!w) { reject(new Error("your browser blocked the GitHub sign-in window: allow pop-ups for this page")); return; }
    const from = new URL(GH_LOGIN).origin;
    const end = (fn, v) => { window.removeEventListener("message", on); clearInterval(watch); fn(v); };
    const on = (e) => {
      if (e.origin !== from || e.data?.type !== "scale-github" || e.data.nonce !== nonce) return;
      if (e.data.token) end(resolve, { token: e.data.token, win: w });
      else { w.close(); end(reject, new Error(e.data.error || "GitHub did not sign you in")); }
    };
    window.addEventListener("message", on);
    const watch = setInterval(() => { if (w.closed) end(reject, new Error("the GitHub sign-in window was closed")); }, 800);
  });
}
async function gh(method, path, body) {
  const r = await fetch(GH_API + path, { method, body: body ? JSON.stringify(body) : undefined, headers: {
    Authorization: `Bearer ${ghToken}`, Accept: "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
    ...(body ? { "Content-Type": "application/json" } : {}) } });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(j.message || `GitHub answered ${r.status}`), { status: r.status });
  return j;
}
const base64 = (text) => {
  const bytes = new TextEncoder().encode(text);
  let s = "";
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(s);
};
// The files of a contribution in batches of at most TREE_BYTES of text (one batch for a file larger than that), each
// one tree request: GitHub takes a request body of a bounded size, and a contribution of many sources is large.
const TREE_BYTES = 4 << 20, LISTED = 12;          // LISTED: the files the pull request's description names, in its URL
function treeBatches(files, limit = TREE_BYTES) {
  const out = [];
  let cur = [], size = 0;
  for (const f of files) {
    if (cur.length && size + f.content.length > limit) { out.push(cur); cur = []; size = 0; }
    cur.push(f); size += f.content.length;
  }
  if (cur.length) out.push(cur);
  return out;
}
// What a contribution's pull request says of its quotes (files: commons.contribution's): kept for a source Crossref
// records in the public domain or under CC BY for its published text, withheld (as sha256 and length) for every other,
// and why, so that nobody reads a withheld quote as a finding that the source is in copyright.
function quotesLine(files) {
  const open = files.filter((f) => f.licence), held = files.filter((f) => !f.licence);
  const kept = open.reduce((n, f) => n + (f.kept || 0), 0), withheld = held.reduce((n, f) => n + (f.withheld || 0), 0);
  const rule = "the repository keeps a source's text only when Crossref records the source in the public domain or under CC BY for its published text, which the intake reads again before folding it in";
  if (!held.length) return `Every quote is kept (${kept}): ${rule}, and it does for ${files.length === 1 ? "this source" : `each of these ${files.length} sources`}.`;
  const why = held.length === 1 ? ` For ${open.length ? "the other source" : "this source"}: ${held[0].why}.` : "";
  return (open.length ? `${kept} quotes are kept for ${open.length} source${open.length > 1 ? "s" : ""}, and ${withheld} withheld for ${held.length}`
    : `Every quote is withheld (${withheld})`) + ` (kept as sha256 and length): ${rule}.${why}`;
}
// B: the graph Contribute was pressed on, carried through the sign-in whatever is opened meanwhile; win: the sign-in
// window, which then shows GitHub's pull request page
async function contributeWithToken(B, win = null) {
  // checked again: only a public graph goes
  if (closedLevels(B.doc).length) { contribBusy = false; renderGraphs(); status("Not contributed: it holds records that are not public; only a public graph goes to catal-commons."); return; }
  contribBusy = true; renderGraphs();
  const step = (t) => status(`Contributing to catal-commons: ${t}…`);
  try {
    step("reading the sources' licences at Crossref (only their DOIs are sent)");
    const registry = await licenceRecords(B.doc);
    step("preparing the graph");
    const lab = labOf(B.entry);
    const { files, left_out: left } = await rpc({ op: "contribution", text: JSON.stringify(B.doc), registry });
    if (!files.length) throw new Error("this graph holds no source to contribute (a data file on its own belongs to no source yet)");
    const c = files[0];
    const title = B.doc.graph?.title || c.slug;
    step("checking your GitHub token");
    const me = await gh("GET", "/user");
    step("forking the repository");
    const fork = await gh("POST", `/repos/${REPO}/forks`, { default_branch_only: true });
    for (let i = 0; ; i++) {                       // a new fork takes a few seconds to be ready
      try { await gh("GET", `/repos/${fork.full_name}/git/ref/heads/main`); break; } catch (e) {
        if (i >= 30) throw new Error("GitHub is still making your fork; press Contribute again in a minute");
        await new Promise((r) => setTimeout(r, 2000));
      }
    }
    try { await gh("POST", `/repos/${fork.full_name}/merge-upstream`, { branch: "main" }); } catch { /* up to date, or it cannot: the branch still works */ }
    const head = await gh("GET", `/repos/${fork.full_name}/git/ref/heads/main`);
    const branch = `scale-contribute-${c.slug}-${Date.now().toString(36)}`.slice(0, 90);
    // one file per source (the intake takes one source a file), all in one commit through the git data API: trees of
    // a few megabytes each, built one on another, then the commit and the branch; a few requests whatever the number
    // of sources, where one file at a time would pass GitHub's limit on requests that write
    let tree = (await gh("GET", `/repos/${fork.full_name}/git/commits/${head.object.sha}`)).tree.sha;
    for (const [i, batch] of treeBatches(files.map((f) => ({ path: `graphs/catal-commons/incoming/${f.slug}.json`,
      content: JSON.stringify(f.doc, null, 1) }))).entries()) {
      step(files.length > 1 ? `adding ${files.length} sources (part ${i + 1})` : "adding your graph");
      tree = (await gh("POST", `/repos/${fork.full_name}/git/trees`, { base_tree: tree,
        tree: batch.map((x) => ({ path: x.path, mode: "100644", type: "blob", content: x.content })) })).sha;
    }
    const commit = await gh("POST", `/repos/${fork.full_name}/git/commits`, { message: files.length > 1
      ? `catal-commons: contribute ${files.length} sources` : `catal-commons: contribute ${c.slug}`, tree, parents: [head.object.sha] });
    await gh("POST", `/repos/${fork.full_name}/git/refs`, { ref: `refs/heads/${branch}`, sha: commit.sha });
    // GitHub's "Open a pull request" page, the graph attached as its diff and the title and description filled in: the
    // reader reviews it and clicks Create pull request; the page watches for that pull request and marks the graph
    const all = files.flatMap((f) => [...f.doc.nodes, ...f.doc.links]);
    const evidenced = all.filter((x) => (x.props?.evidence || []).length).length;
    const leftOut = left?.count ? Object.entries(left.labels).map(([l, n]) => `${n} ${l}`).join(", ") : "";
    const prTitle = `catal-commons: contribute ${title}`;
    const prBody = [
      `Contributes **${title}** to catal-commons: ${files.length === 1 ? "one source" : `${files.length} sources, one file each`}, ${all.length} records and links, ${evidenced} with evidence.`,
      "", ...files.slice(0, LISTED).map((f) => `- \`graphs/catal-commons/incoming/${f.slug}.json\`: ${f.doc.nodes.length} records, ${f.doc.links.length} links; `
        + (f.licence ? `${f.kept} quotes kept (Crossref records ${f.licence})` : `${f.withheld} quotes withheld (${f.why})`)),
      ...(files.length > LISTED ? [`- and ${files.length - LISTED} more, one file each (the commit lists them)`] : []),
      ...(leftOut ? ["", `Left out, belonging to no source: ${leftOut} (the project and lab records, and a data file added on its own).`] : []),
      "", (lab ? "Made in the SCALE graph explorer with Curate a source (the code of `scale add-source`). " : B.entry.from !== "own-key" ? "Opened from a file in the SCALE graph explorer, which did not curate it. " : "Curated in the SCALE graph explorer by the curate-corpus skill, `scale source check` run in the browser against the source's text. ")
        + quotesLine(files),
      "", "The commons intake folds it into catal-commons and opens the fold pull request crediting the contributor, for a person to review."].join("\n");
    const compare = `https://github.com/${REPO}/compare/main...${encodeURIComponent(me.login)}:${encodeURIComponent(branch)}?expand=1`
      + `&title=${encodeURIComponent(prTitle)}&body=${encodeURIComponent(prBody)}`;
    const signed = ghToken;                        // the private copies the reader agreed to go with it, then it is forgotten
    ghToken = "";
    if (win && !win.closed) win.location = compare; else window.open(compare, "_blank");
    const next = "On GitHub: review your pull request, then Create pull request.";
    status(next);
    copies?.send(signed).then((said) => { if (said) status(next + said); });
    contribBusy = false; renderGraphs();
    watchForPullRequest(`${me.login}:${branch}`, compare, lab, B.entry);
  } catch (e) {
    if (win && !win.closed) win.close();
    ghToken = ""; contribBusy = false; renderGraphs();
    status(`Contributing failed: ${e.message}`);
  }
}
// The pull request the reader creates on GitHub's page, looked for every few seconds for half an hour (GitHub's public
// API, no token): once it exists, the graph's label reads catal-commons and links it.
async function watchForPullRequest(head, compare, lab, entry) {
  const live = () => (lab ? labs.has(lab.id) && !lab.prUrl : own?.entry === entry && !sentToCommons());
  for (let i = 0; i < 360 && live(); i++) {
    await new Promise((r) => setTimeout(r, 5000));
    try {
      const r = await fetch(`${GH_API}/repos/${REPO}/pulls?state=all&head=${encodeURIComponent(head)}`, { headers: { Accept: "application/vnd.github+json" } });
      const prs = r.ok ? await r.json() : [];
      if (prs.length && live()) {
        contributed(`Sent to catal-commons: <a href="${esc(prs[0].html_url)}" target="_blank" rel="noopener">pull request #${esc(prs[0].number)}</a>`, prs[0].html_url, lab);
        status(ready());
        return;
      }
    } catch { /* offline a moment: look again */ }
  }
}
async function contributeSignedIn(B) {
  const signIn = githubSignIn();                 // the window opens now, in the click
  contribBusy = true; renderGraphs(); status("Contributing to catal-commons: signing in with GitHub…");
  let win;
  try { ({ token: ghToken, win } = await signIn); } catch (e) { contribBusy = false; renderGraphs(); status(`Contributing stopped: ${e.message}.`); return; }
  await contributeWithToken(B, win);
}
// With a mailbox (site/config.js), Contribute first asks whether the maintainers may keep a private copy of the paper
const MAILBOX = (window.SCALE_MAILBOX_URL || "").replace(/\/$/, "");
const copies = MAILBOX ? privateCopies({ $, esc, url: MAILBOX, pdfText, sha256: fileSha256 }) : null;
let nothingToAsk = "";                           // the graph with no paper to ask about: the next click goes on
async function contributeAsking(B) {
  if (!copies || nothingToAsk === B.entry.id) return contributeSignedIn(B);
  contribBusy = true; renderGraphs(); status("Contributing to catal-commons: reading the source's licence at Crossref (only its DOI is sent)…");
  let asked = false;
  try { asked = await copies.ask(B.doc, await licenceRecords(B.doc), B.doc.graph?.schema_version || "", () => contributeSignedIn(B)); } catch { /* the question is optional */ }
  contribBusy = false; renderGraphs(); status(ready());
  if (asked) return;
  if (navigator.userActivation?.isActive !== false) return contributeSignedIn(B);
  nothingToAsk = B.entry.id;                       // the click is too long ago to open the sign-in window
  status("Ready: press Contribute once more to sign in with GitHub.");
}
let unrecognizedOk = "";                         // the graph whose unrecognizable sources the reader chose to contribute anyway
// A private graph opened from a file: its public copy is the same document with its header's access public. A record
// that states its own non-public access keeps it, and an embargo in force is not lifted: then no copy is made.
function publicVersion(doc, title) {
  const st = doc.graph?.stewardship;
  const head = st && typeof st === "object" && !Array.isArray(st) ? st : {};
  if (head.access === "embargoed" && openness({ ...head, access_after_embargo: "public" }, todayISO()) !== "public") throw new Error("this graph is under an embargo, which its file states; it cannot be contributed before it ends");
  const { embargo_until: _u, access_after_embargo: _a, ...rest } = head;
  const pub = { ...doc, graph: { ...doc.graph, title, stewardship: { ...rest, access: "public" } } };
  const held = [...(doc.nodes || []), ...(doc.links || [])].filter((r) => closedLevels({ graph: pub.graph, nodes: [r] }).length).length;
  if (held) throw new Error(`${held} records state their own non-public access, which only the file's owner can change; no public copy was made`);
  return pub;
}
function contributeOpened(B) {
  const e = B.entry;
  addUI.publicDialog({ from: e.title, contribute: true, replaces: true,
    choices: [{ i: 0, on: false, what: "Graph", name: e.title, note: "tick it only if everything in it may be public; the copy takes its place in this list, and your file stays as it is" }],
    make: async (_, title) => {
      const doc = publicVersion(B.doc, title);
      await openOwn({ id: `${e.id}-public`, title, from: e.from }, JSON.stringify(doc), null, doc);
      return { title, records: doc.nodes.length, restricted: 0, entry: own.entry };
    } });
}
// `only`: the copy just made for contributing; another graph opened meanwhile is never contributed in its place
async function contribute(only = null) {
  const B = G.base || G;
  if (contribBusy) return;
  if (only && B.entry !== only) { status(`Not contributed: another graph was opened. Open ${only.title} and press Contribute on its card.`); return; }
  if (!B.doc.nodes.some((n) => n.label === "Source")) {   // the intake takes one source a file
    status("Not contributed: catal-commons takes published sources, and this graph holds none, only data tables. Curate their paper into it first.");
    return;
  }
  const closed = graphLevels();                   // catal-commons is public: a graph with closed records never goes there
  if (closed.length) return labOf(B.entry) ? addUI.makePublic(B.entry.id, { contribute: true }) : contributeOpened(B);
  const unknown = unrecognizable(B.doc);           // a second click goes on, so that a sign-in window still opens in a click
  if (unknown.length && unrecognizedOk !== B.entry.id) {
    unrecognizedOk = B.entry.id;
    status(`${unknown.length === 1 ? "This paper has" : `${unknown.length} papers have`} no DOI, identifier or file digest, so catal-commons cannot tell `
      + `${unknown.length === 1 ? "it" : "them"} from a new source if contributed again (curate it again to have its DOI read, or ask the reviewer to add it). Press Contribute again to contribute anyway.`);
    return;
  }
  if (labOf(B.entry)) {                           // a private graph: always signed in with GitHub, one file per source
    if (!GH_LOGIN) { status("Not contributed: this page has no GitHub sign-in configured (site/config.js)."); return; }
    return contributeAsking(B);
  }
  if (!SERVICE || !madeHere(B.entry) && !B.receipt) return GH_LOGIN ? contributeAsking(B) : contributeOnGitHub();
  if (!token) { store.set(CONTRIB_PENDING, B.entry.id); signIn("contribute"); return; }
  contribBusy = true; renderGraphs();
  status("Contributing to catal-commons…");
  try {
    const r = await call("POST", "/contribute/check", contribBody(B));
    if (r.already) { status(ready()); return contributed(`In catal-commons already: <a href="${esc(r.already[0].url)}" target="_blank" rel="noopener">${esc(r.already[0].source)}</a>`, r.already[0].url); }
    if (r.proposed) { status(ready()); return contributed(`Proposed already: <a href="${esc(r.proposed.url)}" target="_blank" rel="noopener">pull request #${esc(r.proposed.number)}</a>`, r.proposed.url); }
    const o = await call("POST", "/contribute", contribBody(B));
    B.receipt = null;
    if (own) own.receipt = null;
    status(ready());
    contributed(o.pull_request ? `Sent to catal-commons: <a href="${esc(o.pull_request.url)}" target="_blank" rel="noopener">pull request #${esc(o.pull_request.number)}</a>, for review`
      : "In catal-commons already, or proposed", o.pull_request?.url || "");
  } catch (e) { contribBusy = false; renderGraphs(); status(`Contributing failed: ${e.message}`); }
}

async function start() {
  token = store.get("scale-token");
  try { own = JSON.parse(store.get(OWN) || "null"); } catch { own = null; }
  if (own) own.kept = true;
  readSignIn();
  renderAccount();
  try {
    const m = await (await fetch("data/graphs.json")).json();
    manifest = m.graphs || []; commonsVersion = m.commons_schema_version || "";
  } catch { manifest = []; }
  renderGraphs();
  window.onhashchange = () => openFromHash();
  $("graph-file").onchange = async (e) => {
    const f = e.target.files[0];
    e.target.value = "";                            // the same file can be opened again
    if (f) await openGraphFile(f);
  };
  let pending = null;                               // a job followed before a reload or a sign-in: follow it again
  try { pending = JSON.parse(store.get(JOB) || "null"); } catch { /* none */ }
  if (pending?.id && token && SERVICE) { openCurate(); $("curate-job").hidden = false; followJob(pending.id, !!pending.inbox); }
  const back = await addUI.restore().catch(() => 0);   // the private graphs' working copies, from this browser's storage
  if (back) status(`${back} private ${back === 1 ? "graph was" : "graphs were"} restored from this browser's storage (a working copy: download to keep it).`);
  await openFromHash();
}
async function openGraphFile(f) {
    const base = f.name.replace(/\.(json|zip)$/i, "");
    try {
      const pg = /\.zip$/i.test(f.name) ? privateGraphIn(await readZip(new Uint8Array(await f.arrayBuffer()))) : null;
      if (pg) {                                     // a private graph's download (its card's Download): the graph it was
        status(`Opening ${f.name}…`);
        const l = await addUI.reopen(pg);
        status(`${l.entry.title} is open again from its download, as the graph it was: Curate a source can add to it.`);
        return;
      }
      if (/\.zip$/i.test(f.name)) {                 // a knowledge-graph bundle (scale graph export --to kg-bundle)
        status("Reading the bundle…");
        const b = await readBundle(f, status);
        const id = `bundle-${base.replace(/\W+/g, "-")}`, title = b.version ? `${b.title} (v${b.version})` : b.title;
        // A bundle is answered over the scale-catal document it ships (--with-document): a large one is drawn a window
        // at a time from its own graph while its document is loaded into SCALE here, a piece at a time (loadDocument);
        // a small one opens as its document. One that ships none is shown and searched, never answered by a model:
        // its graph is a display form SCALE's plans do not read (noDocument).
        if (b.view) {
          bundle = { b, id, title, width: DRAW_DEFAULT, centre: null, from: 0, loaded: null, loading: !!b.document, file: f };
          await drawWindow({ centre: null, from: 0 });
          if (b.document) loadDocument(bundle);
        } else if (b.document && !documentFits(b.document.size)) {   // drawn from its own graph, never answered here
          const notAnswered = notAnsweredHere({ size: b.document.size, reason: "too_large" }, localScale());
          await openOwn({ id, title, from: "", noDocument: true, notAnswered }, null, null, b.doc);
          status(notAnswered);
        } else if (b.document) await openOwn({ id, title, from: "" }, (await readBundleDocument(f)).text);
        else await openOwn({ id, title, from: "", noDocument: true }, JSON.stringify(b.doc), null, b.doc);
      } else await openOwn({ id: `file-${base.replace(/\W+/g, "-")}`, title: base, from: "" }, await f.text());
    } catch (err) { status(ready()); alert(`Not a graph or a graph bundle: ${err.message}`); }
}

const DOWNLOAD_ICON = `<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 4 V15 M7 10 L12 15 L17 10 M5 19 H19"/></svg>`;
const labEntries = () => [...labs.values()].map((l) => l.entry);
const allEntries = () => [...labEntries(), ...(own ? [own.entry] : []), ...manifest];
function labOf(e) { return e && e.from === "lab" ? labs.get(e.id) : null; }
// Renaming the reader's own graph (the pencil on its card, when it is open). A private graph made here (Curate a source) is
// renamed in its own file, the graph's title and its manifest (pagelab.rename), so its download and its contribution
// carry the name; a graph curated or opened here is renamed in this list (kept with it in this tab), its file left as
// it is, since the service's receipt signs a curated graph unchanged. The repository's graphs keep their names.
const EDIT_ICON = `<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 20h4L19 9l-4-4L4 16v4z M13.5 6.5l4 4"/></svg>`;
// the graph whose name is being edited, the name as typed (kept through a re-render of the list), and whether its
// field is still to take the focus
let renaming = "", renameDraft = null, renameFocus = false;
// a bundle drawn a window at a time is named anew from the bundle at each window: not renamed here
const canRename = (e) => !!(labOf(e) || (own && e === own.entry && !e.windowed));
const editButton = (e) => `<button type="button" class="gx-icon-btn gx-graph-edit" data-rename-start="${esc(e.id)}" title="Rename this graph" aria-label="Rename ${esc(e.title)}">${EDIT_ICON}</button>`;
// Deleting a graph the reader made or curated here (the bin left of the pencil), after a confirmation: a private graph's
// working copy and its folder in the worker (addUI.remove), or the curated graph kept in this tab. A file opened here is
// not theirs to delete from this list; a download, or what was contributed, stays.
const DELETE_ICON = `<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 7h16 M9 7V4h6v3 M6 7l1 13h10l1-13 M10 11v5 M14 11v5"/></svg>`;
const canDelete = (e) => !!(labOf(e) || (own && e === own.entry && ["own-key", "service"].includes(e.from)));
const deleteButton = (e) => `<button type="button" class="gx-icon-btn gx-graph-edit gx-graph-delete" data-delete="${esc(e.id)}" title="Delete this graph from this browser" aria-label="Delete ${esc(e.title)}">${DELETE_ICON}</button>`;
async function deleteGraph(e) {
  const L = labOf(e);
  if (L && addUI.busyWith(L.id)) { status("Not deleted: sources are still being added to this graph."); return; }
  if (!confirm(`Delete “${e.title}” from this browser? This cannot be undone.${L && L.saved ? "" : " Unless you downloaded it, it is lost."}`)) return;
  if (L) {
    if (!await addUI.remove(L.id)) { status("Not deleted: this browser's storage did not let its working copy go. Try again."); return; }
  } else { own = null; store.set(OWN, ""); }
  inStore("sessionStorage", (s) => s.removeItem(`scale-analyze:${e.id}`));
  renderGraphs();
  if (G && (G.base || G).entry === e) {              // it was open: the first graph of the list's own takes its place
    history.replaceState(null, "", location.pathname + location.search);
    await openFromHash().catch(() => {});            // offline, say: the graph is deleted all the same
  }
  status(`Deleted: ${e.title}.`);
}
async function renameGraph(e, title) {
  title = String(title || "").replace(/\s+/g, " ").trim();
  renaming = ""; renameDraft = null;
  if (!title || title === e.title) { renderGraphs(); return; }
  const L = labOf(e);
  try {
    if (L) {
      await addUI.rename(L.id, title);                 // the graph's file; its card re-renders from it
      // open again, as Curate a source does after a change: its checksum, its bytes and SCALE's copy are the file's, and
      // Contribute names it by it
      if (G && (G.base || G).entry === e) await openGraph(L.entry, L.text, L.doc);
    } else {
      e.title = title;
      e.renamed = true;                                // a name the reader gave stays through a reload
      if (own.kept) own.kept = store.set(OWN, JSON.stringify({ entry: own.entry, text: own.text, receipt: own.receipt,
        ...(own.contributed ? { contributed: own.contributed, prUrl: own.prUrl } : {}) }));
    }
    status(`Renamed: ${title}${L ? "" : " (in this list; the graph's file is unchanged)"}.`);
  } catch (err) { status(`Not renamed: ${err.message}`); }
  renderGraphs();
}
function renameRow(e, c, open) {                      // the card's title line as a name to edit
  return `<div role="listitem" class="gx-graph-row" style="--dot:${c}"><form class="gx-graph-rename" data-rename="${esc(e.id)}">
      <span class="gx-graph-dot"></span><input type="text" class="gx-rename-in" value="${esc(renameDraft ?? e.title)}" maxlength="200" required aria-label="The graph's name">
      <button type="submit" class="gx-btn gx-btn-tiny">Save</button><button type="button" class="gx-btn gx-btn-tiny" data-rename-cancel>Cancel</button></form>`
    + `${open ? details() : ""}</div>`;
}
function wireRename(typing) {                         // typing: the caret of the field before the list was redrawn
  $("graphs").querySelectorAll("[data-rename-start]").forEach((b) => (b.onclick = (ev) => {
    ev.stopPropagation();
    renaming = b.dataset.renameStart; renameDraft = null; renameFocus = true;
    renderGraphs();
  }));
  const f = $("graphs").querySelector("form[data-rename]");
  if (!f) return;
  const e = allEntries().find((x) => x.id === f.dataset.rename), input = f.querySelector("input");
  if (!e) { renaming = ""; renameDraft = null; return; }
  const cancel = () => { renaming = ""; renameDraft = null; renderGraphs(); };
  f.onsubmit = (ev) => { ev.preventDefault(); renameGraph(e, input.value); };
  f.querySelector("[data-rename-cancel]").onclick = cancel;
  input.oninput = () => { renameDraft = input.value; };
  input.onkeydown = (ev) => { if (ev.key === "Escape") { ev.preventDefault(); cancel(); } };
  if (renameFocus) { renameFocus = false; input.focus(); input.select(); }
  else if (typing) { input.focus(); input.setSelectionRange(...typing); }
}
// A batch of Curate a source that stopped before it ended, said above the list with what to add again.
function renderInterrupted() {
  const cut = [...labs.values()].find((l) => l.interrupted);
  $("unsaved").hidden = !cut;
  if (!cut) return;
  $("unsaved").innerHTML = `<b>A batch into ${esc(trunc(cut.entry.title, 40))} stopped before it ended.</b> What it added is kept;
      not added: ${esc(cut.interrupted.join(", "))}. Curate them again with Curate a source.
      <button type="button" class="gx-btn gx-btn-tiny" data-download="${esc(cut.id)}">Download ${esc(trunc(cut.entry.title, 28))}</button>
      <button type="button" class="gx-btn gx-btn-tiny" id="interrupted-ok">Got it</button>`;
  $("unsaved").querySelectorAll("[data-download]").forEach((b) => (b.onclick = () => addUI.download(b.dataset.download)));
  $("interrupted-ok").onclick = () => addUI.dismissInterrupted(cut.id);
}
function renderGraphs() {
  renderInterrupted();
  const list = allEntries();
  if (renaming && !(G && G.entry.id === renaming)) { renaming = ""; renameDraft = null; }   // another graph was opened
  const at = document.activeElement, typing = at?.matches?.(".gx-rename-in") ? [at.selectionStart, at.selectionEnd] : null;
  // graphs of one title told apart by their order (2, 3, …), in the list and the row's tooltip
  const seen = new Map(), nth = new Map();
  for (const e of list) { const n = (seen.get(e.title) || 0) + 1; seen.set(e.title, n); if (n > 1) nth.set(e, n); }
  $("graphs").innerHTML = list.map((e) => {
    const shown = nth.has(e) ? `(${nth.get(e)}) ${e.title}` : e.title;   // first, where a cut title still shows it
    const [, c] = originOf(e), active = G && G.entry === e, open = active && !folded;
    if (renaming === e.id && canRename(e)) return renameRow(e, c, open);
    const mineRow = own && e === own.entry, sent = mineRow && sentToCommons(), L = labOf(e);
    const edit = active ? (canDelete(e) ? deleteButton(e) : "") + (canRename(e) ? editButton(e) : "") : "";
    // on the title line: a private graph's download, a contributed graph's catal-commons link. Contribute, on every
    // local graph not contributed yet, is a line of its own under the open card, so that the title keeps its room
    const sentLab = L && active && L.prUrl
      ? `<a class="gx-graph-scope gx-graph-sent" href="${esc(L.prUrl)}" target="_blank" rel="noopener" title="Contributed to catal-commons: its pull request, for a person to review">Catal-Commons</a>` : "";
    const offer = !active || !canOffer(e) ? "" : L ? (L.prUrl || !GH_LOGIN ? "" : contribButton(true, canContribute(e))) : sent ? "" : contribButton(false, canContribute(e));
    const action = L ? `${sentLab}${edit}<button type="button" class="gx-icon-btn gx-lab-dl" data-download="${esc(L.id)}" title="Download to keep: one zip (the graph, its mappings, its sources and a manifest) that Open a graph or bundle reopens as this private graph; for the graph alone as JSON, use the canvas's Download menu" aria-label="Download ${esc(e.title)}">${DOWNLOAD_ICON}</button>${originBadge(e)}` : mineRow ? (sent ? `<a class="gx-graph-scope gx-graph-sent" href="${esc(own.prUrl)}" target="_blank" rel="noopener"
        title="Contributed to catal-commons: its pull request, for a person to review">Catal-Commons</a>${edit}` : edit + originBadge(e)) : "";
    return `<div role="listitem" class="gx-graph-row${action ? " has-action" : ""}" style="--dot:${c}"><button class="gx-graph-item${active ? " is-active" : ""}" type="button" data-id="${esc(e.id)}" title="${esc(shown)}"
        aria-expanded="${open}"><span class="gx-graph-caret">${CARET}</span><span class="gx-graph-dot"></span>
        <span class="gx-graph-title">${esc(shown)}</span>${action ? "" : originBadge(e)}</button>`
      + (action ? `<span class="gx-graph-actions">${action}</span>` : "")
      + `${open ? details() : ""}${offer ? `<div class="gx-graph-offer">${offer}</div>` : ""}</div>`;
  }).join("") || `<p class="gx-muted">No graphs are listed: open a file.</p>`;
  // the title gives way to the actions laid over its row's right end, by their measured width
  $("graphs").querySelectorAll(".gx-graph-row.has-action").forEach((r) => {
    r.querySelector(".gx-graph-item").style.paddingRight = `${r.querySelector(".gx-graph-actions").offsetWidth + 17}px`;
  });
  wireContrib();
  wireRename(typing);
  $("graphs").querySelectorAll("[data-delete]").forEach((b) => (b.onclick = (ev) => {
    ev.stopPropagation();
    const e = allEntries().find((x) => x.id === b.dataset.delete);
    if (e) deleteGraph(e).catch((err) => status(`Not deleted: ${err.message}`));
  }));
  $("graphs").querySelectorAll("[data-download]").forEach((b) => (b.onclick = (ev) => { ev.stopPropagation(); addUI.download(b.dataset.download); }));
  $("graphs").querySelectorAll("[data-make-public]").forEach((b) => (b.onclick = (ev) => { ev.preventDefault(); ev.stopPropagation(); addUI.makePublic(b.dataset.makePublic); }));
  const gs = $("graph-show");
  if (gs) gs.onclick = (ev) => { ev.preventDefault(); showGraph(); };
  wireWindow();
  const st = $("schema-toggle");
  if (st) st.onclick = (ev) => { ev.preventDefault(); G.base ? leaveSchema() : showSchema(); };
  const sa = $("schema-all");
  if (sa) sa.onclick = (ev) => { ev.preventDefault(); showSchema(!S.schemaAll); };
  $("graphs").querySelectorAll(".gx-graph-item").forEach((b) => (b.onclick = (ev) => {
    if (b.classList.contains("is-active")) {      // the open graph: its row folds and unfolds its facts (in the schema
      if (G.base && !ev.target.closest(".gx-graph-caret")) { leaveSchema(); return; }   // view, only its caret does)
      folded = !folded;
      renderGraphs();
      $("graphs").querySelector(".gx-graph-item.is-active")?.focus();
      return;
    }
    const e = allEntries().find((x) => x.id === b.dataset.id);
    if (e) location.hash = `g=${encodeURIComponent(e.id)}`;
  }));
}
function details() {
  const B = G.base || G;                          // in the schema view, the facts are still the graph's
  const g = B.doc.graph || {}, e = B.entry, L = labOf(e);
  const facts = [
    ["Type", `<a href="#" id="graph-show" title="Show the graph on the canvas">Knowledge graph</a>${G.base ? "" : ` <span class="gx-subtle">(shown)</span>`}${synthetic(e) ? ` <span class="gx-warn" title="made up to show the format, not evidence about the world">synthetic example</span>` : ""}`],
    ["Size", `${B.doc.nodes.length.toLocaleString()} nodes · ${B.doc.links.length.toLocaleString()} rels · ${B.props.toLocaleString()} props`],
    g.version ? ["Release", esc(g.version)] : null,
    // a private graph made here: Make public… makes a public copy of the
    // sources the reader chooses (Curate a source's makePublic); this one stays as it is
    ["Visibility", visibilityText(e) + (L && accessKey(e) !== "public" ? ` · <a href="#" data-make-public="${esc(L.id)}"
      title="Make a public copy of this graph with the sources you choose; this one stays private">Make public…</a>` : "")],
    g.created || g.date ? ["Created", esc(g.created || g.date)] : null,
    e.windowed ? null : ["Checksum", B.sha ? `<span class="gx-sha" title="sha256 ${esc(B.sha)}">${esc(B.sha.slice(0, 12))}…</span>` : "…"],
    ...windowRows(e),
    ["Source", L ? "added by you in this browser" : e.from === "service" ? "curated by the service just now" : e.from === "own-key" ? "curated by you, in this browser" : e.from ? `<a href="https://github.com/trace-ai-org/scale/tree/main/${esc(e.from)}">${esc(e.from)}</a>` : "a file on this computer"],
    ["Schema", `<a href="#" id="schema-toggle" title="${G.base ? "Back to the graph" : "Show the schema on the canvas"}">${esc(g.schema || "scale-catal")} v${esc(g.schema_version || "?")}</a>${G.base ? ` <span class="gx-subtle">(shown)</span>` : ""}<br>
      ${schemaUse(B, g.schema_version)}`],
  ].filter(Boolean);
  return `<div class="gx-graph-detail"><dl class="gx-facts">${facts.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join("")}</dl></div>`;
}

// A bundle with more records than the explorer draws at once is drawn a window at a time (bundle.js): its sources in
// an order (by year, the oldest first; or around a source, those most like it first) and as many records as the
// reader sets (the width). The arrows step from one window to the next, so that the windows cover the whole graph; a
// double-click on a record, or a search match not drawn, draws around its source; a year jumps in the order by year.
// The window is a display of the bundle's own graph; questions, search and answers read the bundle's scale-catal document
// once it is loaded into SCALE here (bundle.loaded: its file and access levels), whichever window is drawn.
let bundle = null;                                 // { b, id, title, width, centre, from, drawn, loaded, loading }
async function drawWindow({ centre = bundle.centre, from = 0, focus = null } = {}) {
  const { b } = bundle;
  status(centre == null ? `Drawing records from ${from.toLocaleString()} on…` : `Drawing around “${trunc(b.sources[centre].title, 60)}”…`);
  await new Promise((r) => setTimeout(r, 30));       // the status shows before the work
  const w = b.view(centre, from, bundle.width);
  Object.assign(bundle, { centre, from: w.from, drawn: w });
  await openOwn({ id: bundle.id, title: bundle.title, from: "", windowed: true, ...(b.document ? {} : { noDocument: true }) }, null, null, w.doc);
  holdDocument(bundle);
  status(`Records ${w.from.toLocaleString()}–${w.to.toLocaleString()} of ${w.total.toLocaleString()} drawn. Search covers them all.`);
  if (focus && G.byId.has(focus)) goTo(focus);
}
// the window on screen reads the bundle's loaded document: SCALE's tools run on its file, the egress gate reads its levels
function holdDocument(bd) {
  if (!bd.loaded || bundle !== bd || G?.entry.id !== bd.id || !G.entry.windowed) return;
  Object.assign(G, { file: bd.loaded.file, loaded: true, closedLevels: bd.loaded.levels });
  verifyExamples(G);
}
// The bundle's scale-catal document, into the page's SCALE worker a few MB at a time as the zip is read (never one text
// here), its sha256 checked by the worker, each record's access kept for the egress gate; then read by SCALE and queried
// once (the worker's load: ScaleToolkit.prepare), and only then said to be answered here. A document larger than the
// page holds (documentFits, a measured limit) is not loaded; one SCALE cannot read or hold here is dropped. Either way
// the status says so plainly, no question is offered and the reader is told how to have its questions answered.
async function loadDocument(bd) {
  if (await localDocument(bd)) return;
  const d = bd.b.document, file = `${bd.id}.scale.json`, t0 = performance.now();
  const fail = (why) => {
    bd.failed = notAnsweredHere({ size: d.size, ...why }, localScale(bd));
    if (bundle === bd) { renderGraphs(); status(bd.failed); }
  };
  if (!documentFits(d.size)) { bd.loading = false; return fail({ reason: "too_large" }); }
  try {
    await rpc({ op: "open", name: file });
    const r = await streamDocument(d, (bytes) => rpc({ op: "append", name: file, bytes }), (t) => { if (bundle === bd) status(t); });
    await rpc({ op: "close", name: file, sha256: d.sha256 });
    if (bundle === bd) status(`Reading the bundle's document (${Math.round(r.bytes / 1e6).toLocaleString()} MB) into SCALE here…`);
    const held = await rpc({ op: "load", name: file });
    if (held.error) return fail({ reason: held.reason, error: held.error });
    bd.loaded = { file, levels: closedLevels(r.access), records: r.nodes + r.links };
    holdDocument(bd);
    if (bundle === bd) {
      renderGraphs();
      status(`The bundle's document (${bd.loaded.records.toLocaleString()} records, ${Math.round(r.bytes / 1e6).toLocaleString()} MB) is read by SCALE here in ${
        ((performance.now() - t0) / 1000).toFixed(1)} s: questions are answered over the whole bundle.`);
    }
  } catch (err) {
    fail({ reason: outOfMemory(err.message) ? "memory" : "", error: err.message || String(err) });
  } finally { bd.loading = false; }
}
// SCALE on the reader's computer (localscale.js), when connected and serving the bundle's document (its sha256 the one
// bundle.json names): the document is not loaded here, and every tool call on it runs there. A server serving another
// document is refused, said, and nothing is loaded here either; one that does not answer leaves the page to load it.
async function localDocument(bd) {
  if (!local.base) return false;
  const file = `${bd.id}.scale.json`;
  try {
    await local.connect(local.base);                // what it serves now
    // given the bundle's zip when it does not hold its document (a server started without --graph: scale serve --install)
    const s = await local.provide(bd.b.document.sha256, bd.file ? async () => bd.file : null, (t) => { if (bundle === bd) status(t); });
    local.bind(file, s);
    Object.assign(bd, { loaded: { file, levels: closedLevels(s.access), records: s.nodes + s.links, local: local.base }, loading: false, failed: "" });
    holdDocument(bd);
    if (bundle === bd) { renderGraphs(); status(localReady(s)); }
    return true;
  } catch (err) {
    if (!err.mismatch) { if (bundle === bd) status(err.message); return false; }
    Object.assign(bd, { failed: err.message, loading: false });
    if (bundle === bd) status(err.message);
    return true;
  }
}
// A graph opened whole: answered there when the server serves this very file (its sha256), else in this browser.
async function localGraph(g, text) {
  // a bundle's display graph (noDocument) is not its document: never given to SCALE as one
  if (!local.base || g.entry.noDocument) return false;
  const h = g.sha || await sha256(text);
  g.sha = h;
  try {
    await local.connect(local.base);
    const s = await local.provide(h, async () => g.blob || new Blob([text]), (t) => { if (G === g) status(t); });
    local.bind(g.file, s);
    g.loaded = true; g.local = true;
    if (G === g) { renderGraphs(); syncAnalyze(); status(localReady(s)); }
    verifyExamples(g);
    return true;
  } catch (err) {
    status(`${err.message} It is loaded into SCALE in this browser instead.`);
    return false;
  }
}
const localReady = (s) => `Questions are answered by SCALE on this computer (${local.base}) over the whole document (${(s.nodes + s.links).toLocaleString()} records).`;
// Connected, disconnected or reconnected (the menu): the open graph is bound to the server, or back to this browser.
function localChanged() {
  if (bundle && G?.entry.id === bundle.id && bundle.b.document) {
    if (local.base) localDocument(bundle);
    else if (bundle.loaded?.local) { Object.assign(bundle, { loaded: null, loading: true, failed: "" }); G.loaded = false; loadDocument(bundle); }
  } else if (G && G.doc && !G.entry.windowed && G.entry.id !== bundle?.id) {
    const g = G, text = JSON.stringify(g.doc);
    if (local.base) localGraph(g, g.sha ? "" : text);
    else if (g.local) { g.local = false; g.loaded = false; rpc({ op: "put", name: g.file, text }).then(() => { g.loaded = true; status(ready()); }); }
  }
}
// Where the page offers to answer a document it cannot hold: through SCALE on the reader's computer (Local SCALE,
// localscale.js), unless the page is already connected to one.
function localScale(_bd) { return local.base ? "" : LOCAL_OFFER; }
function windowRows(e) {
  if (!e.windowed || bundle?.id !== e.id || !bundle.drawn) return [];
  const { b, drawn: w, width } = bundle, span = w.years ? ` · ${w.years[0] === w.years[1] ? w.years[0] : `${w.years[0]}–${w.years[1]}`}` : "";
  return [
    ["Order", w.order === "year" ? "Sources by year, the oldest first"
      : `Around <a href="#" id="window-centre" title="${esc(w.title)}">${esc(trunc(w.title, 44))}</a>${w.year ? ` (${w.year})` : ""}, the sources most
        like it first · <a href="#" id="window-by-year">by year</a>`],
    ["Window", `<div class="gx-window"><button type="button" class="gx-btn gx-btn-tiny" id="window-prev" title="The window before"${w.from ? "" : " disabled"}>◀</button>
      <span>records ${w.from.toLocaleString()}–${w.to.toLocaleString()} of ${w.total.toLocaleString()}${span}</span>
      <button type="button" class="gx-btn gx-btn-tiny" id="window-next" title="The window after"${w.to < w.total ? "" : " disabled"}>▶</button></div>
      <input type="range" class="gx-range" id="window-from" min="0" max="${w.total - 1}" step="1000" value="${w.from}" aria-label="Where the window starts">
      <span class="gx-subtle">${w.sources.toLocaleString()} sources; ${w.records.toLocaleString()} records drawn with what they link to</span>`],
    ["Width", `<input type="range" class="gx-range" id="window-width" min="5000" max="80000" step="5000" value="${width}"
      aria-label="Records drawn at once"><span id="window-width-n">${width.toLocaleString()}</span> records at once`],
    ["Go to", `<select class="gx-select" id="window-year" aria-label="Where a year's sources begin, in the order by year"><option value="">a year…</option>${
      b.years.map((y) => `<option value="${y}">${y}</option>`).join("")}</select>`],
  ];
}
function wireWindow() {
  if (!$("window-from") || !bundle?.drawn) return;
  const w = bundle.drawn, go = (from) => drawWindow({ from });
  $("window-prev").onclick = () => go(Math.max(0, w.from - bundle.width));
  $("window-next").onclick = () => go(w.to);
  const f = $("window-from"), r = $("window-width"), y = $("window-year");
  f.onchange = () => go(Number(f.value));
  r.oninput = () => { $("window-width-n").textContent = Number(r.value).toLocaleString(); };
  r.onchange = () => { bundle.width = Number(r.value); go(w.from); };
  y.onchange = () => { if (y.value) drawWindow({ centre: null, from: bundle.b.startOf(Number(y.value)) }); };
  $("window-centre")?.addEventListener("click", (ev) => { ev.preventDefault(); goTo(w.source); });
  $("window-by-year")?.addEventListener("click", (ev) => { ev.preventDefault(); drawWindow({ centre: null, from: 0 }); });
}
// Why a reader who has a model (their own key, or the service) sees search matches and not an answer, said above them,
// or "" when a model answers. A bundle without its document is never answered: its graph is a display form (values in
// one unit per property, some kept only as text, ids of its own) that SCALE's query plans do not read.
function noModelNote() {
  if (!G || !(ownKey || (SERVICE && token))) return "";
  const say = (t) => `<p class="gx-card-warn">${t}</p>`;
  if (G.entry.notAnswered) return say(`No model was asked. ${esc(G.entry.notAnswered)}`);
  if (G.entry.noDocument) return say(`No model was asked: this bundle ships no scale-catal document, only the format's display
    graph, which SCALE's query plans do not read soundly, so these are search matches. To have its questions answered, export
    it with its document: <code>scale graph export GRAPH --to kg-bundle --with-document --out DIR --bundle-id ID</code>, and open
    that bundle.`);
  if (G.entry.windowed && bundle?.loading) return say("No model was asked yet: the bundle's document is still loading into SCALE here (the status line says how far). Ask again once it has loaded.");
  if (G.entry.windowed && bundle?.failed) return say(`No model was asked. ${esc(bundle.failed)}`);
  if (G.failed) return say(`No model was asked. ${esc(G.failed)}`);
  if (G.entry.windowed && G.loaded && !ownKey) return say("The service answers a graph opened whole; a bundle drawn a window at a time is answered in this page, with your own API key.");
  return "";
}
// The bundle is searched whole: a record not drawn is drawn around its own source when chosen.
async function searchBundle(q) {
  leaveSchema();
  card("Matching records", `<p class="gx-meta">Searching all ${bundle.b.records.toLocaleString()} records…</p>`);
  await new Promise((r) => setTimeout(r, 30));
  const t0 = performance.now(), hits = bundle.b.search(q, 50), ms = Math.round(performance.now() - t0);
  S.match = new Set(hits.map((h) => h.record).filter((id) => G.byId.has(id)));
  const missing = [...S.match].filter((id) => !S.nodes.some((n) => n.id === id));
  if (missing.length) { missing.forEach((id) => S.extra.add(id)); draw(); } else markMatches();
  const shown = S.nodes.filter((n) => S.match.has(n.id));
  if (shown.length) setTimeout(() => { S.viewMoved = true; fit(false, shown); }, 300);
  card(`Matching records · ${hits.length}${hits.length === 50 ? "+" : ""}`, noModelNote() + (hits.length ? hits.map((h) => `<div class="gx-hit" data-id="${esc(h.record)}" data-source="${h.source ?? ""}">
      <div class="gx-quote">“${esc(trunc(h.text, 260))}”</div>
      <div class="gx-meta">${esc(h.label)}: ${esc(trunc(h.name, 60))} · ${esc(trunc(h.sourceTitle, 80))}${h.year ? ` (${h.year})` : ""}${
        G.byId.has(h.record) ? "" : " · <i>not drawn yet: a click draws around it</i>"}</div></div>`).join("")
    : `<p>Nothing in the ${bundle.b.records.toLocaleString()} records matches “${esc(q)}”: a record matches when its text holds
      every word searched for. Search for a few words (a catalyst, a product, a property).</p>`)
    + `<p class="gx-meta">Searched every record of the bundle for every word (${ms.toLocaleString()} ms).</p>`);
  $("card-body").querySelectorAll(".gx-hit").forEach((el) => (el.onclick = () => {
    const id = el.dataset.id, s = el.dataset.source;
    if (G.byId.has(id)) goTo(id); else if (s !== "") drawWindow({ centre: Number(s), from: 0, focus: id });
  }));
}

// ------------------------------------------------------------------------------------------ a large graph: a canvas
// A graph of more than CANVAS_GRAPH records is drawn on a canvas, not as SVG elements, and laid out off the page's
// thread (layout.js): the page stays responsive while the layout settles, and moving or zooming redraws at once.
const layout = { worker: null, run: 0, running: false };
const HINT = document.querySelector(".gx-hint").textContent;
function hint() {
  document.querySelector(".gx-hint").textContent = !S.big ? HINT : G?.entry.windowed
    ? "A window of the bundle: its card's arrows step through the whole graph · click a record for its details · double-click one to draw around its source · search covers every record"
    : "A large graph, drawn on a canvas · scroll to zoom · click a record for its details · double-click one to expand its neighbourhood";
}
function drawCanvas() {
  S.sim?.stop();
  S.big = true;
  S.zoom.scaleExtent([0.005, 4]);                     // a large graph is seen whole from further away
  d3.select("#nodes").selectAll("*").remove(); d3.select("#links").selectAll("*").remove();
  $("gx-canvas").hidden = false;
  S.at = new Map(S.nodes.map((d) => [d.id, d]));
  S.nodeGroups = new Map(); S.linkGroups = new Map();
  for (const d of S.nodes) { d.r = radius(d.id); const c = colourForKind(d.label); (S.nodeGroups.get(c) || S.nodeGroups.set(c, []).get(c)).push(d); }
  for (const e of S.links) {
    const a = S.at.get(e.source), b = S.at.get(e.target), c = colourForEdge(e.type);
    if (a && b) (S.linkGroups.get(c) || S.linkGroups.set(c, []).get(c)).push([a, b]);
  }
  S.quad = null;
  S.draw = () => { if (!S.frame) S.frame = requestAnimationFrame(paint); };
  S.sim = { alpha: () => (layout.running ? 0.5 : 0), alphaMin: () => 0.001, alphaTarget() { return this; }, stop: layoutStop, restart() { layoutRun(); return this; } };
  S.viewMoved = false;
  hint();
  if (S.layout !== "force") applyLayout(S.layout, false); else layoutRun();
}
function leaveCanvas() {
  layoutStop();
  S.big = false;
  S.zoom.scaleExtent([0.05, 4]);
  $("gx-canvas").hidden = true;
  hint();
}
// records new to the canvas start beside the others of their source (REPORTED_IN): each source's records in a disc,
// the sources on a spiral, the largest in the middle; the layout then has little left to do
function seed(W, H) {
  const fresh = S.nodes.filter((d) => !Number.isFinite(d.x));
  if (!fresh.length) return;
  const group = new Map();
  for (const e of G.doc.links) if (e.type === PROVENANCE_EDGE && !group.has(e.source)) group.set(e.source, e.target);
  const members = new Map();
  for (const d of fresh) { const g = group.get(d.id) ?? (d.label === PROVENANCE_KIND ? d.id : ""); (members.get(g) || members.set(g, []).get(g)).push(d); }
  const cell = 26;
  let filled = 0, k = 0;
  for (const list of [...members.values()].sort((a, b) => b.length - a.length)) {
    const r = cell * Math.sqrt(filled + list.length / 2), a = k++ * 2.399963, spread = (cell * Math.sqrt(list.length)) / 2;
    const cx = W / 2 + r * Math.cos(a), cy = H / 2 + r * Math.sin(a);
    for (const d of list) { const t = Math.random() * 2 * Math.PI, s = spread * Math.sqrt(Math.random()); d.x = cx + s * Math.cos(t); d.y = cy + s * Math.sin(t); }
    filled += list.length;
  }
}
function layoutRun() {
  const [W, H] = size(), n = S.nodes.length, at = new Map(S.nodes.map((d, i) => [d.id, i]));
  seed(W, H);
  const x = new Float32Array(n), y = new Float32Array(n), degree = new Uint16Array(n), links = new Int32Array(2 * S.links.length);
  S.nodes.forEach((d, i) => { x[i] = d.x; y[i] = d.y; degree[i] = Math.min(65535, S.degree.get(d.id) || 0); });
  S.links.forEach((e, k) => { links[2 * k] = at.get(e.source.id ?? e.source); links[2 * k + 1] = at.get(e.target.id ?? e.target); });
  if (!layout.worker) {
    layout.worker = new Worker("layout.js");
    layout.worker.onmessage = ({ data }) => {
      if (data.run !== layout.run || !S.big) return;
      const p = data.pos;
      S.nodes.forEach((d, i) => { d.x = p[2 * i]; d.y = p[2 * i + 1]; });
      S.quad = null;
      layout.running = !data.done;
      S.draw();
      if (!S.viewMoved) fit(!data.done);
    };
  }
  layout.running = true;
  layout.worker.postMessage({ op: "layout", run: ++layout.run, x, y, links, degree, alpha: 0.6, distance: 55, charge: -110, cx: W / 2, cy: H / 2 },
    [x.buffer, y.buffer, links.buffer, degree.buffer]);
}
function layoutStop() {
  layout.running = false;
  if (layout.worker) layout.worker.postMessage({ op: "stop", run: ++layout.run });
}
function paint() {
  S.frame = 0;
  if (!S.big) return;
  const c = $("gx-canvas"), [W, H] = size(), dpr = window.devicePixelRatio || 1;
  if (c.width !== Math.round(W * dpr) || c.height !== Math.round(H * dpr)) { c.width = Math.round(W * dpr); c.height = Math.round(H * dpr); }
  const ctx = c.getContext("2d"), t = d3.zoomTransform(svg.node()), m = S.match, css = getComputedStyle(document.documentElement);
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, W, H);
  ctx.setTransform(dpr * t.k, 0, 0, dpr * t.k, dpr * t.x, dpr * t.y);
  ctx.lineWidth = 1 / t.k;
  ctx.globalAlpha = m ? 0.08 : 0.35;
  for (const [colour, list] of S.linkGroups) {
    ctx.strokeStyle = colour;
    ctx.beginPath();
    for (const [a, b] of list) { ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); }
    ctx.stroke();
  }
  const tiny = t.k * NODE_R_MIN < 1.5;              // far away, a record is a square of a pixel or two
  ctx.globalAlpha = m ? 0.25 : 0.9;
  for (const [colour, list] of S.nodeGroups) {
    ctx.fillStyle = colour;
    ctx.beginPath();
    for (const d of list) {
      if (tiny) ctx.rect(d.x - d.r, d.y - d.r, 2 * d.r, 2 * d.r);
      else { ctx.moveTo(d.x + d.r, d.y); ctx.arc(d.x, d.y, d.r, 0, 2 * Math.PI); }
    }
    ctx.fill();
  }
  ctx.globalAlpha = 1;
  const ring = (d, w) => { ctx.beginPath(); ctx.arc(d.x, d.y, d.r + 3 / t.k, 0, 2 * Math.PI); ctx.lineWidth = w / t.k; ctx.stroke(); };
  ctx.strokeStyle = css.getPropertyValue("--select").trim() || "#ffae3a";
  if (m) for (const d of S.nodes) if (m.has(d.id)) { ctx.fillStyle = colourForKind(d.label); ctx.beginPath(); ctx.arc(d.x, d.y, d.r, 0, 2 * Math.PI); ctx.fill(); ring(d, 1.5); }
  const sel = S.selected && S.at.get(S.selected);
  if (sel) ring(sel, 3);
  snapshot(c, t);
  if (t.k >= FAR_ZOOM) {                             // near enough, the names of the records in view
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.font = "11px system-ui, sans-serif";
    ctx.fillStyle = getComputedStyle(document.body).color;
    let shown = 0;
    for (const d of S.nodes) {
      const sx = t.x + d.x * t.k, sy = t.y + d.y * t.k;
      if (sx < 0 || sy < 0 || sx > W || sy > H) continue;
      ctx.fillText(trunc(d.name, 22), sx + d.r * t.k + 3, sy + 4);
      if (++shown >= 600) break;
    }
  }
}
// While the view moves, a large graph's last picture moves with it, scaled and shifted at once; the graph is drawn anew
// when the view stops. (The names, drawn on top, come back with that new picture.)
const SNAP_GRAPH = 20000;
function snapshot(c, t) {
  if (S.nodes.length < SNAP_GRAPH) { S.snapAt = null; return; }
  S.snap ||= document.createElement("canvas");
  if (S.snap.width !== c.width || S.snap.height !== c.height) { S.snap.width = c.width; S.snap.height = c.height; }
  const ctx = S.snap.getContext("2d");
  ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.clearRect(0, 0, c.width, c.height); ctx.drawImage(c, 0, 0);
  S.snapAt = { k: t.k, x: t.x, y: t.y };
}
function moved() {
  if (!S.snapAt) { S.draw(); return; }
  if (!S.quick) S.quick = requestAnimationFrame(() => {
    S.quick = 0;
    const c = $("gx-canvas"), ctx = c.getContext("2d"), t = d3.zoomTransform(svg.node()), a = S.snapAt, k = t.k / a.k, dpr = window.devicePixelRatio || 1;
    ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.clearRect(0, 0, c.width, c.height);
    ctx.drawImage(S.snap, dpr * (t.x - a.x * k), dpr * (t.y - a.y * k), S.snap.width * k, S.snap.height * k);
  });
  clearTimeout(S.still);
  S.still = setTimeout(() => S.draw(), 160);
}
// the record under the pointer, if any
function hit(ev) {
  const t = d3.zoomTransform(svg.node()), [px, py] = t.invert(d3.pointer(ev, svg.node()));
  S.quad ||= d3.quadtree(S.nodes, (d) => d.x, (d) => d.y);
  const d = S.quad.find(px, py, NODE_R_MAX + 8 / t.k);
  return d && Math.hypot(d.x - px, d.y - py) <= d.r + 6 / t.k ? d.id : null;
}

// ------------------------------------------------------------------------------------------ the schema view
// The graph's schema as the graph uses it: a node per label, a link per label -> relationship type -> label, each with
// the properties its records carry and how many of them carry each. It is drawn on the canvas in place of the graph
// (G.base keeps the graph); search, questions and the tools still read the graph.
const SCHEMA = "schema:";
// the schema a graph pins, as the site build wrote it (data/schemas/<version>.json): every label and link type of that
// version, so that two graphs of one version show the same schema and say how much of it they use
const SPECS = new Map();
function schemaSpec(v) {
  if (!v) return null;
  if (!SPECS.has(v)) {
    SPECS.set(v, undefined);
    fetch(`data/schemas/${encodeURIComponent(v)}.json`).then((r) => (r.ok ? r.json() : null)).catch(() => null)
      .then((s) => { SPECS.set(v, s || null); if (s) renderGraphs(); });
  }
  return SPECS.get(v) || null;
}
function schemaUse(B, v) {
  const sp = schemaSpec(v), props = schemaPropCount(B).toLocaleString();
  if (!sp) return `${B.labels.size} labels · ${B.rels.size} link types · ${props} props in use`;
  const nl = Object.keys(sp.labels).length, ne = Object.keys(sp.edges).length;
  return `<span title="This graph uses ${B.labels.size} of the ${nl} labels and ${B.rels.size} of the ${ne} link types that ${esc(sp.schema || "the schema")} ${esc(sp.version)} defines">${B.labels.size} of ${nl} labels · ${B.rels.size} of ${ne} link types in use</span> · ${props} props${G?.base ? ` · <a href="#" id="schema-all">${S.schemaAll ? "only those in use" : `show all ${nl} labels`}</a>` : ""}`;
}
function schemaOf(B, all = false) {
  const nodes = new Map(), links = new Map();
  const tally = (into, props) => { for (const k of Object.keys(props || {})) into.set(k, (into.get(k) || 0) + 1); };
  for (const n of B.doc.nodes) {
    const s = nodes.get(n.label) || nodes.set(n.label, { n: 0, props: new Map() }).get(n.label);
    s.n += 1; tally(s.props, n.props);
  }
  for (const e of B.doc.links) {
    const a = B.byId.get(e.source)?.label ?? "?", b = B.byId.get(e.target)?.label ?? "?", key = `${a}|${e.type}|${b}`;
    const s = links.get(key) || links.set(key, { a, b, type: e.type, n: 0, props: new Map() }).get(key);
    s.n += 1; tally(s.props, e.props);
  }
  const props = (s, what) => Object.fromEntries([["records", `${s.n.toLocaleString()} ${what}`],
    ...[...s.props].sort((x, y) => y[1] - x[1] || x[0].localeCompare(y[0]))
      .map(([k, c]) => [k === "name" || k === "records" ? `${k} (property)` : k, `on ${c.toLocaleString()} of ${s.n.toLocaleString()}`])]);
  const sp = all ? schemaSpec(B.doc.graph?.schema_version) : null;
  if (sp) {                                       // the labels of the version the graph never uses, greyed on the canvas
    for (const [l, d] of Object.entries(sp.labels)) {
      if (nodes.has(l)) continue;
      const can = Object.entries(sp.edges).filter(([, e]) => e.from.includes(l) || e.to.includes(l)).map(([t]) => t);
      nodes.set(l, { n: 0, props: new Map(), unused: { module: d.module, properties: d.properties.length, links: can } });
    }
  }
  return {
    graph: { title: `Schema of ${B.doc.graph?.title || B.entry.title}` },
    nodes: [...nodes].map(([l, s]) => ({ id: `${SCHEMA}label/${l}`, label: l, props: s.unused
      ? { name: l, records: "none in this graph", module: s.unused.module, "properties defined": s.unused.properties,
          "link types it can take": s.unused.links.join(", ") || "none" }
      : { name: l, ...props(s, s.n === 1 ? "record" : "records") } })),
    links: [...links.values()].map((s) => ({ id: `${SCHEMA}rel/${s.a}/${s.type}/${s.b}`, type: s.type, source: `${SCHEMA}label/${s.a}`,
      target: `${SCHEMA}label/${s.b}`, props: props(s, s.n === 1 ? "link" : "links") })),
  };
}
function schemaPropCount(B) {
  const seen = new Set();
  for (const n of B.doc.nodes) for (const k of Object.keys(n.props || {})) seen.add(`${n.label}.${k}`);
  for (const e of B.doc.links) for (const k of Object.keys(e.props || {})) seen.add(`${e.type}.${k}`);
  return seen.size;
}
function showSchema(all = false) {
  if (!G) return;
  if (G.base) { const keep = G.base; leaveSchema(); if (G !== keep) return; }
  S.schemaAll = all;
  const B = G, doc = schemaOf(B, all);
  const byId = new Map(doc.nodes.map((n) => [n.id, n])), out = new Map(), inn = new Map();
  for (const e of doc.links) {
    (out.get(e.source) || out.set(e.source, []).get(e.source)).push(e);
    (inn.get(e.target) || inn.set(e.target, []).get(e.target)).push(e);
  }
  B.view = { kind: S.kind, rel: S.rel, sources: S.sources, hidden: S.hidden, extra: S.extra, pos: S.pos };
  G = { ...B, doc, byId, out, inn, base: B };
  const used = new Set(doc.nodes.filter((n) => n.props.records !== "none in this graph").map((n) => n.id));
  Object.assign(S, { kind: null, rel: null, sources: true, hidden: new Set(), extra: new Set(),
    match: used.size < doc.nodes.length ? used : null, selected: null, pos: new Map(), nodes: [] });
  $("card").hidden = true;
  renderGraphs(); renderLegend(); showLegend(); draw();
  const v = B.doc.graph?.schema_version, sp = schemaSpec(v);
  status(all && sp
    ? `All ${doc.nodes.length} labels of ${sp.schema || "the schema"} ${sp.version}: the ${used.size} ${B.entry.title} uses, and the rest greyed (click one for the links it can take). Click Knowledge graph or its name on the left to go back.`
    : `The schema in use by ${B.entry.title}: ${doc.nodes.length} labels, ${doc.links.length} label-to-label relationships${sp ? ` (of the ${Object.keys(sp.labels).length} labels ${sp.schema || "the schema"} ${sp.version} defines)` : ""}. Click Knowledge graph or its name on the left to go back.`);
}
function leaveSchema() {
  if (!G || !G.base) return;
  const B = G.base;
  G = B;
  Object.assign(S, { ...B.view, match: null, selected: null, nodes: [] });
  $("card").hidden = true;
  renderGraphs(); renderLegend(); showLegend(); draw();
  status(ready());
}

// the graph itself on the canvas: back from the schema, else fitted to the view
function showGraph() {
  if (!G) return;
  if (G.base) leaveSchema(); else fit();
}

async function openFromHash() {
  const want = new URLSearchParams(location.hash.slice(1)).get("g");
  if (labs.has(want)) {
    const L = labs.get(want);
    if (!(G && G.entry === L.entry && G.doc === L.doc)) await openGraph(L.entry, L.text, L.doc);
    return;
  }
  if (own && own.entry.id === want) {
    if (!(G && G.entry === own.entry)) await showOwn();
    return;
  }
  const entry = manifest.find((g) => g.id === want) || manifest[0];
  if (!entry || (G && G.entry === entry)) return;
  status(`Loading ${entry.title}…`);
  $("empty").hidden = false;
  $("empty").innerHTML = `<p>Loading graph…</p>`;
  const text = await (await fetch(entry.path)).text();
  await openGraph(entry, text);
}

async function openGraph(entry, text, doc = null) {
  doc ||= JSON.parse(text);
  if (!Array.isArray(doc.nodes) || !Array.isArray(doc.links)) throw new Error("no nodes and links");
  const byId = new Map(doc.nodes.map((n) => [n.id, n]));
  const out = new Map(), inn = new Map(), labels = new Map(), rels = new Map();
  let props = 0;
  for (const n of doc.nodes) { labels.set(n.label, (labels.get(n.label) || 0) + 1); props += Object.keys(n.props || {}).length; }
  for (const e of doc.links) {
    (out.get(e.source) || out.set(e.source, []).get(e.source)).push(e);
    (inn.get(e.target) || inn.set(e.target, []).get(e.target)).push(e);
    rels.set(e.type, (rels.get(e.type) || 0) + 1);
    props += Object.keys(e.props || {}).length;
  }
  kindColour.clear(); edgeColour.clear();
  [...labels].sort((a, b) => b[1] - a[1]).forEach(([l]) => colourForKind(l));
  [...rels].sort((a, b) => b[1] - a[1]).forEach(([t]) => colourForEdge(t));
  // blob: the bytes opened, which Local SCALE is given when its server does not hold this graph (localGraph)
  G = { entry, file: `${entry.id}.json`, doc, byId, out, inn, labels, rels, props, stewards: stewardRecords(doc), sha: "", blob: text ? new Blob([text]) : null };
  resetAnalyze();
  folded = false;
  Object.assign(S, { kind: null, rel: null, sources: false, hidden: new Set(), extra: new Set(), match: null, selected: null, pos: new Map(), nodes: [] });
  $("card").hidden = true;
  renderGraphs();
  renderLegend();
  showLegend();
  draw();
  const g = G;
  if (!text) return;                                // a bundle drawn around a source: the bundle searches itself
  if (await localGraph(g, text)) return;            // answered by SCALE on the reader's computer
  sha256(text).then((h) => { if (G && G.entry === entry) { G.sha = h; renderGraphs(); } });
  syncAnalyze();
  // stored, then read by SCALE and queried once (the worker's load): only then is it answered here; one SCALE cannot
  // read or hold is said so, and no question is offered for it
  const cannot = (why) => { g.failed = notAnsweredHere({ what: "this graph", ...why }, localScale()); if (G === g) status(g.failed); };
  await rpc({ op: "put", name: G.file, text }).then(() => rpc({ op: "load", name: g.file }))
    .then((held) => {
      if (held.error) return cannot({ reason: held.reason, error: held.error });
      g.loaded = true; syncAnalyze(); verifyExamples(g);
    })
    .catch((err) => cannot({ reason: outOfMemory(err.message) ? "memory" : "", error: err.message }));
  if (G !== g || g.failed) return;
  status(ready());
  if (!$("analyze").hidden) renderAnalyze();       // Analyze, open, reads the graph now loaded
  warm(g);
}
async function sha256(text) {
  try {
    const buf = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
    return [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");
  } catch { return ""; }
}
// The first search of a graph builds its evidence index (seconds for thousands of quotes); build it now, while the
// reader looks at the graph. The toolkit keeps it with the loaded graph.
async function warm(g) {
  if (!g.doc.nodes.some((n) => (n.props?.evidence || []).some((e) => e.quote))) return;
  status("Indexing the evidence…");
  try { await scale("search", { query: "catalyst", k: 1 }); } catch { /* reported when the reader searches */ }
  if (G === g) status(ready());
}

// ------------------------------------------------------------------------------------------ colours, names, values
function colourForKind(k) { if (!kindColour.has(k)) kindColour.set(k, KIND_PALETTE[kindColour.size % KIND_PALETTE.length]); return kindColour.get(k); }
// one arrowhead per edge colour, filled with it, so a link's head is the colour of its line (an attribute, not a style,
// so that an exported SVG keeps it)
d3.select("#gx-defs").selectAll("marker").data(EDGE_PALETTE).join("marker")
  .attr("id", (_, i) => `gx-arrow-${i}`).attr("viewBox", "0 -5 10 10").attr("refX", 9).attr("refY", 0)
  .attr("markerWidth", 10).attr("markerHeight", 10).attr("orient", "auto").attr("markerUnits", "userSpaceOnUse")
  .append("path").attr("d", "M0,-5 L10,0 L0,5").attr("fill", (c) => c).attr("fill-opacity", 0.8);
const arrowFor = (t) => `url(#gx-arrow-${EDGE_PALETTE.indexOf(colourForEdge(t))})`;
function colourForEdge(t) { if (!edgeColour.has(t)) edgeColour.set(t, EDGE_PALETTE[edgeColour.size % EDGE_PALETTE.length]); return edgeColour.get(t); }
const name = (n) => (n && (n.props?.name || n.props?.title || n.props?.formula || n.id.split("/").pop())) || "?";
const trunc = (s, n) => (String(s).length > n ? `${String(s).slice(0, n - 1)}…` : String(s));
function value(v) {
  if (v === null || v === undefined) return "";
  if (Array.isArray(v)) return v.map(value).join("; ");
  if (typeof v !== "object") return esc(v);
  if ("status" in v && (v.status !== "present" || "value" in v || "text_value" in v || "lower" in v || "upper" in v || "boolean_value" in v)) {
    if (v.status !== "present") return `<span class="gx-subtle">${esc(v.status)}${v.missing_reason ? ` (${esc(v.missing_reason)})` : ""}</span>`;
    const num = "value" in v ? v.value : "lower" in v || "upper" in v ? `${v.lower ?? ""}–${v.upper ?? ""}` : v.text_value ?? v.boolean_value;
    const shown = `${esc(num)}${v.unit && v.unit !== "1" ? ` ${esc(v.unit)}` : ""}`;
    return v.as_reported && String(v.as_reported) !== String(num) ? `${shown} <span class="gx-subtle">(as reported: ${esc(v.as_reported)})</span>` : shown;
  }
  const parts = Object.entries(v);                  // a map of values (conditions, a feed's composition): one per name
  if (parts.length && parts.every(([, x]) => x && typeof x === "object" && "status" in x)) return parts.map(([k, x]) => `${esc(k.replace(/_/g, " "))}: ${value(x)}`).join("; ");
  return `<code>${esc(JSON.stringify(v))}</code>`;
}
// a record of the graph on screen, or of the bundle's document whose window is drawn (goTo draws around it)
const known = (id) => !!G && (G.byId.has(id) || !!(G.entry.windowed && bundle?.b.bundleIdOf?.(id)));
const idLinks = (html) => html.replace(/((?:ex|scale|[a-z][a-z0-9-]*):[A-Za-z0-9_.\/#-]+)/g,
  (m, id) => (known(id) ? `<a href="#" data-id="${esc(id)}">${esc(id)}</a>` : m));
const wireIds = (root) => root.querySelectorAll("a[data-id]").forEach((a) => (a.onclick = (e) => { e.preventDefault(); goTo(a.dataset.id); }));

// ------------------------------------------------------------------------------------------ what is drawn
function visible() {
  const steward = (n) => G.stewards?.has(n.id) && S.kind !== n.label && S.rel !== STEWARD_EDGE;
  const showNode = (n) => !S.hidden.has(n.id) && (S.extra.has(n.id) || ((S.sources || n.label !== PROVENANCE_KIND) && !steward(n) && (!S.kind || n.label === S.kind)));
  const nodes = G.doc.nodes.filter(showNode);
  const ids = new Set(nodes.map((n) => n.id));
  let crossing = 0;
  const links = [];
  for (const e of G.doc.links) {
    const a = ids.has(e.source), b = ids.has(e.target);
    if (a !== b) crossing += 1;
    if (a && b && (!S.rel || e.type === S.rel)) links.push(e);
  }
  return { nodes, links, crossing };
}
// A node's radius depends on its own number of links, never on the rest of the graph, so a node and the arrowheads
// (a fixed size) keep their proportions however large the graph grows.
const radius = (id) => Math.min(NODE_R_MAX, NODE_R_MIN + NODE_R_STEP * Math.sqrt(Math.max((S.degree.get(id) || 0) - 1, 0)));
const linkLabelsShown = () => (S.linkLabels === "on" ? true : S.linkLabels === "off" ? false : S.links.length <= LABELS_AUTO_MAX);

const svg = d3.select("#svg"), zoomLayer = d3.select("#zoom-layer");
function size() { const r = $("canvas").getBoundingClientRect(); return [Math.max(r.width, 320), Math.max(r.height, 320)]; }

function draw() {
  for (const n of S.nodes) S.pos.set(n.id, n);                     // keep where nodes were across redraws
  const { nodes, links, crossing } = visible();
  S.nodes = nodes.map((n) => { const p = S.pos.get(n.id); return { id: n.id, label: n.label, name: name(n), ...(p ? { x: p.x, y: p.y, fx: p.pinned ? p.fx : null, fy: p.pinned ? p.fy : null, pinned: p.pinned } : {}) }; });
  S.links = links.map((e) => ({ id: e.id, type: e.type, source: e.source, target: e.target }));
  $("summary").textContent = `Displaying ${nodes.length} nodes, ${links.length} relationships.`
    + (S.kind && crossing ? ` ${crossing} more connect them to other labels.` : "");
  $("unhide-btn").hidden = !S.hidden.size;
  $("unhide-label").textContent = `Show hidden (${S.hidden.size})`;
  $("labels-btn").setAttribute("aria-pressed", String(linkLabelsShown()));
  if (!nodes.length) {
    $("empty").hidden = false;
    $("empty").innerHTML = `<p>Nothing to show: pick another label or relationship type.</p>`;
    d3.select("#nodes").selectAll("*").remove(); d3.select("#links").selectAll("*").remove();
    return;
  }
  $("empty").hidden = true;
  const [W, H] = size();
  svg.attr("viewBox", `0 0 ${W} ${H}`);
  if (!S.zoom) {
    S.zoom = d3.zoom().scaleExtent([0.05, 4]).on("zoom", (ev) => {
      zoomLayer.attr("transform", ev.transform);
      if (S.big) moved();
      if (ev.sourceEvent) S.viewMoved = true;
      syncFar(ev.transform.k);
    });
    svg.call(S.zoom).on("dblclick.zoom", null);
    svg.on("click.inspector", (ev) => {
      if (S.big) { const id = hit(ev); id ? select(id) : clearSelection(); return; }
      if (ev.target === svg.node()) clearSelection();
    });
    svg.on("dblclick.canvas", (ev) => { if (!S.big) return; const id = hit(ev); if (id) expand(id); });
  }
  // degree, for the radius and the repulsion
  S.degree = new Map();
  for (const e of S.links) { S.degree.set(e.source, (S.degree.get(e.source) || 0) + 1); S.degree.set(e.target, (S.degree.get(e.target) || 0) + 1); }
  const degs = [...S.degree.values()];
  S.maxDeg = degs.length ? Math.max(...degs) : 0;
  S.minDeg = degs.length ? Math.min(...degs) : 0;
  if (nodes.length > CANVAS_GRAPH) return drawCanvas();
  if (S.big) leaveCanvas();

  const showLabels = linkLabelsShown();
  const link = d3.select("#links").selectAll("g").data(S.links, (d) => d.id).join((enter) => {
    const g = enter.append("g");
    g.append("path");
    g.append("text").attr("class", "gx-link-label").attr("dy", -3);
    return g;
  });
  link.select("path").attr("stroke", (d) => colourForEdge(d.type)).attr("stroke-opacity", 0.55)
    .attr("marker-end", (d) => arrowFor(d.type));
  // links are drawn as arcs: each bends to its left, so a link and its reverse part, and the links between one pair
  // of nodes fan out (the k-th of n bends further)
  const pairs = new Map();
  for (const e of S.links) {
    const a = e.source.id ?? e.source, b = e.target.id ?? e.target, key = a < b ? `${a}|${b}` : `${b}|${a}`;
    const list = pairs.get(key) || []; list.push(e); pairs.set(key, list);
  }
  for (const list of pairs.values()) list.forEach((e, i) => { e.bend = 0.16 + 0.14 * i; });
  link.select("text").text((d) => (showLabels ? d.type : "")).attr("fill", (d) => colourForEdge(d.type));
  link.on("click", (ev, d) => { ev.stopPropagation(); showDetails(G.doc.links.find((e) => e.id === d.id)); });

  const node = d3.select("#nodes").selectAll("g").data(S.nodes, (d) => d.id).join((enter) => {
    const g = enter.append("g").attr("class", "gx-node");
    g.append("circle");
    g.append("text").attr("dy", "0.32em");
    return g;
  });
  node.call(drag());
  node.on("dblclick", (ev, d) => { ev.stopPropagation(); expand(d.id); });
  node.classed("selected", (d) => d.id === S.selected);
  node.select("circle").attr("r", (d) => radius(d.id)).attr("fill", (d) => colourForKind(d.label));
  node.select("text").text((d) => trunc(d.name, 22));
  markMatches();

  // the layout: as the graph grows, shorter links, weaker repulsion and less padding keep its clusters on screen
  const linkCount = S.links.length;
  let hubId = null, hubDeg = 0;
  for (const [id, d] of S.degree) if (d > hubDeg) { hubId = id; hubDeg = d; }
  const isStar = linkCount > 0 && hubDeg >= linkCount * 0.5;
  const isBig = S.nodes.length > BIG_GRAPH;
  const linkDistance = isStar ? 180 : isBig ? 55 : 130;
  const charge = isStar ? -520 : isBig ? -110 : -320;
  const pad = isBig ? 6 : 24;
  const lines = link.select("path").nodes(), labels = link.select("text").nodes(), groups = node.nodes();
  S.draw = () => tick(lines, labels, groups, showLabels);
  S.viewMoved = false;
  syncFar(d3.zoomTransform(svg.node()).k);
  if (S.sim) S.sim.stop();
  S.sim = d3.forceSimulation(S.nodes)
    .force("link", d3.forceLink(S.links).id((d) => d.id).distance(linkDistance).strength(isStar ? 0.55 : 0.7))
    .force("charge", d3.forceManyBody().strength((d) => charge - (S.degree.get(d.id) || 1) * 8))
    .force("center", d3.forceCenter(W / 2, H / 2))
    .force("collide", d3.forceCollide().radius((d) => radius(d.id) + pad))
    .force("x", d3.forceX(W / 2).strength((d) => (S.degree.get(d.id) ? 0.04 : 0.2)))
    .force("y", d3.forceY(H / 2).strength((d) => (S.degree.get(d.id) ? 0.04 : 0.2)))
    .on("tick", () => {
      S.draw();
      const now = performance.now();
      if (!S.viewMoved && now - (S.lastFit || 0) > 400) { S.lastFit = now; fit(true); }
    })
    .on("end", () => { if (!S.viewMoved) fit(); });
  if (isStar && hubId) { const hub = S.nodes.find((n) => n.id === hubId); if (hub && !hub.pinned) { hub.fx = W / 2; hub.fy = H / 2; } }
  if (S.layout !== "force") applyLayout(S.layout, false);
  else if (S.nodes.length > HUGE_GRAPH) settle();
  else S.sim.alpha(0.9).restart();
}
function tick(lines, labels, groups, showLabels) {
  for (const el of lines) {
    const d = el.__data__;
    const x1 = d.source.x, y1 = d.source.y, dx = d.target.x - x1, dy = d.target.y - y1, len = Math.hypot(dx, dy);
    if (d.source === d.target) {                               // a loop above the node, wider for each further one
      const r = radius(d.source.id), w = r + 10 + 14 * ((d.bend - 0.16) / 0.14), h = r + 26 + 16 * ((d.bend - 0.16) / 0.14);
      el.setAttribute("d", `M${x1 + r * 0.5},${y1 - r * 0.85} C${x1 + w},${y1 - h} ${x1 - w},${y1 - h} ${x1 - r * 0.5},${y1 - r * 0.85}`);
      d.mid = [x1, y1 - h * 0.78];
      continue;
    }
    if (!(len > 0)) { el.setAttribute("d", ""); continue; }
    const b = (d.bend ?? 0.16) * len;                          // the control point, off the chord to its left
    const cx = (x1 + d.target.x) / 2 + (dy / len) * b, cy = (y1 + d.target.y) / 2 - (dx / len) * b;
    let x2 = d.target.x, y2 = d.target.y;
    const tx = x2 - cx, ty = y2 - cy, tl = Math.hypot(tx, ty);   // end at the target's rim, so the arrowhead shows
    if (tl > 0) { const r = Math.min(tl - 1, radius(d.target.id) + 2); x2 -= (tx / tl) * r; y2 -= (ty / tl) * r; }
    el.setAttribute("d", `M${x1},${y1} Q${cx},${cy} ${x2},${y2}`);
    d.mid = [0.25 * x1 + 0.5 * cx + 0.25 * d.target.x, 0.25 * y1 + 0.5 * cy + 0.25 * d.target.y];
  }
  if (showLabels) for (const el of labels) {
    const d = el.__data__;
    const [mx, my] = d.mid || [(d.source.x + d.target.x) / 2, (d.source.y + d.target.y) / 2];
    el.setAttribute("x", mx); el.setAttribute("y", my);
  }
  for (const el of groups) { const d = el.__data__; el.setAttribute("transform", `translate(${d.x},${d.y})`); }
}
// A big graph is laid out in slices of 40 ms, so the page stays responsive; the view follows it as it spreads.
function settle() {
  if (S.big) { layoutRun(); return; }
  const gen = ++S.settleGen, sim = S.sim;
  sim.stop(); sim.alpha(0.9);
  let drawnAt = 0;
  const slice = () => {
    if (gen !== S.settleGen || sim !== S.sim) return;
    const t0 = performance.now();
    while (sim.alpha() >= sim.alphaMin() && performance.now() - t0 < 40) sim.tick();
    const done = sim.alpha() < sim.alphaMin();
    if (done || t0 - drawnAt > 400) { S.draw(); if (!done && !S.viewMoved) fit(true); drawnAt = performance.now(); }
    if (!done) setTimeout(slice, 0); else if (!S.viewMoved) fit();
  };
  setTimeout(slice, 0);
}
function syncFar(k) { svg.classed("far", S.nodes.length > BIG_GRAPH && k < FAR_ZOOM); }
function fit(instant = false, nodes = S.nodes) {
  const run = () => {
    const pts = nodes.map((n) => [n.fx ?? n.x, n.fy ?? n.y]).filter(([x, y]) => Number.isFinite(x) && Number.isFinite(y));
    if (!pts.length) return;
    const xs = pts.map((p) => p[0]), ys = pts.map((p) => p[1]);
    const minX = Math.min(...xs), maxX = Math.max(...xs), minY = Math.min(...ys), maxY = Math.max(...ys);
    const [W, H] = size(), PAD = 70;
    const k = Math.min(2, Math.max(S.zoom.scaleExtent()[0], Math.min(W / (maxX - minX + PAD * 2 || 1), H / (maxY - minY + PAD * 2 || 1))));
    const to = d3.zoomIdentity.translate(W / 2 - ((minX + maxX) / 2) * k, H / 2 - ((minY + maxY) / 2) * k).scale(k);
    instant ? svg.call(S.zoom.transform, to) : svg.transition().duration(450).call(S.zoom.transform, to);
  };
  instant ? run() : requestAnimationFrame(() => requestAnimationFrame(run));
}
// a click is a press with no movement; a drag pins the node where it is dropped
function drag() {
  return d3.drag()
    .on("start", (ev, d) => { d.fx = d.x; d.fy = d.y; d._sx = ev.x; d._sy = ev.y; d._moved = false; d._heated = false; })
    .on("drag", (ev, d) => {
      d.fx = ev.x; d.fy = ev.y;
      if (!d._moved && Math.hypot(ev.x - d._sx, ev.y - d._sy) > 3) d._moved = true;
      if (d._moved && !d._heated) { S.settleGen += 1; S.viewMoved = true; S.sim.alphaTarget(S.nodes.length > BIG_GRAPH ? 0.08 : 0.3).restart(); d._heated = true; }
    })
    .on("end", (ev, d) => {
      if (d._heated && !ev.active) S.sim.alphaTarget(0);
      if (d._moved) { d.pinned = true; d.fx = ev.x; d.fy = ev.y; }
      else { if (!d.pinned) { d.fx = null; d.fy = null; } select(d.id); }
    });
}

// ------------------------------------------------------------------------------------------ layouts
function adjacency() {
  const out = new Map(S.nodes.map((n) => [n.id, []])), inn = new Map(S.nodes.map((n) => [n.id, []])), und = new Map(S.nodes.map((n) => [n.id, []]));
  for (const e of S.links) {
    const s = e.source.id ?? e.source, t = e.target.id ?? e.target;
    out.get(s)?.push(t); inn.get(t)?.push(s); und.get(s)?.push(t); und.get(t)?.push(s);
  }
  return { out, inn, und };
}
function hierarchical() {
  const { out, inn } = adjacency(), [W, H] = size();
  const level = new Map(), queue = [];
  const order = [...S.nodes].sort((a, b) => (out.get(b.id).length - inn.get(b.id).length) - (out.get(a.id).length - inn.get(a.id).length));
  const seed = (id) => { if (!level.has(id)) { level.set(id, 0); queue.push(id); } };
  const drain = () => { while (queue.length) { const id = queue.shift(); for (const t of out.get(id)) if (!level.has(t)) { level.set(t, level.get(id) + 1); queue.push(t); } } };
  order.filter((n) => !inn.get(n.id).length).forEach((n) => seed(n.id)); drain();
  for (const n of order) if (!level.has(n.id)) { seed(n.id); drain(); }
  const layers = new Map();
  for (const [id, l] of level) (layers.get(l) || layers.set(l, []).get(l)).push(id);
  const pos = new Map(), perRow = Math.max(12, Math.ceil(Math.sqrt(S.nodes.length) * 2)), dx = 110;
  let y = 0;
  [...layers.keys()].sort((a, b) => a - b).forEach((l) => {
    const ids = layers.get(l);
    if (l > 0) { const bary = (id) => { const xs = inn.get(id).map((p) => pos.get(p)).filter(Boolean).map((p) => p[0]); return xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : 0; }; ids.sort((a, b) => bary(a) - bary(b)); }
    for (let r = 0; r * perRow < ids.length; r++) {
      const row = ids.slice(r * perRow, (r + 1) * perRow), left = W / 2 - ((row.length - 1) * dx) / 2 + (r % 2 ? dx / 2 : 0);
      row.forEach((id, i) => pos.set(id, [left + i * dx, y]));
      y += 70;
    }
    y += 80;
  });
  for (const p of pos.values()) p[1] += H / 2 - y / 2;
  return pos;
}
function radial() {
  const { und } = adjacency(), [W, H] = size();
  const root = S.selected && und.has(S.selected) ? S.selected : [...S.nodes].sort((a, b) => und.get(b.id).length - und.get(a.id).length)[0].id;
  const depth = new Map([[root, 0]]), parent = new Map(), queue = [root];
  while (queue.length) { const id = queue.shift(); for (const t of und.get(id)) if (!depth.has(t)) { depth.set(t, depth.get(id) + 1); parent.set(t, id); queue.push(t); } }
  const outer = Math.max(0, ...depth.values()) + 1;
  for (const n of S.nodes) if (!depth.has(n.id)) depth.set(n.id, outer);
  const rings = new Map();
  for (const [id, d] of depth) (rings.get(d) || rings.set(d, []).get(d)).push(id);
  const pos = new Map([[root, [W / 2, H / 2]]]), angle = new Map([[root, 0]]);
  [...rings.keys()].sort((a, b) => a - b).forEach((d) => {
    if (!d) return;
    const ids = rings.get(d).sort((a, b) => (angle.get(parent.get(a)) ?? 0) - (angle.get(parent.get(b)) ?? 0));
    const r = Math.max(d * 150, (ids.length * 34) / (2 * Math.PI));
    ids.forEach((id, i) => { const a = (2 * Math.PI * i) / ids.length; angle.set(id, a); pos.set(id, [W / 2 + r * Math.cos(a), H / 2 + r * Math.sin(a)]); });
  });
  return pos;
}
function applyLayout(kind, refit = true) {
  if (!S.nodes.length || !S.sim) return;
  S.settleGen += 1;
  if (kind === "force") {
    for (const n of S.nodes) if (!n.pinned) { n.fx = null; n.fy = null; }
    S.viewMoved = !refit;
    if (S.nodes.length > HUGE_GRAPH) settle(); else { S.sim.alpha(0.9).restart(); if (refit) setTimeout(() => fit(), 900); }
    return;
  }
  const pos = kind === "hierarchical" ? hierarchical() : radial();
  S.sim.stop();
  for (const n of S.nodes) { const p = pos.get(n.id); if (p) { n.pinned = false; n.fx = n.x = p[0]; n.fy = n.y = p[1]; n.vx = n.vy = 0; } }
  S.draw();
  if (refit) fit();
}

// ------------------------------------------------------------------------------------------ labels, types and the node
function renderLegend() {
  const pill = (attr, key, label, count, colour, pressed, neutral) =>
    `<button class="gx-pill" type="button" ${attr}="${esc(key)}" ${neutral ? 'data-tone="neutral"' : `style="--pill:${colour}"`} aria-pressed="${pressed}">${esc(label)} <span class="gx-pill-count">(${count.toLocaleString()})</span></button>`;
  $("kinds").innerHTML = pill("data-l", "*", "*", G.doc.nodes.length, "", !S.kind, true)
    + [...G.labels].sort((a, b) => b[1] - a[1]).map(([l, n]) => pill("data-l", l, l, n, colourForKind(l), S.kind === l)).join("");
  $("rels").innerHTML = pill("data-t", "*", "*", G.doc.links.length, "", !S.rel, true)
    + [...G.rels].sort((a, b) => b[1] - a[1]).map(([t, n]) => pill("data-t", t, t, n, colourForEdge(t), S.rel === t)).join("");
  $("kinds").querySelectorAll(".gx-pill").forEach((b) => (b.onclick = () => {
    const l = b.dataset.l === "*" ? null : b.dataset.l;
    S.kind = S.kind === l ? null : l;
    S.sources = S.kind === PROVENANCE_KIND;          // the sources show when asked for by their label
    S.extra.clear();
    renderLegend(); draw();
  }));
  $("rels").querySelectorAll(".gx-pill").forEach((b) => (b.onclick = () => {
    const t = b.dataset.t === "*" ? null : b.dataset.t;
    S.rel = S.rel === t ? null : t;
    if (S.rel === PROVENANCE_EDGE) S.sources = true;
    renderLegend(); draw();
  }));
}
function showLegend() {
  $("legend").hidden = false; $("record").hidden = true; $("inspector-back").hidden = true;
  $("inspector-title").textContent = "Labels, types & props";
}
function clearSelection() {
  S.selected = null;
  if (S.big) S.draw();
  d3.selectAll(".gx-node").classed("selected", false);
  $("locate").disabled = true;
  showLegend();
}
function select(id) {
  S.selected = id;
  if (S.big) S.draw();
  d3.selectAll(".gx-node").classed("selected", (d) => d.id === id);
  $("locate").disabled = false;
  showDetails(G.byId.get(id));
}
// A record's id in the graph on screen: a bundle's window names the records of the bundle's document (which SCALE's
// search and answers cite) by its own ids, kept in each record's scale_id.
const drawnId = (id) => (G?.byId.has(id) ? id : (G?.entry.windowed && bundle?.b.bundleIdOf?.(id)) || id);
// a node not on the canvas (a source, a node of another label) is brought onto it; a bundle's record not in the window
// is drawn around its source
function goTo(id) {
  id = drawnId(id);
  if (!G.byId.has(id) && G.entry.windowed && bundle?.drawn) {
    const s = bundle.b.sourceOf?.(id);
    if (s != null) { drawWindow({ centre: s, from: 0, focus: id }); return; }
  }
  if (!G.byId.has(id)) { const l = G.doc.links.find((e) => e.id === id); if (l) showDetails(l); return; }
  if (!S.nodes.some((n) => n.id === id)) { S.hidden.delete(id); S.extra.add(id); draw(); }
  select(id);
  const n = S.nodes.find((x) => x.id === id);
  setTimeout(() => { if (n && Number.isFinite(n.x)) { S.viewMoved = true; svg.transition().duration(450).call(S.zoom.translateTo, n.x, n.y); } }, S.sim && S.sim.alpha() > 0.1 ? 900 : 0);
}
function expand(id) {
  if (G.entry.windowed && bundle?.drawn) {           // a bundle's window: draw around this record's source
    const s = bundle.b.sourceOf(id);
    if (s != null && !(s === bundle.centre && bundle.from === 0)) { drawWindow({ centre: s, from: 0, focus: id }); return; }
  }
  const near = [...(G.out.get(id) || []), ...(G.inn.get(id) || [])].slice(0, 50);
  for (const e of near) for (const n of [e.source, e.target]) { S.hidden.delete(n); S.extra.add(n); }
  S.extra.add(id);
  draw();
  select(id);
}
const COPY = `<svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8 V5 a1 1 0 0 0 -1 -1 H5 a1 1 0 0 0 -1 1 V15 a1 1 0 0 0 1 1 H8"/></svg>`;
function showDetails(rec) {
  if (!rec) return;
  const p = rec.props || {};
  const isLink = "source" in rec && "target" in rec;
  const head = isLink
    ? `<div class="gx-record-head"><span class="gx-pill" style="--pill:${colourForEdge(rec.type)}">${esc(rec.type)}</span></div>
       <p><a href="#" data-id="${esc(rec.source)}">${esc(name(G.byId.get(rec.source)))}</a> → <a href="#" data-id="${esc(rec.target)}">${esc(name(G.byId.get(rec.target)))}</a></p>`
    : `<div class="gx-record-head"><span class="gx-pill" style="--pill:${colourForKind(rec.label)}">${esc(rec.label)}</span><span class="gx-record-label">${esc(name(rec))}</span></div>`;
  const entries = [["id", rec.id], ...Object.entries(p).filter(([k]) => k !== "evidence")];
  const rows = entries.map(([k, v], i) => `<tr><td>${esc(k)}</td><td>${idLinks(value(v))}</td><td class="act"><button class="gx-copy" data-i="${i}" title="Copy">${COPY}</button></td></tr>`).join("");
  const ev = (p.evidence || []).map((e) => {
    const src = G.byId.get(e.source);
    const where = [src ? name(src) : e.source, src?.props?.year, e.locator].filter(Boolean).map(esc).join(" · ");
    return `<blockquote class="gx-quote-block">${e.quote ? esc(e.quote) : `<span class="gx-subtle">No quote kept.</span>`}<div class="gx-meta">${src ? `<a href="#" data-id="${esc(src.id)}">${where}</a>` : where}</div></blockquote>`;
  }).join("");
  let neighbours = "";
  if (!isLink) {
    const items = [...(G.out.get(rec.id) || []).map((e) => [`${e.type} →`, e.target]), ...(G.inn.get(rec.id) || []).map((e) => [`← ${e.type}`, e.source])];
    neighbours = `<section class="gx-inspector-section"><h3>Neighbours <span class="gx-count">${items.length}</span></h3><ul class="gx-neighbours">${
      items.slice(0, 120).map(([rel, id]) => { const n = G.byId.get(id); return `<li><span class="dot" style="background:${colourForKind(n?.label)}"></span><a href="#" data-id="${esc(id)}">${esc(trunc(name(n), 60))}</a><span class="gx-rel">${esc(rel)}</span></li>`; }).join("")}
      ${items.length > 120 ? `<li class="gx-muted">… ${items.length - 120} more</li>` : ""}</ul></section>`;
  }
  const node = S.nodes.find((n) => n.id === rec.id);
  $("record").innerHTML = `${head}
    <table class="gx-props"><thead><tr><th>Key</th><th>Value</th><th></th></tr></thead><tbody>${rows}</tbody></table>
    ${ev ? `<section class="gx-inspector-section"><h3>Provenance <span class="gx-count">${(p.evidence || []).length}</span></h3>${ev}</section>` : ""}
    ${!isLink && LINKED_FILE_LABELS.includes(rec.label) ? linkedFileSection(rec) : ""}
    ${neighbours}
    ${isLink ? "" : `<footer class="gx-inspector-actions"><button class="gx-btn gx-btn-tiny" id="act-expand">Expand neighbourhood</button>
      <button class="gx-btn gx-btn-tiny" id="act-focus">Focus</button><button class="gx-btn gx-btn-tiny" id="act-pin" aria-pressed="${!!node?.pinned}">${node?.pinned ? "Unpin" : "Pin"}</button>
      <button class="gx-btn gx-btn-tiny" id="act-hide" title="Remove from this view (the graph is not changed)">Hide</button></footer>`}`;
  wireIds($("record"));
  if (!isLink && LINKED_FILE_LABELS.includes(rec.label)) wireLinkedFile(rec);
  $("record").querySelectorAll(".gx-copy").forEach((b) => (b.onclick = () => { const v = entries[Number(b.dataset.i)][1]; navigator.clipboard?.writeText(typeof v === "string" ? v : JSON.stringify(v)); }));
  if (!isLink) {
    $("act-expand").onclick = () => expand(rec.id);
    $("act-focus").onclick = () => focus(rec.id);
    $("act-pin").onclick = () => { const n = S.nodes.find((x) => x.id === rec.id); if (n) { n.pinned = !n.pinned; if (n.pinned) { n.fx = n.x; n.fy = n.y; } else { n.fx = n.fy = null; } showDetails(rec); } };
    $("act-hide").onclick = () => { S.hidden.add(rec.id); S.extra.delete(rec.id); clearSelection(); draw(); };
  }
  $("legend").hidden = true; $("record").hidden = false; $("inspector-back").hidden = false;
  $("inspector-title").textContent = isLink ? "Relationship details" : "Node details";
  if ($("grid").classList.contains("inspector-off")) panel("inspector", true);
}
function focus(id) {
  const ids = new Set([id, ...[...(G.out.get(id) || []), ...(G.inn.get(id) || [])].flatMap((e) => [e.source, e.target])]);
  S.viewMoved = true;
  fit(false, S.nodes.filter((n) => ids.has(n.id)));
}
$("inspector-back").onclick = () => clearSelection();

// ------------------------------------------------------------------------------------------ the answer card
function card(title, html) {
  $("card-title").textContent = title;
  $("card-body").innerHTML = html;
  $("card").hidden = false;
  $("card").classList.remove("collapsed");
  wireIds($("card-body"));
}
function markMatches() {
  if (S.big) { S.draw(); return; }
  const m = S.match;
  d3.selectAll(".gx-node").classed("match", (d) => !!m && m.has(d.id)).classed("dim", (d) => !!m && !m.has(d.id));
  d3.selectAll("#links path").classed("dim", (d) => !!m && !(m.has(d.source.id ?? d.source) && m.has(d.target.id ?? d.target)));
}
$("card-close").onclick = () => { $("card").hidden = true; S.match = null; markMatches(); };
$("card-collapse").onclick = () => $("card").classList.toggle("collapsed");
$("card-max").onclick = () => {
  const on = $("card").classList.toggle("max");
  $("card-max").setAttribute("aria-pressed", String(on));
  $("card-max").title = on ? "Restore" : "Maximize";
};
// the card lies over the graphs panel; drag its right edge to widen it (remembered in this browser, a convenience that
// works without storage); a double-click on the edge gives back the panel's width
(function cardResize() {
  const c = $("card"), grip = $("card-grip"), KEY = "gx-card-w";
  try {
    const w = Number(localStorage.getItem(KEY));
    if (w > 200) c.style.setProperty("--card-w", w + "px");
  } catch { /* no storage: the panel's width */ }
  grip.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    const x0 = e.clientX, w0 = c.getBoundingClientRect().width, host = c.offsetParent.getBoundingClientRect().width;
    grip.setPointerCapture(e.pointerId);
    grip.classList.add("is-dragging");
    const move = (ev) => c.style.setProperty("--card-w", Math.max(240, Math.min(host - 160, w0 + ev.clientX - x0)) + "px");
    const up = () => {
      grip.removeEventListener("pointermove", move);
      grip.classList.remove("is-dragging");
      try { localStorage.setItem(KEY, String(Math.round(c.getBoundingClientRect().width))); } catch { /* not kept */ }
    };
    grip.addEventListener("pointermove", move);
    grip.addEventListener("pointerup", up, { once: true });
  });
  grip.addEventListener("dblclick", () => {
    c.style.removeProperty("--card-w");
    try { localStorage.removeItem(KEY); } catch { /* nothing kept */ }
  });
})();

async function search(q) {
  if (G?.entry.windowed && bundle?.drawn && !G.loaded) return searchBundle(q);   // no document loaded: its own search
  leaveSchema();
  card("Matching evidence", `<p class="gx-meta">Searching…</p>`);
  try {
    const r = await scale("search", { query: q, k: 25 });
    if (r.error) throw new Error(r.error);
    const hits = r.hits || [];
    S.match = new Set(hits.flatMap((h) => [h.record, ...(h.also || []).map((a) => a.record)]).map(drawnId));
    const missing = [...S.match].filter((id) => G.byId.has(id) && !S.nodes.some((n) => n.id === id));
    if (missing.length) { missing.forEach((id) => S.extra.add(id)); draw(); } else markMatches();
    const shown = S.nodes.filter((n) => S.match.has(n.id));               // the view goes to what matched
    if (shown.length) setTimeout(() => { S.viewMoved = true; fit(false, shown); }, missing.length ? 900 : 0);
    card(`Matching evidence · ${hits.length}`, noModelNote() + (hits.length ? hits.map((h) => `<div class="gx-hit" data-id="${esc(h.record)}">
        <div class="gx-quote">“${esc(h.text)}”</div>
        <div class="gx-meta">${esc(h.label || "")}: ${esc(h.record_name || h.record)}${h.also?.length ? ` <span title="${esc(h.also.slice(0, 20).map((a) => `${a.label || ""}: ${a.record_name || a.record}`).join("\n") + (h.also.length > 20 ? `\n… and ${h.also.length - 20} more` : ""))}">and ${h.also.length} more citing it</span>` : ""} · ${esc(G.byId.has(drawnId(h.source)) ? name(G.byId.get(drawnId(h.source))) : h.source)}${h.source_year ? ` (${esc(h.source_year)})` : ""}, ${esc(h.locator || "")} · ${Number(h.score || 0).toFixed(3)}</div></div>`).join("")
      : `<p>No evidence matches “${esc(q)}”.</p>`) + (!ownKey && !(SERVICE && token) ? `<p class="gx-meta">These are the quotes that
        match, found in this browser. ${SERVICE ? `<a href="#" role="button" data-signin="search">Sign in with GitHub</a> to have
        questions answered in words (free, no API key), or <a href="#" role="button" data-ownkey="search">use your own API
        key</a>.` : `To have questions answered in words, <a href="#" role="button" data-ownkey="search">use your own API
        key</a>.`}</p>` : ""));
    $("card-body").querySelectorAll(".gx-hit").forEach((el) => (el.onclick = () => goTo(el.dataset.id)));
    $("card-body").querySelector("[data-ownkey]")?.addEventListener("click", (ev) => { ev.preventDefault(); ev.stopPropagation(); openOwnKeyMenu(); });
  } catch (err) { card("Matching evidence", `<p class="gx-card-warn">${esc(err.message)}</p>`); }
}
// ------------------------------------------------------------------------------------------ answers in words
// The page keeps the service's session token (sessionStorage, or localStorage when it was saved before) and the sign-in
// under way (this tab's sessionStorage only). Each storage is tried on its own, so one that is blocked hides no other.
const inStore = (kind, f) => { try { return f(window[kind]); } catch { return undefined; } };
const store = {
  get: (k) => inStore("localStorage", (s) => s.getItem(k)) || inStore("sessionStorage", (s) => s.getItem(k)) || "",
  set(k, v, keep) {              // true when it was kept
    const ok = inStore(keep ? "localStorage" : "sessionStorage", (s) => { if (v) s.setItem(k, v); else s.removeItem(k); return true; });
    if (!keep) inStore("localStorage", (s) => s.removeItem(k));
    return ok === true;
  },
  take(k) {                      // read once, from this tab only
    const v = inStore("sessionStorage", (s) => s.getItem(k)) || "";
    inStore("sessionStorage", (s) => s.removeItem(k));
    return v;
  } };
// Egress (egress.js, docs/private-data.md): nothing drawn from a graph whose records are not all public goes to a model
// provider or to the service unless the reader approves that destination for those access levels here, except a
// question with the reader's own key about a graph made in this browser (ownKeyLevels). Approvals
// live in this page only (never stored): a reload denies again.
const egressApprovals = new Set();
function graphLevels() {                          // the open graph's access levels that are not public ([]: all public)
  const B = G.base || G;
  if (!B.closedLevels) B.closedLevels = closedLevels(B.doc);
  return B.closedLevels;
}
// The levels a question with the reader's own key is gated on: none for a graph made in this browser (Curate a source,
// Curate with a key), whose maker chooses to send it by asking with their own key; any other graph's own (a file, a bundle).
const madeHere = (e) => !!(labOf(e) || (e && e.from === "own-key"));
const ownKeyLevels = () => (madeHere(G.entry) ? [] : graphLevels());
function egressCard(err, levels, destination, retry) {
  card("Answer", `<p class="gx-card-warn">${esc(err.message || err)}</p>
    <button type="button" class="gx-btn gx-btn-tiny" id="egress-approve" title="Approve for this page only; a reload denies again">Approve sending ${esc(levels.join(", "))} records to it from this page</button>`);
  $("egress-approve").onclick = () => { egressApprove(levels, destination, egressApprovals); retry(); };
}
// A question is answered by the service (the query-graph skill over this graph, within the service's budget) for a
// signed-in reader; anyone else sees the matching evidence, found in this browser.
async function ask(question) {
  leaveSchema();
  const levels = graphLevels(), check = egressGate(levels, "service", "the SCALE service", egressApprovals);
  try { check(); } catch (err) { return egressCard(err, levels, "service", () => ask(question)); }
  card("Answer", `<p class="gx-meta">Answering… the service runs query plans over this graph.</p>`);
  try {
    check();                                        // the whole graph goes to the service: only where it may go
    const r = await call("POST", "/ask", { graph: (G.base || G).doc, question });
    answerCard(r, `about ${Number(r.tokens || 0).toLocaleString()} tokens, from the service's budget`);
  } catch (err) { card("Answer", `<p class="gx-card-warn">${esc(err.message || err)}</p>`); search(question); }
}
// The answer, the query plans that gave its rows, and what it cost (the service's answer and the page's own alike).
// An answer of the fixed loop (scale ask) comes as its cited structure (r.cited: lead, points, limits, numbered sources,
// rows, how it was answered; scale.answering.cited_answer) and is drawn from it, never parsed from its Markdown.
function answerCard(r, cost) {
  if (r.cited) return citedCard(r, cost);
  const cited = r.seen ? citeLinks(md(r.answer || "No answer."), r.seen) : { html: idLinks(md(r.answer || "No answer.")), checks: null };
  card("Answer", `${cited.html}
    ${cited.checks && (cited.checks.cited || !r.kind || r.kind === "answered") ? checksLine(cited.checks) : ""}
    ${r.stopped ? `<p class="gx-card-warn">Stopped early: ${esc(r.stopped)}.</p>` : ""}
    ${(r.charts || []).map((_, i) => `<section class="gx-answer-chart" data-chart="${i}"></section>`).join("")}
    ${(r.plans || []).length ? `<details><summary>How it was answered (${r.plans.length} plan${r.plans.length > 1 ? "s" : ""}, ${r.plans.reduce((n, p) => n + (p.rows || 0), 0)} rows)</summary>${r.plans.map((p, i) =>
      `<p class="gx-meta">Plan ${i + 1}: ${esc(p.status || "?")}, ${p.rows ?? 0} rows</p><pre>${esc(JSON.stringify(p.plan, null, 1))}</pre>`).join("")}</details>` : ""}
    <p class="gx-meta">${esc(cost)}</p>
    ${r.next ? `<button type="button" class="gx-btn gx-btn-tiny" id="answer-next" title="${esc(r.next.tip)}">Try ${esc(r.next.name)}</button>` : ""}`);
  if (r.next) $("answer-next").onclick = r.next.go;
  $("card-body").querySelectorAll(".gx-cite[data-id]").forEach((a) => (a.onclick = (e) => { e.preventDefault(); goTo(a.dataset.id); }));
  // the charts the model drew (its plot tool), each point linked to its record; the full data for download
  (r.charts || []).forEach((res, i) => {
    const el = $("card-body").querySelector(`[data-chart="${i}"]`);
    if (el) showResult(res, el, { dark: true, compact: true, onPick: pickGraph });
  });
}

// The cited form: a prose lead and one bullet per point, each ending with its citation numbers; the Limits line (the
// result's counts, written by code, then the writer's limits and the absence reminder); the numbered sources (title,
// year, locator; ↗ to the source online when it records a url or DOI); then the rows and how it was answered, folded
// (open for an absence). A number in the text points at its source: hovering it lights the entry, clicking scrolls to
// it; clicking an entry selects the record that cites it in the graph. Everything from the graph or the model is escaped.
let citedSeq = 0;
function citedNums(ns, uid) {
  if (!ns || !ns.length) return "";
  return ` <span class="gx-cnums">[${ns.map((n) => `<a href="#${uid}-src-${Number(n)}" class="gx-cnum" data-n="${Number(n)}" title="Source ${Number(n)}">${Number(n)}</a>`).join(", ")}]</span>`;
}
function citedCard(r, cost) {
  const c = r.cited, uid = `cited${++citedSeq}`, seen = r.seen || new Set();
  const href = (u) => (/^https?:\/\//i.test(String(u || "")) ? String(u) : "");
  const unreturned = (c.sources || []).filter((s) => s.record && !seen.has(s.record));
  const chk = r.check;
  const checkLine = !chk ? "" : chk.passes
    ? `<p class="gx-meta gx-checks-ok" title="Code checked each claim against the graph: its record, value as reported, link or count, and that each citation is evidence of a record the plan returned. It does not judge whether a sentence says what its evidence says.">Code check: ${Number(chk.summary?.pass || 0)} claim${chk.summary?.pass === 1 ? "" : "s"} pass; every citation is evidence of a record the plan returned.</p>`
    : `<p class="gx-card-warn">The code check of this answer did not pass: read its claims against the rows before using it.</p>`;
  const rows = c.rows && (c.rows.rows || []).length ? c.rows : null;
  const how = c.how || {};
  const attempts = how.attempts || [];
  card("Answer", `<div class="gx-cited" id="${uid}">
    <p class="gx-cited-lead">${esc(c.lead?.text || "No answer.")}${citedNums(c.lead?.cites, uid)}</p>
    ${(c.points || []).length ? `<ul class="gx-cited-points">${c.points.map((p) => `<li>${esc(p.text)}${citedNums(p.cites, uid)}</li>`).join("")}</ul>` : ""}
    ${(c.own || []).map((o) => `<p class="gx-cited-own"><b>My own computation, not the sources':</b> ${esc(o.text)}${o.note ? ` (${esc(o.note)})` : ""}</p>`).join("")}
    <p class="gx-cited-limits"><b>Limits:</b> ${esc(c.limits?.full || "")}</p>
    ${(c.sources || []).length ? `<ol class="gx-cited-sources">${c.sources.map((s) => `<li id="${uid}-src-${Number(s.n)}" value="${Number(s.n)}" data-n="${Number(s.n)}">
      <button type="button" class="gx-link-btn gx-cited-src" data-goto="${esc(s.record || s.source)}" title="Select ${esc(s.record || s.source)} in the graph">${esc([`${s.title}${s.year ? ` (${s.year})` : ""}`, s.locator].filter(Boolean).join(", "))}</button>${
        href(s.url) ? ` <a class="gx-cited-ext" href="${esc(href(s.url))}" target="_blank" rel="noopener noreferrer" title="Open the source online: ${esc(href(s.url))}" aria-label="Open ${esc(s.title)} online">↗</a>` : ""}</li>`).join("")}</ol>` : ""}
    ${checkLine}
    ${unreturned.length ? `<p class="gx-card-warn">${unreturned.length} cited record${unreturned.length > 1 ? "s were" : " was"} not returned by the plan.</p>` : ""}
    ${rows ? `<details class="gx-cited-data"><summary>Data · ${Number(rows.row_count ?? rows.rows.length)} row${Number(rows.row_count ?? rows.rows.length) === 1 ? "" : "s"}</summary>
      <table><thead><tr>${rows.columns.map((h) => `<th>${esc(h)}</th>`).join("")}</tr></thead><tbody>${rows.rows.map((row, i) =>
        `<tr>${row.map((x, j) => `<td>${j === 0 && rows.records?.[i] ? `<button type="button" class="gx-link-btn" data-goto="${esc(rows.records[i])}">${esc(x || rows.records[i])}</button>` : esc(x)}</td>`).join("")}</tr>`).join("")}</tbody></table>
      ${(rows.row_count ?? 0) > rows.rows.length ? `<p class="gx-meta">The first ${rows.rows.length} of ${Number(rows.row_count)}.</p>` : ""}</details>` : ""}
    <details class="gx-cited-how"${c.form === "absence" || c.form === "unanswered" ? " open" : ""}><summary>How it was answered</summary>
      <p class="gx-meta">${esc([how.depth ? `Depth: ${how.depth}` : "", how.model_calls != null ? `${how.model_calls} model call${how.model_calls === 1 ? "" : "s"}${how.max_model_calls ? ` (at most ${how.max_model_calls})` : ""}` : ""].filter(Boolean).join("; "))}</p>
      ${attempts.map((a) => `<p class="gx-meta">Plan ${Number(a.n)}: ${esc(a.error ? `did not run (${a.error})` : `${a.status}, ${a.rows ?? 0} rows${a.kept ? "; the same plan again, its result kept" : ""}`)}</p>`).join("")}
      <p class="gx-meta">The query plan, run by SCALE's executor${how.ran ? ` (status ${esc(how.ran.status)}; ${Number(how.ran.row_count ?? how.ran.rows ?? 0)} rows)` : " (it did not run)"}:</p>
      <pre>${esc(JSON.stringify(how.plan, null, 1))}</pre>
      ${how.read ? `<p class="gx-meta">The answer was written from ${esc(how.read)}.</p>` : ""}
      ${how.search ? `<p class="gx-meta">The evidence search for the question (search: ${esc(how.search.route)}) returned ${Number(how.search.hits || 0)} passages, given to the plan writer as context.</p>` : ""}
      ${how.second ? `<p class="gx-meta gx-cited-second">${esc(how.second)}</p>` : ""}
      ${attempts.length > 1 ? `<details><summary>Every plan tried (${attempts.length})</summary>${attempts.map((a) => `<p class="gx-meta">Plan ${Number(a.n)}</p><pre>${esc(JSON.stringify(a.plan, null, 1))}</pre>`).join("")}</details>` : ""}
    </details>
    <p class="gx-meta">${esc(cost)}</p>
    ${r.next ? `<button type="button" class="gx-btn gx-btn-tiny" id="answer-next" title="${esc(r.next.tip)}">Try ${esc(r.next.name)}</button>` : ""}
  </div>`);
  const box = $(uid);
  if (r.next) $("answer-next").onclick = r.next.go;
  const entry = (n) => box.querySelector(`.gx-cited-sources li[data-n="${Number(n)}"]`);
  box.querySelectorAll(".gx-cnum").forEach((a) => {
    a.onmouseenter = () => entry(a.dataset.n)?.classList.add("is-hot");
    a.onmouseleave = () => entry(a.dataset.n)?.classList.remove("is-hot");
    a.onclick = (e) => {
      e.preventDefault();
      const li = entry(a.dataset.n);
      if (!li) return;
      box.querySelectorAll(".gx-cited-sources li.is-picked").forEach((x) => x.classList.remove("is-picked"));
      li.classList.add("is-picked");
      li.scrollIntoView({ block: "nearest", behavior: "smooth" });
    };
  });
  box.querySelectorAll("[data-goto]").forEach((b) => (b.onclick = () => { if (G && (known(b.dataset.goto) || G.doc.links.some((l) => l.id === b.dataset.goto))) goTo(b.dataset.goto); }));
}

// ------------------------------------------------------------------------------------------ citations
// An answer cites [record id, locator] (several in one bracket, separated by ";"). Each citation becomes a short link
// (the source's short title, year and kind, and the locator) whose title shows the cited record's quote at that
// locator and whose click goes to the record. The page then checks references mechanically, never their meaning:
// the id is a record of this graph; a tool returned it while this answer was written; a phrase quoted just before
// the citation is in that record's evidence. It says "reference checks", never that the answer is verified.
let idPrefix = "";                                        // the latest model view's id prefix, for a citation written with ~
const ID_RE = /^((?:ex|scale|[a-z][a-z0-9-]*):[A-Za-z0-9_.\/#-]+|~[A-Za-z0-9_.\/#-]+)\s*(?:[,:]\s*(.+))?$/;
function returnedIds(res, seen) {                         // the records a tool result returned as an answer's support
  // only what a result returns counts: its rows (bound records, links, evidence owners), its groups' keys, a search's
  // hits and a retrieval's records; a record named only in a plan, an exclusion or a grounding candidate does not
  if (!G || !res || typeof res !== "object") return;
  if (res.id_prefix) idPrefix = res.id_prefix;
  const pre = res.id_prefix || "";
  const add = (x) => {
    if (x && typeof x === "object") x = x.record;
    if (typeof x !== "string") return;
    if (x.startsWith("~")) x = pre + x.slice(1);
    x = x.split("#")[0];
    if (known(x)) seen.add(x);
  };
  for (const r of res.rows || []) {
    for (const b of Object.values(r.bound || {})) add(b);
    for (const l of r.links || []) add(l);
    for (const e of r.evidence || []) add(e.record);
  }
  for (const g of res.groups || []) {                    // group keys, and what aggregates return of records
    for (const v of Object.values(g.key || {})) add(v);
    for (const [k, v] of Object.entries(g)) {
      if (k === "key" || k === "names") continue;
      if (Array.isArray(v)) v.forEach(add);             // a collect: the group's records
      else if (v && typeof v === "object" && v.record) add(v.record);   // a min or max: the record it comes from
    }
  }
  for (const h of res.hits || []) { add(h.record); for (const a of h.also || []) add(a.record); }
  for (const r of res.records || []) add(r.id);
}
// text as the quote check compares it: case, line-break hyphens ("poison- ing"), page marks (|) and spacing aside
const squash = (t) => String(t || "").toLowerCase().replace(/\u00ad/g, "").replace(/(\w)-\s+(\w)/g, "$1$2")
  .replace(/[|]/g, " ").replace(/\s+/g, " ").trim();
// a quoted phrase is in the evidence when each part between ellipses (of two words or more) is, compared with spaces,
// hyphens and closing punctuation aside ("400°C" is "400° C", "cata- lyst-" is "catalyst")
const bare = (t) => squash(t).replace(/[\s-]+/g, "").replace(/[.,;:]+$/, "");
const quotedIn = (quoted, evs) => {
  const parts = String(quoted).split(/\s*(?:…|\.\.\.)\s*/).filter((x) => x.trim().split(/\s+/).length >= 2).map(bare);
  const all = evs.map((e) => bare(e.quote)).join("");          // the record's quotes in order (a word may be split across two)
  return parts.length === 0 || parts.every((x) => all.includes(x));
};
function sourceOf(rec, locator) {                         // the evidence item at the cited locator, and its source
  const evs = rec?.props?.evidence || [];
  const want = squash(locator);
  const ev = (want && evs.find((e) => squash(e.locator) === want)) || (want && evs.find((e) => squash(e.locator).startsWith(want) || want.startsWith(squash(e.locator)))) || evs[0] || {};
  const srcId = ev.source || (G.doc.links.find((l) => l.source === rec?.id && l.type === "REPORTED_IN") || {}).target;
  return { ev, src: srcId ? G.byId.get(srcId) : null };
}
function chipLabel(src, locator) {
  const p = src?.props || {};
  const title = String(p.title || p.name || src?.id || "source").replace(/\s+/g, " ");
  const short = title.length > 32 ? title.slice(0, 31).replace(/\s\S*$/, "") + "…" : title;
  return [short, p.year, p.kind && p.kind !== "article" ? p.kind : "", locator].filter(Boolean).join(" · ");
}
function citeLinks(html, seen) {
  const checks = { cited: 0, unknown: [], unreturned: [], quotes: 0, quotesMissing: [], locators: [] };
  const out = html.replace(/\[([^\[\]<>]{3,600})\]/g, (whole, inner, at) => {
    const parts = inner.split(/\s*;\s*/).map((x) => x.match(ID_RE));
    if (!parts.length || parts.some((m) => !m)) return whole;            // not a citation: left as written
    const before = html.slice(Math.max(0, at - 400), at).replace(/<[^>]+>/g, " ")
      .split(/[.!?]\s|\]/).pop();                         // the citation's own sentence, after any earlier citation
    const quoted = [...before.matchAll(/[“"]([^“”"]{4,300})[”"]/g)].pop()?.[1];
    return parts.map(([, id0, locator]) => {
      const id = id0.startsWith("~") && idPrefix ? idPrefix + id0.slice(1) : id0;
      checks.cited += 1;
      const rec = G?.byId.get(drawnId(id));
      if (!rec && known(id)) {                     // a bundle's record not in the window drawn: linked, not checked here
        if (!seen.has(id)) checks.unreturned.push(id);
        return `<a href="#" class="gx-cite" data-id="${esc(id)}" title="${esc(`${id}\nnot in the window drawn: a click draws around it`)}">${esc(id)}</a>`;
      }
      if (!rec) { checks.unknown.push(id); return `<span class="gx-cite gx-cite-bad" title="No record ${esc(id)} in this graph">${esc(id)} ?</span>`; }
      if (!seen.has(id)) checks.unreturned.push(id);
      const { ev, src } = sourceOf(rec, locator);
      const locs = (rec.props?.evidence || []).map((e) => squash(e.locator)).filter(Boolean);
      const want = squash(locator).replace(/[.;,]+$/, "");
      if (want && locs.length && !locs.some((l) => l === want || l.startsWith(want) || want.startsWith(l) || l.includes(want)))
        checks.locators.push(`${id}: ${locator}`);                     // a locator none of the record's evidence has
      if (quoted) {
        checks.quotes += 1;
        const inEv = quotedIn(quoted, rec.props?.evidence || []);
        if (!inEv) checks.quotesMissing.push(`“${quoted}” (${id})`);
      }
      const tip = [ev.quote ? `“${ev.quote}”` : "(quote withheld or not kept)", ev.locator, rec.props?.name, id].filter(Boolean).join("\n");
      return `<a href="#" class="gx-cite${seen.has(id) ? "" : " gx-cite-warn"}" data-id="${esc(id)}" title="${esc(tip)}">${esc(chipLabel(src, locator || ev.locator))}</a>`;
    }).join(" ");
  });
  return { html: out.replace(/(<[^>]*>)|([^<]+)/g, (m, tag, text) => tag || idLinks(text)), checks };   // ids in text only
}
function checksLine(c) {
  if (!c.cited) return `<p class="gx-card-warn">This answer cites no records.</p>`;
  const bad = [
    c.unknown.length ? `${c.unknown.length} cited id${c.unknown.length > 1 ? "s are" : " is"} not in this graph` : "",
    c.unreturned.length ? `${c.unreturned.length} cited record${c.unreturned.length > 1 ? "s were" : " was"} not returned by a tool while answering` : "",
    c.quotesMissing.length ? `${c.quotesMissing.length} quoted phrase${c.quotesMissing.length > 1 ? "s are" : " is"} not in the cited record's evidence` : "",
    c.locators.length ? `${c.locators.length} locator${c.locators.length > 1 ? "s are" : " is"} not one the cited record's evidence gives` : "",
  ].filter(Boolean);
  const head = `Reference checks: ${c.cited} citation${c.cited > 1 ? "s" : ""}${c.quotes ? `, ${c.quotes} quoted phrase${c.quotes > 1 ? "s" : ""}` : ""}`;
  return bad.length
    ? `<p class="gx-card-warn" title="${esc([...c.unknown, ...c.unreturned, ...c.quotesMissing, ...c.locators].join("\n"))}">${esc(head)}: ${esc(bad.join("; "))}.</p>`
    : `<p class="gx-meta gx-checks-ok" title="Each cited id is a record of this graph that a tool returned while answering, and each quoted phrase is in the cited record's evidence. These check references, not whether the record supports the sentence.">${esc(head)}: all resolve to records returned while answering${c.quotes ? ", quotes found" : ""}.</p>`;
}

// ------------------------------------------------------------------------------------------ answers with the reader's key
// The service's question loop (service/scaleweb/agent.py, answer), run in this page: the model, called from this
// browser with the reader's key, follows the query-graph skill (data/query-graph.md, written by `scale site build`)
// through describe, stats, search and query, which run SCALE's own code here (worker.js). The reader picks the
// provider: Anthropic (its Messages API), or any service in OpenAI's chat completions format (PROVIDERS). The key is kept
// in this tab (sessionStorage), or on this device (localStorage) when the reader asks, and is sent only to the chosen
// provider's API; never to the service, GitHub or anyone else. A reader's key is spent on their own account.
const ANTHROPIC = "https://api.anthropic.com/v1/messages";
// Kept by hand, newest of each family: a new model can change what a request may send, so it is tried before it is listed.
const OWN_MODELS = [["claude-opus-5-6", "Claude Opus 5.6"], ["claude-sonnet-5-6", "Claude Sonnet 5.6"], ["claude-haiku-5-5", "Claude Haiku 5.5"]];
const PROVIDERS = {
  anthropic: { name: "Anthropic", host: "api.anthropic.com", hint: "sk-ant-...", keys: "https://platform.claude.com/settings/keys" },
  openai: { name: "OpenAI", host: "api.openai.com", hint: "sk-...", keys: "https://platform.openai.com/api-keys",
    url: "https://api.openai.com/v1/chat/completions", model: "gpt-5", limit: "max_completion_tokens" },
  openrouter: { name: "OpenRouter", host: "openrouter.ai", hint: "sk-or-...", keys: "https://openrouter.ai/settings/keys",
    url: "https://openrouter.ai/api/v1/chat/completions", model: "openai/gpt-5", limit: "max_tokens" },
  gemini: { name: "Google Gemini", host: "generativelanguage.googleapis.com", hint: "", keys: "https://aistudio.google.com/apikey",
    url: "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions", model: "", limit: "max_tokens" },
  mistral: { name: "Mistral", host: "api.mistral.ai", hint: "", keys: "https://console.mistral.ai/api-keys",
    url: "https://api.mistral.ai/v1/chat/completions", model: "", limit: "max_tokens" },
};
// Any other service that takes OpenAI's chat completions format (a university's own, a model on this computer): the
// reader gives its address. Each address is a provider of its own, "other:<address>", so that a key and an approval
// given for one never reach another. Only https, or this computer. KNOWN are addresses the form suggests: a university
// asks for its own to be added here. Virginia Tech's: of its models, the one that reads the most at once (1M tokens).
const KNOWN = {
  "https://llm-api.arc.vt.edu/api/v1": { name: "Virginia Tech ARC", model: "DeepSeek-V4.1-Flash", small: /^(GLM-5\.3|gpt-oss-120b)/i, keys: "https://llm.arc.vt.edu", output: 32000 },
};
const OTHER = { name: "Other", host: "the address you give", hint: "", keys: "", model: "" };
function serviceAddress(text) {
  let u;
  try { u = new URL(String(text).trim()); } catch { throw new Error("Give the service's address, such as https://llm.example.edu/v1"); }
  const here = ["localhost", "127.0.0.1", "[::1]"].includes(u.hostname);
  if (u.protocol !== "https:" && !(here && u.protocol === "http:")) throw new Error("The address must start with https://, unless the service runs on this computer.");
  if (u.username || u.password || u.search || u.hash) throw new Error("Give the address alone: no user name, key or ? part.");
  return { here, base: (u.origin + u.pathname).replace(/\/+$/, "").replace(/\/chat\/completions$/, ""), host: u.host };
}
function otherProvider(text) {
  const { base, host, here } = serviceAddress(text), id = `other:${base}`;
  PROVIDERS[id] ||= { ...OTHER, name: host, limit: "max_tokens", output: 16000, stream: true, ...KNOWN[base], host, here, base, url: `${base}/chat/completions` };
  return id;
}
try {                                                     // the addresses of the saved keys, before the keys are read
  for (const k of JSON.parse(store.get("scale-own-keys") || "[]")) if (String(k?.provider).startsWith("other:")) otherProvider(k.provider.slice(6));
} catch { /* an entry that cannot be read is left out below */ }
// A provider's refusal, with the HTTP status it came with: what may be asked again (429, 5xx) is told by that alone.
const refused = (r, why) => Object.assign(new Error(why), { status: r.status });
// A question runs until the model answers: no token budget, no turn limit and no tool result cut short, so that the
// answer rests on every row the model asked for. The reader may stop it (Answer now), and the model then answers from
// the rows it has; the cost line says what it spent.
const WRAP_UP = "The reader asked for the answer now. Call no more tools: write the answer from the rows returned so far, "
  + "and say in the Limits line what was left unexplored.";
let answerNow = false;                                    // set by the progress card's Answer now button
// The reader's keys: a list (scale-own-keys, JSON) and the one in use (scale-own-active), kept in this tab, or on this
// device when the reader asks. Each key is {id, provider, key, model, workspace}; the one in use sets ownKey and the rest.
// A key saved with a model no longer listed moves to its family's newest (Sonnet stays Sonnet: the price the reader chose).
const family = (model) => String(model || "").split("-")[1];
const freshModel = (provider, old = "") => provider !== "anthropic" ? PROVIDERS[provider].model
  : (OWN_MODELS.find(([m]) => family(m) === family(old)) || OWN_MODELS[0])[0];
const goodModel = (provider, model) => provider === "anthropic" ? OWN_MODELS.some(([m]) => m === model)
  : !!model && !OWN_MODELS.some(([m]) => m === model);
let ownKeys = [], ownActive = "", ownKeep = false;
try { ownKeys = JSON.parse(store.get("scale-own-keys") || "[]").filter((k) => k && PROVIDERS[k.provider] && k.key); } catch { ownKeys = []; }
for (const k of ownKeys) if (!goodModel(k.provider, k.model)) k.model = freshModel(k.provider, k.model);
ownActive = store.get("scale-own-active");
ownKeep = !!inStore("localStorage", (s) => s.getItem("scale-own-keys"));
const oldKey = store.get("scale-own-key");                // a key saved before the page kept a list
if (oldKey && !ownKeys.length) {
  const provider = PROVIDERS[store.get("scale-own-provider")] ? store.get("scale-own-provider") : "anthropic";
  const model = store.get("scale-own-model");
  ownKeep = !!inStore("localStorage", (s) => s.getItem("scale-own-key"));
  ownKeys = [{ id: "k1", provider, key: oldKey, model: goodModel(provider, model) ? model : freshModel(provider, model), workspace: "" }];
  ownActive = "k1";
}
for (const k of ["scale-own-key", "scale-own-provider", "scale-own-model"]) store.set(k, "", false);
let ownKey = "", ownProvider = "anthropic", ownModel = OWN_MODELS[0][0], ownWorkspace = "";
function useOwnKeys() {                                   // the key in use, from the list; saved where the reader chose
  if (!ownKeys.some((k) => k.id === ownActive)) ownActive = ownKeys[0]?.id || "";
  const a = ownKeys.find((k) => k.id === ownActive);
  ownKey = a?.key || ""; ownProvider = a?.provider || "anthropic"; ownModel = a?.model || OWN_MODELS[0][0]; ownWorkspace = a?.workspace || "";
  store.set("scale-own-keys", ownKeys.length ? JSON.stringify(ownKeys) : "", ownKeep);
  store.set("scale-own-active", ownActive, ownKeep);
  if (ownKeep) inStore("sessionStorage", (s) => { s.removeItem("scale-own-keys"); s.removeItem("scale-own-active"); });   // one copy only
}
useOwnKeys();
const providerName = () => (ownProvider === "anthropic" ? "Anthropic" : PROVIDERS[ownProvider]?.name || ownProvider);
const labelOf = (k) => k.provider === "anthropic" ? OWN_MODELS.find(([m]) => m === k.model)[1] : `${k.model} via ${PROVIDERS[k.provider].name}`;
const modelLabel = () => labelOf({ provider: ownProvider, model: ownModel });
const tail = (key) => `…${key.slice(-4)}`;
let skillText = null;
const OWN_TOOLS = [
  { name: "describe", description: "The schema: labels and edge types with their properties (scale describe).",
    input_schema: { type: "object", properties: { names: { type: "array", items: { type: "string" } } }, required: [] } },
  { name: "stats", description: "The graph's units in use per property and its link patterns (scale graph stats). Name the labels and properties a plan needs (e.g. labels [CatalyticTest], properties [temperature, pressure]): the whole graph's units are long.",
    input_schema: { type: "object", properties: { labels: { type: "array", items: { type: "string" } }, properties: { type: "array", items: { type: "string" } } }, required: [] } },
  { name: "search", description: "Search the graph's evidence by words and meaning (scale graph search); hits lead to the records that cite them, one hit per quote (the other records citing it in `also`). Formulas keep their case: CO is carbon monoxide, Co cobalt.",
    input_schema: { type: "object", properties: { query: { type: "string" }, k: { type: "integer" }, published_before: { type: "string" } }, required: ["query"] } },
  { name: "ground", description: "What a name stands for in this graph (scale graph ground): candidate records with the rule that matched each (id, formula with its case: CO is not Co; name; alias; words; with element: true, every record holding the element in any compound), most linked first, ambiguous when several match equally (different records: choose by their links or ask, never merge), and the labels, edge types and vocabulary values the words name. Ground every name before writing a plan.",
    input_schema: { type: "object", properties: { mention: { type: "string" }, label: { type: "string" }, element: { type: "boolean" }, limit: { type: "integer" } }, required: ["mention"] } },
  { name: "profile", description: "What a set of records holds (scale graph profile): every property in use on a label's records, an edge type's links, or a plan's variable (plan, var), with how many fill it, statuses, units, sub-fields (basis, note) and examples, the evidence and links. Profile before saying something is not recorded.",
    input_schema: { type: "object", properties: { label: { type: "string" }, edge: { type: "string" }, plan: { type: "object" }, var: { type: "string" } }, required: [] } },
  { name: "explain", description: "Diagnose a plan on this graph before trusting an empty or small answer (scale graph explain): what each step reaches here, with the labels it does reach, a parent label, a reversed direction or a two-step route; typos; vocabulary values; units in use; missing ids; and the rows each stage kept. Suggestions are never applied.",
    input_schema: { type: "object", properties: { plan: { type: "object" } }, required: ["plan"] } },
  { name: "retrieve", description: "Find the records an answer is about by several routes at once, reconciled by code (scale graph retrieve): routes are plans ({name, plan, key: the variable whose records it finds}) or evidence searches ({name, search: {query, k}, label}); a route that is another path to the same records says checks: <route name> (its disagreements are reported); combine unites, intersects or subtracts them. Returns each record with the routes that found it, the records only one route found (read them), and completeness: whether an absence may be written as none or only as not found by these routes.",
    input_schema: { type: "object", properties: { routes: { type: "array", items: { type: "object" } }, combine: {}, intent: { type: "object" } }, required: ["routes"] } },
  { name: "pattern", description: "Reusable plan patterns (no name: the list), or one compiled to a plan with params: tests_with_components, distinct_count, reachable, on_loop, without, claims_about.",
    input_schema: { type: "object", properties: { name: { type: "string" }, params: { type: "object" } }, required: [] } },
  { name: "render_answer", description: "Write the answer from its typed claims so each fact is written once (scale graph render-answer): give your lead (one to three sentences), the claims and a limits line; it returns the cited Markdown (values table, relations, counts, the authors' readings, what is missing, own computations) and its check (failing claims, and numbers, records or absences in your lead and limits that no claim backs). cite: auto cites a claim's own record evidence. Fix what check lists and render again; give the rendered Markdown as your answer.",
    input_schema: { type: "object", properties: { claims: { type: "array", items: { type: "object" } }, lead: { type: "string" }, limits: { type: "string" } }, required: ["claims", "lead"] } },
  { name: "check_answer", description: "Check your answer's typed claims before you give it (scale graph check-answer): value {record or record#entry, path, value: {value|lower|upper|unit|bound|status}, cite}, relation {from, edge, to, cite}, count {value, plan and var, or retrieve}, absence {wording: none|not_found, retrieve}, interpretation {record, status, attributed_to, cite}; cite = [{source, locator, quote}]. Pass your answer's text as answer: every number and record id it states that no claim backs is listed, and every sentence saying the graph lacks something without a claim whose says quotes it; claim it, label it as your own computation (own {text, note}), or drop it. Fix or drop every claim that fails; say which are unverifiable (a withheld quote).",
    input_schema: { type: "object", properties: { claims: { type: "array", items: { type: "object" } }, answer: { type: "string", description: "your answer's text: numbers and record ids it states that no claim backs are listed" } }, required: ["claims"] } },
  { name: "proposal_procedure", description: "The procedure for a proposal (how to make a material, how to run a test the graph holds no record of): call it first when the question asks what to do, and follow it.",
    input_schema: { type: "object", properties: {}, required: [] } },
  { name: "query", description: "Run a graph query plan (scale graph query): match, steps, where, return, evidence, order_by, limit, text, published_before. Returns rows, the kind of answer and the coverage, in a compact model view (its legend says how: each quote once as E1..En, sources once, ids shortened with ~ for id_prefix; cite the full id). Rows come in pages: fetch the next with page = the result's page.next; never answer from one page as if it were all. A numeric filter states its unit; add convert: true to also compare values in another unit of the same quantity, converted exactly (temperature K, °C, °F; absolute pressure; time), e.g. {prop: temperature, op: le, value: 250, unit: °C, convert: true}. Text filters ignore case except formulas (Co is cobalt, CO carbon monoxide).",
    input_schema: { type: "object", properties: { plan: { type: "object" }, summary: { type: "boolean", description: "true: a short read first (status, sizes, distinct records, stages, left out by reason, the first rows; no evidence), to decide what to read in full" }, page: { type: "object", description: "the result's page.next, passed back whole, for its next page of rows" } }, required: ["plan"] } },
  { name: "plot", description: "Draw a chart for the reader from the graph's numbers (scale_plot_data); it appears under your answer, each point linked to its record. spec: {label (e.g. CatalyticTest), where (filters on the record), x and y (a property path such as temperature, electrode_potential or source.year; catalyst, sample or source as a category; {entries: faradaic_efficiency, target, variable} for one result entry per point; {via: [{edge, to, direction}], path} for a linked record's value; y count for records per x), series and facet (product, catalyst, sample, source, graph or a property path), mark point|line|bar|box}. Values are never converted: two units or contexts are two panels, a bound stays a bound, what was left out is counted by reason. You get the panels, counts, left_out and the points in pages (page: the result's page.next). Use it when the reader asks for a plot, a trend or a distribution.",
    input_schema: { type: "object", properties: { spec: { type: "object" }, page: { type: "integer", description: "the result's page.next, for the next page of points" } }, required: ["spec"] } },
];
// How an answer is written in this page: the principles the design review settled on (docs/answering.md).
const WORKING_HERE = `

# Answering here

You answer in a web page, through the tools given (no shell). The graph is the one the reader is viewing.

## Find before you answer
- Look before you read: call query with summary: true first (sizes, stages, the first rows, no evidence) and read in full only what you will cite. Write the answer from its claims with render_answer (cite: auto, so you never copy a locator), so that each fact is written once; it checks the answer too.
- Search first, claim last: finish every route, read what only one route found and profile the records the answer rests on before writing the answer or its first claim. Claims check what you found; they never replace finding more.
- Before writing that the graph or its records do not hold something (a date, a basis, an outcome, a note), profile those records: most such statements are about a field never read. Each that remains needs an absence claim whose says quotes it, or the wording "not found by these routes".
- Before giving the answer, write its factual claims as typed claims (values, relations, counts, absences, the authors' interpretations, each with its citations) and run check_answer: fix or drop each claim that fails, and give an absence the wording its retrieval allows.
- Ground every name first (ground): a formula keeps its case; an ambiguous name is several records, chosen by their links or asked about. For a discovery, an exhaustive list or an absence, run the plan and an evidence search together with retrieve, read the records only one route found, and write an absence as "not found by these routes" unless retrieve's completeness says the routes are exhaustive. Before reading an empty or small result as an absence, run explain on the plan.
- Search every kind of record that can hold the answer, by at least two routes (query plans and evidence searches with synonyms, narrower terms and other spellings): tests and their results (zeros, upper bounds and "inactive" included); the authors' claims and hypotheses (their explanations); components and their roles (HAS_COMPONENT role: promoter, support); and the links between them (follow SUPPORTS and CONTRADICTS from a finding to the hypothesis it bears on; INHIBITED_BY for poisons). Before saying the graph holds none, run another plan.
- Bind each result to its own product, assay, conditions and evidence (an entries step); compare or rank only within one context (comparison: scientific).
- Keep each finding in its context: the reaction, product and conditions its record states. A finding about another reaction (oil, higher alcohols, decomposition) is out of scope unless the question asks; say so if you mention it.
- Separate candidates from relevant records: read each row and drop what does not answer the question. Count sources and independent works, not records; identical wording in sibling patents is one claim repeated.
- Check counter-evidence (CONTRADICTS, competing hypotheses, controls) when the answer is causal, a consensus, an earliest record or an absence. Stop when every distinction the question asks for has support or an explicit unresolved status.
- Tool results come back whole: base the answer on all the relevant rows the plans return.
- When the reader asks for a plot, a trend or a distribution, call plot with a plot spec once query plans found the values: the chart appears under your answer; describe it from the panels and points plot returns, never from the picture.

## Write the answer (Markdown)
- Lead with the answer in 1-3 sentences. Keep the whole answer short (about 400 words) unless the question asks for a full list; put a full list in a table, not in prose.
- Then the evidence: a table when the records share columns (one row per test or finding; conditions shared by a source stated once; a column for what was varied; a column for the citation), otherwise short paragraphs. Put a caveat that changes the meaning beside its claim.
- Cite as [record id, locator], e.g. [ex:msyn/10.1021-ie50226a034/test/cu-from-sulfate, p. 3]: the page shows each as a short link with its quote, so do not repeat ids in prose. Quote a phrase in quotation marks only when it is in the cited record's evidence, exactly as stored.
- Copy each locator from the record's evidence; never guess a page. Report a claim's status as recorded (claim_status: proposed, supported, disputed, refuted, superseded): a refuted or superseded explanation is said to be so, and a missing CONTRADICTS link does not make a claim uncontested.
- Give values as reported, with unit, basis and the conditions the record states; never add or average across assays, bases or units. Copy counts, statuses (claim_status, bound, missing_reason) and identifiers exactly from the tool results; count with a query rather than by hand.
- Keep apart, visibly: what was observed; what the authors read it as showing ("**Authors' reading:**"); and your own inference ("**Our inference:**", only when asked or needed).
- **What is missing:** name an absence only for what you checked, by its kind: "the source does not state it" only when the record says so (not_reported, not_stated_in_source); "not found by these plans" when your search found nothing; a withheld quote is not missing information (the record's values and statements still count). An absence in this graph is not an absence in the literature.
- End with two short lines: **Found by:** the routes and what each returned, in one line; **Limits:** what was left out and why.
- No preamble, no restating the question, no closing summary.`;
// The cache breakpoints on the conversation: the newest two user messages, so each turn reads all that came before
// from the cache and writes only what is new (with the system prompt's, three of the four breakpoints allowed).
function markCache(messages) {
  for (const m of messages) if (Array.isArray(m.content)) for (const b of m.content) delete b.cache_control;
  messages.filter((m) => m.role === "user" && Array.isArray(m.content) && m.content.length).slice(-2)
    .forEach((m) => { m.content[m.content.length - 1].cache_control = { type: "ephemeral" }; });
}
const whole = (obj) => typeof obj === "string" ? obj : JSON.stringify(obj);

async function claude(body) {
  if (ownProvider !== "anthropic") throw new Error("The key in use was changed while this was running: start it again.");
  const fallback = !body.model.startsWith("claude-haiku");          // a declined request is answered by another model
  const r = await fetch(ANTHROPIC, { method: "POST", headers: {
    "content-type": "application/json", "x-api-key": ownKey, "anthropic-version": "2023-06-01",
    "anthropic-dangerous-direct-browser-access": "true", ...(ownWorkspace ? { "anthropic-workspace-id": ownWorkspace } : {}), ...(fallback ? { "anthropic-beta": "server-side-fallback-2026-07-01" } : {}) },
    body: JSON.stringify(fallback ? { ...body, fallbacks: "default" } : body) });
  const j = await r.json().catch(() => ({}));
  if (r.ok) return j;
  const why = j.error?.message || `HTTP ${r.status}`;
  if (r.status === 401) throw refused(r, `Anthropic did not accept the API key (${why}). Check it under Your API key.`);
  if (r.status === 429) throw refused(r, `Your API account's rate limit was reached; ask again in a minute (${why}).`);
  if (/usage limit|spend limit|credit balance/i.test(why)) throw refused(r, `Anthropic's API answered: ${why} The spend limit is set in the Claude Console (Settings, Limits, or the workspace's own limits under Settings, Workspaces), or switch to another key under Your API key.`);
  if (/prompt is too long|context window|too many tokens/i.test(why)) throw refused(r, `Anthropic's API answered: ${why} The work so far outgrew what the model can read at once: ask a narrower question, or press Answer now (or Finish now) earlier.`);
  if (/anthropic-workspace-id|scoped to a workspace/i.test(why)) throw refused(r, `Anthropic's API answered: ${why} Under Your API key, edit the key and give its Workspace ID (Claude Console, Settings, Workspaces), or use a key created inside a workspace.`);
  throw refused(r, `Anthropic's API answered: ${why}`);
}
// A streamed reply put together into the one object a reply that is not streamed would be. A service may refuse, or give
// up on, a long reply that is not streamed. One that breaks off before its end is an error, never a short answer.
async function streamed(r, name) {
  const msg = { role: "assistant", content: "" }, calls = [], reader = r.body.getReader(), text = new TextDecoder();
  let rest = "", usage = null, finish = null, error = null, ended = false;
  const line = (l) => {
    if (!l.startsWith("data:")) return;
    const data = l.slice(5).trim();
    if (data === "[DONE]") { ended = true; return; }
    let j; try { j = JSON.parse(data); } catch { return; }
    if (j.error) error = j.error;
    if (j.usage) usage = j.usage;
    const c = j.choices?.[0], d = c?.delta || {};
    if (c?.finish_reason) finish = c.finish_reason;
    if (typeof d.content === "string") msg.content += d.content;
    if (d.refusal) msg.refusal = (msg.refusal || "") + d.refusal;
    for (const t of d.tool_calls || []) {
      const at = calls[t.index ?? 0] ||= { id: "", type: "function", function: { name: "", arguments: "" } };
      if (t.id) at.id = t.id;
      if (t.function?.name) at.function.name ||= t.function.name;
      if (t.function?.arguments) at.function.arguments += t.function.arguments;
    }
  };
  try {
    for (;;) {
      const { done, value } = await reader.read();
      rest += done ? text.decode() : text.decode(value, { stream: true });
      const lines = rest.split(/\r?\n/);
      rest = done ? "" : lines.pop();
      lines.forEach(line);
      if (done) break;
    }
  } catch { ended = false; finish = null; }
  if (error) return { error };
  if (!ended && !finish) throw new Error(`${name}'s reply broke off before its end: try again.`);
  const made = calls.filter(Boolean);
  if (made.length) msg.tool_calls = made.map((c, i) => ({ ...c, id: c.id || `call_${i}` }));
  return { choices: [{ message: msg, finish_reason: finish }], ...(usage ? { usage } : {}) };
}
// OpenAI's chat completions format, which every provider but Anthropic takes here: the same tools, as functions.
async function chat(provider, body) {
  const p = PROVIDERS[provider];
  if (provider !== ownProvider) throw new Error("The key in use was changed while this was running: start it again.");   // never one provider's key to another
  const r = await fetch(p.url, { method: "POST", headers: { "content-type": "application/json", "Authorization": `Bearer ${ownKey}` },
    body: JSON.stringify(p.stream ? { ...body, stream: true, stream_options: { include_usage: true } } : body) }).catch(() => { throw Object.assign(new Error(`${p.name} could not be reached from this page. It may need a VPN, `
      + `or not accept requests from web pages${p.here ? " (a model on this computer has to allow this site: for Ollama, its OLLAMA_ORIGINS setting)" : ""}.`), { unreachable: true }); });
  const j = r.ok && /event-stream/.test(r.headers.get("content-type") || "") ? await streamed(r, p.name) : await r.json().catch(() => ({}));
  if (r.ok && !j.error) return j;
  const said = j.error?.message || j.error || j.detail || j.message;
  const why = !said ? `HTTP ${r.status}` : typeof said === "string" ? said : JSON.stringify(said);
  if (r.status === 401) throw refused(r, `${p.name} did not accept the API key (${why}). Check it under Your API key.`);
  if (r.status === 402) throw refused(r, `Your ${p.name} account has no credit left for this (${why}).`);
  if (r.status === 429) throw refused(r, `Your API account's rate limit was reached; ask again in a minute (${why}).`);
  if (/context (length|window|size)|maximum.{0,20}(context|tokens)|prompt is too long|too many (input )?tokens/i.test(why)) throw modelFault(`${p.name} answered: ${why} The paper and the work so far no longer fit in what this model reads at once.`);
  if (r.status < 500 && /\btools?\b|function.?call/i.test(why)) throw modelFault(`${p.name} answered: ${why} This model may not be able to call tools, which SCALE needs.`);
  if (r.status === 404 || /model/i.test(why)) throw refused(r, `${p.name} answered: ${why}. Check the model name under Your API key.`);
  throw refused(r, `${p.name}'s API answered: ${why}`);
}
// a plan that states no limit returns up to 1,000 rows here (the executor's own default is 200); a count is checked on the same
const roomy = (plan) => plan && typeof plan === "object" && !plan.group_by && plan.limit === undefined ? { ...plan, limit: 1000 } : plan;
const counted = (claims) => Array.isArray(claims) ? claims.map((c) => c && c.kind === "count" && c.plan ? { ...c, plan: roomy(c.plan) } : c) : claims;
const DEEP_ROWS = 300, DEEP_CHARS = 120000;               // Deep: the rows of one page of a query, and about their characters at most
let proposeText = null;
async function ownTool(name, a, plans, charts = []) {
  if (name === "plot") {                        // the chart is drawn in the answer card; the model reads it in pages
    if (!a.page) {
      const full = await scale("plot_data", { spec: a.spec });
      if (full.error) return full;
      charts.push(full);
    }
    return scale("plot_data", { spec: a.spec, view: "model", offset: Number(a.page) || 0, page_size: 40 });
  }
  if (name === "proposal_procedure") {
    if (proposeText === null) {
      const r = await fetch("data/query-graph-propose.md");
      if (!r.ok) throw new Error(`data/query-graph-propose.md: HTTP ${r.status}`);
      proposeText = await r.text();
    }
    return proposeText;
  }
  if (name === "graph_compute") return scale("graph_compute", a);      // offered only when the toolkit holds it
  if (name === "describe") return scale("describe", { names: a.names || [], domain: "catalysis", checklist: false });
  if (name === "ground") return scale("ground", { mention: String(a.mention || ""), ...(a.label ? { label: a.label } : {}), element: !!a.element, limit: Number(a.limit) || 12 });
  if (name === "explain") return scale("explain", { plan: a.plan });
  if (name === "profile") return scale("profile", { ...(a.label ? { label: a.label } : {}), ...(a.edge ? { edge: a.edge } : {}), ...(a.plan ? { plan: a.plan, var: a.var } : {}) });
  if (name === "render_answer") return scale("render_answer", { claims: counted(a.claims), lead: String(a.lead || ""), ...(a.limits ? { limits: String(a.limits) } : {}) });
  if (name === "check_answer") return scale("check_answer", { claims: counted(a.claims), ...(a.answer ? { answer: String(a.answer) } : {}) });
  if (name === "retrieve") return scale("retrieve", { routes: a.routes, ...(a.combine !== undefined ? { combine: a.combine } : {}), ...(a.intent ? { intent: a.intent } : {}) });
  if (name === "pattern") return rpc({ op: "call", tool: "pattern", args: { ...(a.name ? { name: a.name } : {}), ...(a.params ? { params: a.params } : {}) } });
  if (name === "stats") return scale("stats", { ...(Array.isArray(a.labels) ? { labels: a.labels } : {}), ...(Array.isArray(a.properties) ? { properties: a.properties } : {}) });
  if (name === "search") return scale("search", { query: String(a.query || ""), k: Number(a.k) || 10, view: "model", ...(a.published_before ? { published_before: a.published_before } : {}) });
  if (name === "query") {
    // a page of up to DEEP_ROWS rows, with room for their evidence; the rest is reached by further pages
    const res = await scale("query", { plan: roomy(a.plan), view: a.summary && !a.page ? "summary" : "model", page_size: DEEP_ROWS, page_chars: DEEP_CHARS,
      ...(a.page && typeof a.page === "object" ? a.page : {}) });
    if (!a.page) plans.push({ plan: a.plan, status: res.status || res.error, rows: (res.returned && res.returned.matched) || res.row_count || 0,
                                         kind: (res.returned && res.returned.kind) || "rows" });   // a further page is the same plan
    return res;
  }
  throw new Error(`unknown tool ${name}`);
}
// One tool-use loop for every provider and every task (a question, a curation): the model runs the tools until it
// writes its answer, or calls the stop tool (curation's done), or the reader asks it to finish (stopNow), when wrapUp
// is said to it beside the last results and its next reply ends the loop. No token budget, no turn limit and no tool
// result cut short. In Anthropic's format the conversation is cached as it grows (markCache), the tools and the
// system prompt staying the same throughout (the last turn keeps the tools, so the cache holds); in the chat
// completions format (OpenAI, OpenRouter) the provider caches the repeated prefix itself. A curation (carryOn) is over
// only when its stop tool is called: a reply that runs no tool is answered with carryOn, up to three times in a row.
async function modelLoop({ system, tools, first, run, stop = "", carryOn = "", wrapUp, stopNow, progress, alive, gate = () => {} }) {
  const provider = ownProvider, model = ownModel;
  const out = { text: "", stopInput: null, stopped: "", inTok: 0, cacheTok: 0, outTok: 0, calls: 0 };
  const chatTools = tools.map((t) => ({ type: "function", function: { name: t.name, description: t.description, parameters: t.input_schema } }));
  const messages = provider === "anthropic" ? [{ role: "user", content: first }]
    : [{ role: "system", content: system }, { role: "user", content: first }];
  const sys = [{ type: "text", text: system, cache_control: { type: "ephemeral" } }];
  for (let turn = 0, idle = 0; ; turn++) {
    const last = !!out.stopped;                             // the reader asked to finish: this reply ends the loop
    let calls, cut;                                         // [{id, name, input}], and whether the reply ran out of room
    if (provider === "anthropic") {
      gate(provider);                                       // egress: throws before a request it may not send
      markCache(messages);
      const r = await claude({ model, max_tokens: OWN_OUTPUT, system: sys, tools, messages });
      out.calls += 1;
      if (!alive()) return null;
      const u = r.usage || {};
      out.inTok += (u.input_tokens || 0) + (u.cache_creation_input_tokens || 0) + (u.cache_read_input_tokens || 0);
      out.cacheTok += u.cache_read_input_tokens || 0; out.outTok += u.output_tokens || 0;
      const blocks = r.content || [];
      messages.push({ role: "assistant", content: blocks });   // as returned, thinking blocks included
      out.text = blocks.filter((b) => b.type === "text").map((b) => b.text).join("\n").trim();
      if (r.stop_reason === "refusal") { out.stopped = "the model declined"; return out; }
      calls = blocks.filter((b) => b.type === "tool_use").map((c) => ({ id: c.id, name: c.name, input: c.input || {} }));
      cut = r.stop_reason === "max_tokens";
    } else {
      gate(provider);
      const r = await chat(provider, { model, messages, tools: chatTools, [PROVIDERS[provider].limit]: PROVIDERS[provider].output || OWN_OUTPUT });
      out.calls += 1;
      if (!alive()) return null;
      out.inTok += r.usage?.prompt_tokens || 0; out.cacheTok += r.usage?.prompt_tokens_details?.cached_tokens || 0;
      out.outTok += r.usage?.completion_tokens || 0;
      const choice = r.choices?.[0] || {}, msg = choice.message || { role: "assistant", content: "" };
      messages.push(msg);                                   // as returned (OpenRouter's reasoning details included)
      out.text = (typeof msg.content === "string" ? msg.content : (msg.content || []).map((c) => c.text || "").join("\n")).trim();
      if (msg.refusal || choice.finish_reason === "content_filter") { out.stopped = "the model declined"; out.text ||= msg.refusal || ""; return out; }
      calls = (msg.tool_calls || []).filter((c) => c.type === "function" || c.function).map((c) => {
        let input = {}; try { input = JSON.parse(c.function.arguments || "{}"); } catch { /* answered as an error below */ input = null; }
        return { id: c.id, name: c.function.name, input };
      });
      cut = choice.finish_reason === "length";
    }
    const ending = stop && calls.find((c) => c.name === stop);
    if (ending) { out.stopInput = ending.input || {}; return out; }
    if (!calls.length && carryOn && !last && idle < 3 && !stopNow()) {
      idle += 1;
      if (!out.text) messages.pop();                        // a reply of thinking alone: an empty one may be refused
      messages.push({ role: "user", content: (cut ? "Your last reply reached its length limit before it called a tool. Think briefly and work in small steps. " : "") + carryOn });
      continue;
    }
    if (!calls.length || last) {
      if (cut) out.stopped ||= "the reply ran out of room";
      else if (carryOn && !calls.length) out.stopped ||= "the model stopped before it said it was done";
      return out;
    }
    idle = 0;
    progress(`Turn ${turn + 1}: ${calls.map((c) => c.name).join(", ")}`);
    const results = [];
    for (const c of calls) {
      let content, error = false;
      try {
        if (c.input === null) throw new Error("the tool call's arguments were not valid JSON");
        content = whole(await run(c.name, c.input));
      } catch (err) { content = `Error: ${err.message || err}`; error = true; }
      if (!alive()) return null;
      results.push(provider === "anthropic" ? { type: "tool_result", tool_use_id: c.id, content, ...(error ? { is_error: true } : {}) }
        : { role: "tool", tool_call_id: c.id, content });
    }
    if (stopNow()) out.stopped = "finished early, on request";
    if (provider === "anthropic") {
      if (out.stopped) results.push({ type: "text", text: wrapUp });
      messages.push({ role: "user", content: results });
    } else {
      messages.push(...results);
      if (out.stopped) messages.push({ role: "user", content: wrapUp });
    }
  }
}
const OWN_OUTPUT = 32000;                                 // the most one reply may write (its thinking and the answer included)
const tokenLine = (inTok, cacheTok, outTok) =>
  `${inTok.toLocaleString()} input (${cacheTok.toLocaleString()} read from the cache) and ${outTok.toLocaleString()} output tokens`;
const accountLine = (r) => `${tokenLine(r.inTok, r.cacheTok, r.outTok)} on your API account`;
// A question over the graph on the canvas, in the fixed loop of `scale ask` (tools/ask.py, docs/answering.md): code in
// this page's worker (the toolkit's ask_step) finds the context, runs the plan, revises it with explain's feedback and
// renders and checks the answer; the reader's provider is called between the steps, a plain request with no tools: a
// plan, then an answer (2 calls for a clean run, at most 2 + revisions + 1). No model package is needed anywhere: the
// page calls the provider itself. How much room it takes is the answer-depth slider beside the question box: Fast (the
// default) and Thorough are depths of that loop (tools/ask.py DEPTHS, carried in its step state), Deep (askDeep) is the
// query-graph skill's tool loop, for discovery, exhaustive lists and proposals. The reader's choice is kept on this
// device; an absence or a failed check offers the next depth in one click.
const DEPTH_STOPS = [
  { id: "fast", name: "Fast", tip: "Fast (default): the model writes one query plan, the plan runs in this browser, and "
    + "the model writes the answer from up to 40 rows picked across the sources, which code checks; up to 2 revisions of the plan. 2 model calls for a clean run, at most 5." },
  { id: "thorough", name: "Thorough", tip: "Thorough: the same loop with more context (16 evidence passages, 5 worked "
    + "plans, up to 100 rows) and up to 4 revisions, and a second search over the whole graph before an absence is reported. 2 model "
    + "calls for a clean run, at most 7." },
  { id: "deep", name: "Deep", tip: "Deep: the model runs the query-graph skill's tools itself, turn after turn (often 10 "
    + "to 30 model calls). Slower and costlier; for discovery, exhaustive lists and proposals." },
];
const DEPTH_KEY = "scale-answer-depth";
const depthAt = () => DEPTH_STOPS[Number($("depth-input").value)] || DEPTH_STOPS[0];
function setDepth(i, keep = true) {
  const stop = DEPTH_STOPS[i] || DEPTH_STOPS[0], input = $("depth-input");
  input.value = String(DEPTH_STOPS.indexOf(stop));
  input.title = `${stop.tip} Applies to questions answered with your API key.`;
  input.setAttribute("aria-valuetext", `${stop.name}: ${stop.tip}`);
  document.querySelectorAll(".gx-depth-stop").forEach((b) => {
    const s = DEPTH_STOPS[Number(b.dataset.stop)];
    b.classList.toggle("is-on", s === stop);
    b.title = s.tip;
  });
  if (keep) try { localStorage.setItem(DEPTH_KEY, stop.id); } catch { /* not kept: the slider still works in this tab */ }
}
{
  let saved = "fast";
  try { saved = localStorage.getItem(DEPTH_KEY) || "fast"; } catch { /* storage blocked: Fast */ }
  setDepth(Math.max(0, DEPTH_STOPS.findIndex((s) => s.id === saved)), false);
  $("depth-input").addEventListener("input", () => setDepth(Number($("depth-input").value)));
  document.querySelectorAll(".gx-depth-stop").forEach((b) => (b.onclick = () => { setDepth(Number(b.dataset.stop)); $("depth-input").focus(); }));
}
// The next depth up, offered on an answer that is an absence or failed its check: the slider moves and the question is
// asked again.
function nextDepth(id, question) {
  const i = DEPTH_STOPS.findIndex((s) => s.id === id);
  const next = DEPTH_STOPS[i + 1];
  return next && { name: next.name, tip: next.tip, go: () => { setDepth(i + 1); askOwnKey(question); } };
}
async function plainReply(provider, model, messages, use) {
  const system = messages.filter((m) => m.role === "system").map((m) => m.content).join("\n\n");
  const rest = messages.filter((m) => m.role !== "system").map((m) => ({ role: m.role, content: m.content }));
  if (provider === "anthropic") {
    const r = await claude({ model, max_tokens: OWN_OUTPUT, system, messages: rest });
    const u = r.usage || {};
    use.inTok += (u.input_tokens || 0) + (u.cache_creation_input_tokens || 0) + (u.cache_read_input_tokens || 0);
    use.cacheTok += u.cache_read_input_tokens || 0; use.outTok += u.output_tokens || 0;
    if (r.stop_reason === "refusal") throw new Error("The model declined the request.");
    return (r.content || []).filter((b) => b.type === "text").map((b) => b.text).join("\n");
  }
  const r = await chat(provider, { model, messages: [{ role: "system", content: system }, ...rest], [PROVIDERS[provider].limit]: PROVIDERS[provider].output || OWN_OUTPUT });
  use.inTok += r.usage?.prompt_tokens || 0; use.cacheTok += r.usage?.prompt_tokens_details?.cached_tokens || 0;
  use.outTok += r.usage?.completion_tokens || 0;
  const choice = r.choices?.[0] || {}, msg = choice.message || {};
  if (msg.refusal || choice.finish_reason === "content_filter") throw new Error("The model declined the request.");
  return typeof msg.content === "string" ? msg.content : (msg.content || []).map((c) => c.text || "").join("\n");
}
async function askOwnKey(question, depth = depthAt().id) {
  if (depth === "deep") return askDeep(question);
  const stop = DEPTH_STOPS.find((s) => s.id === depth) || DEPTH_STOPS[0];
  leaveSchema();
  const g = G, modelName = modelLabel(), provider = ownProvider, model = ownModel;
  // egress: the plan prompt holds this graph's digest and evidence, the answer prompt its rows; a graph with closed
  // records reaches the provider only once the reader approves it for their levels, unless it was made in this browser
  // (ownKeyLevels; checked here and before each call)
  const levels = ownKeyLevels(), destination = `provider:${provider}`;
  const check = () => egressGate(levels, destination, PROVIDERS[provider].name, egressApprovals)();
  try { check(); } catch (err) { return egressCard(err, levels, destination, () => askOwnKey(question, depth)); }
  const lines = [];
  const progress = (line) => {
    if (G !== g) return;
    if (line) lines.push(line);
    card("Answer", `<p class="gx-meta">Answering (${esc(stop.name)}) with ${esc(modelName)} and your API key: the model writes a query plan and then the answer; the plan runs in this browser.</p>
      ${lines.map((l) => `<p class="gx-meta">${esc(l)}</p>`).join("")}`);
  };
  progress(`Finding the context: evidence search, schema digest, worked plans${depth === "thorough" ? " (Thorough: more of each)" : ""}…`);
  const use = { inTok: 0, cacheTok: 0, outTok: 0, calls: 0 };
  try {
    let r = await scale("ask_step", { question, depth });
    while (r && !r.error && !r.done) {
      const st = r.state, n = st.attempts.length;
      if (n) { const a = st.attempts[n - 1]; progress(`Plan ${n}: ${a.error ? `did not run (${String(a.error).slice(0, 160)})` : `${a.status}, ${a.rows} rows`}`); }
      progress(st.stage === "plan" ? (n ? "Revising the plan with explain's feedback…" : "Writing a query plan…")
        : st.repaired ? "The answer's check failed: repairing it…" : "Writing the answer from the returned rows…");
      check();                                            // egress: throws before a request it may not send
      const reply = await plainReply(provider, model, r.messages, use);
      use.calls += 1;
      if (G !== g) return;                                // another graph was opened meanwhile
      r = await scale("ask_step", { state: st, reply });
    }
    if (!r || r.error) throw new Error((r && r.error) || "the answer step returned nothing");
    if (G !== g) return;
    const out = r.result;
    // an absence, an unanswered question or an answer whose check failed offers the next depth in one click
    const short = out.answer_kind !== "answered" || !(out.check && out.check.passes);
    answerCard({ answer: out.answer, cited: out.cited, check: out.check, seen: new Set(out.records || []), kind: out.answer_kind,
      next: short ? nextDepth(depth, question) : null,
      plans: out.attempts.map((a) => ({ plan: a.plan, status: a.error ? `error: ${a.error}` : a.status, rows: a.rows })) },
    `${stop.name} · ${use.calls} model call${use.calls === 1 ? "" : "s"} (at most ${out.max_model_calls}); ${accountLine(use)}`);
  } catch (err) {
    if (G !== g) return;
    if (outOfMemory(err.message)) return card("Answer", `<p class="gx-card-warn">${esc(answerOutOfMemory())}</p>`);
    const next = nextDepth(depth, question);
    card("Answer", `<p class="gx-card-warn">${esc(err.message || err)}</p>
      ${next ? `<button type="button" class="gx-btn gx-btn-tiny" id="answer-next" title="${esc(next.tip)}">Try ${esc(next.name)}</button>` : ""}`);
    if (next) $("answer-next").onclick = next.go;
  }
}
// Deep's tools: the page's own (OWN_TOOLS), and the toolkit's graph computation (scale_graph_compute) when the worker's
// toolkit holds it, found by asking the worker which tools it has, so Deep picks it up once it is there.
let deepToolList = null;
async function deepTools() {
  if (deepToolList) return deepToolList;
  const extra = [];
  try {
    const gc = (await rpc({ op: "tools" }) || []).find((t) => t.name === "scale_graph_compute");
    if (gc) {
      const { document: _d, path: _p, ...props } = (gc.parameters && gc.parameters.properties) || {};
      extra.push({ name: "graph_compute", description: gc.description, input_schema: { type: "object", properties: props,
        required: ((gc.parameters && gc.parameters.required) || []).filter((x) => x !== "document" && x !== "path") } });
    }
  } catch { /* the worker could not list its tools: the page's own */ }
  return (deepToolList = [...OWN_TOOLS, ...extra]);
}
// Deep: the query-graph skill's tool loop over the graph on the canvas (slower; discovery, exhaustive lists, proposals).
async function askDeep(question) {
  leaveSchema();
  const g = G, modelName = modelLabel();
  // egress: the tool results are drawn from this graph; a graph with closed records reaches the provider only once the
  // reader approves it for their levels, unless it was made in this browser (ownKeyLevels; checked here and again
  // before every request of the loop)
  const levels = ownKeyLevels(), destination = `provider:${ownProvider}`;
  // the loop gates each request by the provider it actually sends to (the reader may switch keys meanwhile)
  const check = (provider = ownProvider) => egressGate(levels, `provider:${provider}`, PROVIDERS[provider].name, egressApprovals)();
  try { check(); } catch (err) { return egressCard(err, levels, destination, () => askDeep(question)); }
  answerNow = false;
  const progress = (line) => {
    if (G !== g) return;
    card("Answer", `<p class="gx-meta">Answering in Deep mode with ${esc(modelName)} and your API key; the query plans run in this browser.</p>${line ? `<p class="gx-meta">${esc(line)}</p>` : ""}
      <button type="button" class="gx-btn gx-btn-tiny" id="answer-now"${answerNow ? " disabled" : ""} title="Stop running plans and answer from the rows returned so far">${answerNow ? "Answering from the rows so far…" : "Answer now"}</button>`);
    const b = $("answer-now");
    if (b) b.onclick = () => { answerNow = true; b.disabled = true; b.textContent = "Answering from the rows so far…"; };
  };
  progress("");
  const plans = [], seen = new Set(), charts = [];        // the plans run, every record id a tool returned, the charts drawn
  const run = async (name, input) => { const res = await ownTool(name, input, plans, charts); returnedIds(res, seen); return res; };
  try {
    if (skillText === null) {
      const s = await fetch("data/query-graph.md");
      if (!s.ok) throw new Error(`data/query-graph.md: HTTP ${s.status}`);
      skillText = await s.text();
    }
    const r = await modelLoop({ system: skillText + WORKING_HERE, tools: await deepTools(), first: question,
      run, wrapUp: WRAP_UP, stopNow: () => answerNow, progress, alive: () => G === g, gate: check });
    if (!r) return;                                         // another graph was opened meanwhile
    const stopped = r.stopped === "finished early, on request" ? ANSWERED_EARLY : r.stopped;
    answerCard({ answer: r.text, plans, stopped, seen, charts }, `Deep · ${r.calls} model call${r.calls === 1 ? "" : "s"}; ${accountLine(r)}`);
  } catch (err) {
    if (G === g) card("Answer", `<p class="gx-card-warn">${esc(outOfMemory(err.message) ? answerOutOfMemory() : err.message || err)}</p>`);
  }
}
// An answer SCALE in the page ran out of memory for (its evidence index, a plan's rows): said plainly, with how to
// have the question answered over the whole document, never the worker's traceback.
function answerOutOfMemory() {
  return notAnsweredHere({ reason: "memory", what: G?.entry.windowed ? "the bundle's document" : "this graph" }, localScale(bundle));
}
const ANSWERED_EARLY = "you asked for the answer before the model had finished; it answered from the rows returned so far";
function renderOwnKey() {
  const btn = $("ownkey-btn");
  $("ownkey-label").textContent = ownKey ? modelLabel() : "Set an API key";
  btn.classList.toggle("gx-ownkey-btn-set", !!ownKey);
  btn.classList.toggle("gx-ownkey-btn-unset", !ownKey);
  btn.title = ownKey ? `Questions are answered with your ${PROVIDERS[ownProvider].name} key ${tail(ownKey)} (${modelLabel()}); click to switch or add keys`
    : "No API key set: questions list the matching evidence. Click to add your own key (Anthropic, OpenAI, your university's service or another) and have them answered in words";
  $("search-input").placeholder = ownKey ? "Ask a question..." : "Search by asking...";
}
// Saved keys show which one is in use. The shared add/edit form opens on request, or for the first key.
let ownForm = { editing: "", provider: "" };
function ownKeyMenu(note = "") {
  const box = $("ownkey-menu");
  const editing = ownKeys.find((k) => k.id === ownForm.editing);
  const formOpen = !ownKeys.length || ownForm.open || !!editing;
  const shown = ownForm.provider || editing?.provider || (ownKeys.length ? ownProvider : "anthropic");
  const isOther = shown.startsWith("other"), p = PROVIDERS[shown] || OTHER;
  const sameKey = editing && editing.provider === shown;
  const model = sameKey ? editing.model : isOther ? "" : freshModel(shown);
  box.innerHTML = `
    ${!ownKeys.length ? `<p class="gx-ownkey-note">Add a key to answer questions in words.</p>` : ""}
    ${note ? `<p class="gx-account-note gx-err" role="alert">${esc(note)}</p>` : ""}
    ${ownKeys.length ? `<div class="gx-ownkey-list" role="radiogroup" aria-label="Saved keys">${ownKeys.map((k) => `
      <div class="gx-ownkey-row${k.id === ownActive ? " is-active" : ""}">
        <label class="gx-ownkey-use" title="${esc(labelOf(k))}">
          <input type="radio" name="ownkey-active" class="gx-ownkey-radio" data-use="${esc(k.id)}"${k.id === ownActive ? " checked" : ""}>
          <span><b>${esc(k.provider === "anthropic" ? labelOf(k) : k.model)}</b><small>${esc(PROVIDERS[k.provider].name)} key ${esc(tail(k.key))}${k.workspace ? ` · workspace ${esc(k.workspace)}` : ""}</small></span></label>
        <button type="button" class="gx-ownkey-act" data-edit="${esc(k.id)}" aria-label="Edit ${esc(PROVIDERS[k.provider].name)} key ${esc(tail(k.key))}" title="Change its model or replace the key">Edit</button>
        <button type="button" class="gx-ownkey-act" data-remove="${esc(k.id)}" aria-label="Remove ${esc(PROVIDERS[k.provider].name)} key ${esc(tail(k.key))}" title="Forget this key">Remove</button>
      </div>`).join("")}</div>` : ""}
    ${formOpen ? `<form class="gx-ownkey-form" id="ownkey-form" aria-label="${editing ? "Edit key" : "Add key"}">
      <div class="gx-ownkey-formhead">${editing ? "Edit key" : "Add key"}${ownKeys.length ? `<button type="button" class="gx-ownkey-act" id="ownkey-cancel">Cancel</button>` : ""}</div>
      <label>Provider<select class="gx-select" id="ownkey-provider">${Object.entries(PROVIDERS).filter(([, v]) => !v.base).map(([k, v]) =>
        `<option value="${k}"${k === shown ? " selected" : ""}>${esc(v.name)}</option>`).join("")}<option value="other"${isOther ? " selected" : ""}>Other (your university, Ollama, ...)</option></select></label>
      ${isOther ? `<label>Service address<input type="text" id="ownkey-address" autocomplete="off" spellcheck="false" inputmode="url"
        placeholder="https://llm.example.edu/v1" value="${esc(p.base || "")}" list="ownkey-known" aria-describedby="ownkey-address-help"></label>
        <datalist id="ownkey-known">${Object.entries(KNOWN).map(([a, k]) => `<option value="${esc(a)}">${esc(k.name)}</option>`).join("")}</datalist>
        <small class="gx-ownkey-help" id="ownkey-address-help">Any service that is OpenAI-compatible; its documentation gives this address, often ending in /v1. Use your own key. For a model on this computer, no key is needed.</small>` : ""}
      <label>API key<input type="password" id="ownkey-input" autocomplete="off" spellcheck="false"
        placeholder="${sameKey ? `${tail(editing.key)} kept; paste another to replace it` : p.hint}"></label>
      <label>Model${shown === "anthropic"
        ? `<select class="gx-select" id="ownkey-model">${OWN_MODELS.map(([m, n]) => `<option value="${m}"${m === model ? " selected" : ""}>${n}</option>`).join("")}</select>`
        : `<input type="text" id="ownkey-model" autocomplete="off" spellcheck="false" value="${esc(model)}" placeholder="${esc(p.model || "as the service names it")}" aria-describedby="ownkey-model-help">`}</label>
      ${shown === "anthropic" ? "" : `<small class="gx-ownkey-help" id="ownkey-model-help">To curate papers, choose one with ${NEEDS}.</small>`}
      ${shown === "anthropic" ? `<details class="gx-ownkey-advanced"${sameKey && editing.workspace ? " open" : ""}><summary>Advanced</summary>
        <label>Workspace ID<input type="text" id="ownkey-workspace" autocomplete="off" spellcheck="false" aria-describedby="ownkey-workspace-help"
          placeholder="wrkspc_..." value="${esc(sameKey ? editing.workspace || "" : "")}"></label>
        <small id="ownkey-workspace-help">Only for a key not scoped to a workspace.</small></details>` : ""}
      <p class="gx-account-note gx-err" id="ownkey-error" role="alert"></p>
      <button class="gx-btn gx-btn-primary" type="submit">${editing ? "Save changes" : "Save key"}</button>
    </form>` : `<button class="gx-ownkey-act gx-ownkey-add" type="button" id="ownkey-add" aria-expanded="false">+ Add key</button>`}
    <p class="gx-ownkey-note">Stored in this browser, sent only to ${esc(p.host)}.
      ${p.keys ? `<a href="${p.keys}" target="_blank" rel="noopener">${isOther ? "Get your own key; do not share it." : "Use a key with a spend limit."}</a>` : ""}
      ${formOpen && shown !== "anthropic" ? "Models differ in how well they curate: check the values before you contribute." : ""}</p>
    <div class="gx-ownkey-footer">
      <label class="gx-ownkey-keep" title="Otherwise, keys are kept until this tab closes"><input type="checkbox" id="ownkey-keep"${ownKeep ? " checked" : ""}>Remember on this device</label>
      ${ownKeys.length ? `<button class="gx-ownkey-act" type="button" id="ownkey-forget" aria-label="Forget all keys">Forget all</button>` : ""}
    </div>`;
  box.querySelectorAll("[data-use]").forEach((b) => (b.onchange = () => {
    ownActive = b.dataset.use; useOwnKeys(); renderOwnKey(); ownKeyMenu(); box.querySelector("[data-use]:checked").focus();
  }));
  box.querySelectorAll("[data-edit]").forEach((b) => (b.onclick = () => { ownForm = { editing: b.dataset.edit, provider: "" }; ownKeyMenu(); $("ownkey-input").focus(); }));
  box.querySelectorAll("[data-remove]").forEach((b) => (b.onclick = () => {
    ownKeys = ownKeys.filter((k) => k.id !== b.dataset.remove);
    if (ownForm.editing === b.dataset.remove) ownForm = { editing: "", provider: "" };
    useOwnKeys(); renderOwnKey(); ownKeyMenu();
    (box.querySelector("[data-use]:checked") || $("ownkey-input")).focus();
  }));
  $("ownkey-add")?.addEventListener("click", () => { ownForm = { editing: "", provider: "", open: true }; ownKeyMenu(); $("ownkey-input").focus(); });
  $("ownkey-cancel")?.addEventListener("click", () => {
    ownForm = { editing: "", provider: "" }; ownKeyMenu();
    (editing ? [...box.querySelectorAll("[data-edit]")].find((b) => b.dataset.edit === editing.id) : $("ownkey-add")).focus();
  });
  $("ownkey-provider")?.addEventListener("change", (e) => { ownForm = { ...ownForm, provider: e.target.value }; ownKeyMenu(); $("ownkey-provider").focus(); });
  $("ownkey-address")?.addEventListener("change", (e) => {  // a known service's usual model, unless one is given
    const known = KNOWN[e.target.value.trim().replace(/\/+$/, "")];
    if (known && !$("ownkey-model").value.trim()) $("ownkey-model").value = known.model;
  });
  $("ownkey-keep").onchange = (e) => { ownKeep = e.target.checked; useOwnKeys(); };
  $("ownkey-form")?.addEventListener("submit", (e) => {
    e.preventDefault();
    let provider = shown;
    if (isOther) try { provider = otherProvider($("ownkey-address").value); } catch (err) { $("ownkey-error").textContent = err.message; $("ownkey-address").focus(); return; }
    const sameKey = editing && editing.provider === provider;                     // the same address too
    const key = $("ownkey-input").value.trim() || (sameKey ? editing.key : "") || (PROVIDERS[provider].here ? "none" : "");   // a key is never carried to another provider
    if (!key) { $("ownkey-error").textContent = `Paste your ${PROVIDERS[provider].name} API key first.`; $("ownkey-input").focus(); return; }
    const m = $("ownkey-model").value.trim();
    if (!goodModel(provider, m)) { $("ownkey-error").textContent = "Give a model name."; $("ownkey-model").focus(); return; }
    const entry = { id: editing?.id || `k${Date.now().toString(36)}`, provider, key, model: m, workspace: $("ownkey-workspace")?.value.trim() || "" };
    ownKeys = editing ? ownKeys.map((k) => k.id === editing.id ? entry : k) : [...ownKeys.filter((k) => !(k.provider === provider && k.key === key && (!isOther || k.model === m))), entry];
    ownActive = entry.id; ownForm = { editing: "", provider: "" };
    useOwnKeys(); renderOwnKey();
    box.hidden = true; $("ownkey-btn").setAttribute("aria-expanded", "false");
    $("ownkey-btn").focus();
  });
  $("ownkey-forget")?.addEventListener("click", () => {
    ownKeys = []; ownActive = ""; ownForm = { editing: "", provider: "" };
    useOwnKeys(); renderOwnKey(); ownKeyMenu(); $("ownkey-input").focus();
  });
  box.hidden = false;
  $("ownkey-btn").setAttribute("aria-expanded", "true");
}
function openOwnKeyMenu(edit = false) {              // edit: the key in use, its form open at the model
  for (const [, b] of menus) if (b !== $("ownkey-menu")) b.hidden = true;
  ownForm = edit && ownActive ? { editing: ownActive, provider: "" } : { editing: "", provider: "" };
  ownKeyMenu();
  if (edit && $("ownkey-model")) { $("ownkey-model").focus(); return; }
  ($("ownkey-input") || $("ownkey-menu").querySelector("[data-use]:checked")).focus();
}

// ------------------------------------------------------------------------------------------ Analyze
// The graph's numbers as charts (docs/analyze.md). The points come from SCALE's own code in the worker (scale_plot_data:
// scale.plotdata), as `scale graph plot-data` gives them: each value as reported, a bound as a bound, values in two
// units or two comparison contexts in two panels, never one axis, and everything left out counted by reason. The panel
// offers the charts SCALE suggests for the graph and a builder (records, y, x, series, facet, mark); a click on a point
// selects its record in the graph and shows its evidence. A Dataset (or TimeSeries) record's own file can be attached
// in the inspector: it is read in this browser (its sha256 checked against the record), plotted by its columns, and sent
// nowhere, kept only while the tab is open.
const LINKED_FILE_LABELS = ["Dataset", "TimeSeries"];
const A = { from: "graph", stats: null, suggestions: null, label: "", files: new Map(), result: null, spec: null, run: 0,
  with: new Set(), loaded: new Set() };
const REASONS = {
  absent: "the record states no such value", not_linked: "no linked record", unit_unstated: "no unit stated",
  ambiguous_multiple_values: "several values where one is needed", missing_context: "a context its comparison needs is not stated",
  incompatible_context: "its contexts are stated two ways", incompatible_unit: "a unit its kind cannot be in, or one the contracts do not read",
  proposal_not_observation: "a proposal, not an observation", prediction_not_observation: "a prediction, not an observation",
  superseded: "superseded by a newer version", not_reported: "not reported", not_measured: "not measured", not_applicable: "not applicable",
  empty: "an empty cell", unpaired_entries: "two result entries of one record that no assay pairs (never paired by position)",
  not_bound: "nothing bound",
};
const reasonText = (key) => {
  const [axis, code, ...rest] = key.split(":");
  return `${axis}: ${REASONS[code] || code.replace(/_/g, " ")}${rest.length ? ` (${rest.join(":").replace(/_/g, " ")})` : ""}`;
};
function resetAnalyze() {
  Object.assign(A, { from: "graph", stats: null, suggestions: null, label: "", files: new Map(), result: null, spec: null, run: A.run + 1,
    with: new Set(), filters: [], collapsed: false });
  if (!$("analyze").hidden) renderAnalyze();
}
function openAnalyze(on = $("analyze").hidden) {
  if (on && analyzeWhyNot()) { status(analyzeWhyNot()); return; }
  $("analyze").hidden = !on;
  $("analyze-open").setAttribute("aria-pressed", String(on));
  if (on) renderAnalyze();
}
// why Analyze has nothing to show for the graph on screen, or "" when it has: no graph, a graph not loaded into SCALE
// here, or a graph with no records (a graph's numbers, and the counts of its categories, plot)
function analyzeWhyNot() {
  if (!G) return "Open a graph first: Analyze plots the numbers of the graph on screen.";
  const B = G.base || G;
  if (!B.loaded && !B.entry?.windowed) return "The graph is still loading into SCALE here.";
  if (B.entry?.windowed) return "This graph is drawn a window at a time: Analyze reads a graph opened whole.";
  return B.doc.nodes.length ? "" : "This graph holds no records to plot.";     // counts of categories plot too
}
function syncAnalyze() {
  const why = analyzeWhyNot(), b = $("analyze-open");
  b.setAttribute("aria-disabled", String(!!why));
  b.title = why || "Analyze: plot the graph's numbers (suggested charts, or build one)";
  if (why && !$("analyze").hidden) { $("analyze").hidden = true; b.setAttribute("aria-pressed", "false"); }
}
$("analyze-open").onclick = () => openAnalyze();
$("analyze-close").onclick = () => { openAnalyze(false); $("analyze-open").focus(); };
// keyboard: Escape closes the panel and returns to its button; opening it puts the focus inside
$("analyze").addEventListener("keydown", (e) => { if (e.key === "Escape" && !e.target.closest("select")) { openAnalyze(false); $("analyze-open").focus(); } });
$("analyze-open").addEventListener("click", () => { if (!$("analyze").hidden) setTimeout(() => $("analyze-close").focus(), 0); });
function chartColours(dark = false) {
  if (dark) return { fg: "#f4f4f6", muted: "#a3a6b1", line: "#2c3040", bg: "#0f121c" };
  const cs = getComputedStyle(document.documentElement), v = (n) => cs.getPropertyValue(n).trim();
  return { fg: v("--fg"), muted: v("--muted"), line: v("--line"), bg: v("--bg") };
}
const option = (value, label, selected) => `<option value="${esc(value)}"${selected ? " selected" : ""}>${esc(label)}</option>`;
const nice = (s) => String(s).replace(/^results\./, "results: ").replace(/_/g, " ");

async function renderAnalyze() {
  const body = $("analyze-body"), run = A.run;
  const files = [...A.files.entries()];
  $("analyze-from").innerHTML = [`<button type="button" role="tab" class="gx-an-tab" data-from="graph" aria-selected="${A.from === "graph"}">The graph</button>`,
    ...files.map(([id, f]) => `<button type="button" role="tab" class="gx-an-tab" data-from="${esc(id)}" aria-selected="${A.from === id}" title="${esc(f.name)}, attached to ${esc(name(G.byId.get(id)))}">${esc(trunc(f.name, 28))}</button>`)].join("");
  $("analyze-from").querySelectorAll("[data-from]").forEach((b) => (b.onclick = () => { A.from = b.dataset.from; A.result = null; renderAnalyze(); }));
  if (A.from !== "graph" && A.files.has(A.from)) return renderFileBuilder(body, A.from);
  if (!G || !G.loaded) {
    body.innerHTML = `<p class="gx-muted">${G ? "This graph is drawn a window at a time and is not loaded into SCALE here: Analyze reads a graph opened whole." : "Open a graph first."}</p>`;
    return;
  }
  if (!A.stats) {
    body.innerHTML = `<p class="gx-muted">Reading what the graph holds…</p>`;
    try {
      const [stats, sug] = await Promise.all([scale("stats", {}), scale("plot_data", { suggest: true })]);
      if (run !== A.run) return;
      if (stats.error) throw new Error(stats.error);
      A.stats = stats; A.suggestions = sug.error ? { suggestions: [], error: sug.error } : sug;
      const labels = Object.keys(stats.units_in_use || {}).filter((l) => (stats.node_labels || {})[l]);
      A.label = A.suggestions.suggestions[0]?.label || (labels.includes("CatalyticTest") ? "CatalyticTest" : labels[0] || "");
    } catch (err) { body.innerHTML = `<p class="gx-card-warn">${esc(err.message || err)}</p>`; return; }
    let last = null;                                 // the chart last drawn of this graph, in this tab
    try { last = JSON.parse(inStore("sessionStorage", (st) => st.getItem(`scale-analyze:${G.entry.id}`)) || "null"); } catch { last = null; }
    if (last && !A.spec) {
      const spec = last.spec || last;
      A.with = new Set((last.with || []).filter((id) => manifest.some((e) => e.id === id)));
      A.label = spec.label || A.label;
      return plotGraph(spec);
    }
  }
  const labels = Object.keys(A.stats.node_labels || {}).filter((l) => !["Institution", "Project"].includes(l)).sort();
  const ch = choices(A.stats, A.label);
  const xVia = ch.via.map((o) => [o.value, o.text]);
  const viaEntries = xVia.filter(([v]) => v.includes('"entries"'));
  const yOpts = [["count", "count of records (bars, or a histogram of x)"], ...ch.entries.map((p) => [`e:${p}`, `${nice(p)} (one result entry per point)`]),
    ...ch.numeric.map((p) => [`p:${p}`, nice(p)])];
  const xOwn = [...ch.numeric.map((p) => [`p:${p}`, nice(p)]), ...ch.entries.map((p) => [`e:${p}`, `${nice(p)} (one result entry per point)`]),
    ...ch.linked.map((p) => [`c:${p}`, `${p} (category)`]), ...ch.text.map((p) => [`p:${p}`, `${nice(p)} (category)`]),
    ...(ch.linked.includes("source") ? [["p:source.year", "source year"]] : [])];
  const groups = [["", "none"], ["conditions", "conditions (tests run differently apart)"], ...ch.linked.map((p) => [`c:${p}`, p]),
    ...(ch.linked.includes("source") ? [["p:source.year", "source year"]] : []), ["graph", "graph"], ...ch.text.map((p) => [`p:${p}`, nice(p)])];
  const s = A.spec || {};
  const pick = (v) => (v === "count" ? "count" : typeof v === "object" && v
    ? (v.via ? `v:${JSON.stringify(v.entries ? { via: v.via, entries: v.entries } : { via: v.via, path: v.path || "" })}` : `e:${v.entries}`)
    : v ? (["catalyst", "sample", "source"].includes(v) ? `c:${v}` : `p:${v}`) : "");
  const sel = { y: pick(s.y), x: pick(s.x), series: s.series ? (["product", "conditions", "graph"].includes(s.series) ? s.series : pick(s.series)) : "",
    facet: s.facet ? (s.facet === "graph" ? "graph" : pick(s.facet)) : "" };
  if (sel.x && ![...xOwn, ...xVia].some(([v]) => v === sel.x)) xOwn.push([sel.x, typeof s.x === "string" ? nice(s.x) : "the chart's x"]);
  if (sel.y && ![...yOpts, ...viaEntries].some(([v]) => v === sel.y)) yOpts.push([sel.y, typeof s.y === "string" ? nice(s.y) : "the chart's y"]);
  A.filters = s.filters ? [...s.filters] : A.filters || [];
  const filterTargets = [...xOwn.filter(([v]) => !v.startsWith("e:")), ...xVia.filter(([v]) => !v.includes('"entries"'))];
  const others = manifest.filter((e) => e.id !== G.entry.id && e.path);
  const sugg = (A.suggestions.suggestions || []);
  const collapsed = !!(A.result && A.collapsed);
  const focused = document.activeElement && body.contains(document.activeElement) ? document.activeElement.id : "";
  body.innerHTML = `
    <section class="gx-an-suggest"><h3>Suggested charts</h3>${sugg.length ? `<div class="gx-an-chips">${sugg.map((x, i) =>
      `<button type="button" class="gx-pill" data-tone="neutral" data-sug="${i}" title="${esc(`${x.records} records with both values; ${x.panels} panel${x.panels === 1 ? "" : "s"} (units and contexts kept apart)`)}">${esc(x.title)} <span class="gx-pill-count">${x.records}</span></button>`).join("")}</div>`
      : `<p class="gx-muted">${esc(A.suggestions.error || "No chart to suggest: no records state an outcome and a varying condition together. Build one below.")}</p>`}</section>
    <div class="gx-an-collapsed"${collapsed ? "" : " hidden"}><span class="gx-muted">${esc(A.result?.res?.title || "")}</span>
      <button type="button" class="gx-btn gx-btn-tiny" id="an-edit" aria-expanded="false" aria-controls="an-form">Edit chart</button></div>
    <form class="gx-an-build" id="an-form"${collapsed ? " hidden" : ""}>
      <label>Records<select id="an-label">${labels.map((l) => option(l, l, l === A.label)).join("")}</select></label>
      <label>Y<select id="an-y"><optgroup label="The record's own">${yOpts.map(([v, t]) => option(v, t, v === sel.y)).join("")}</optgroup>${
        viaEntries.length ? `<optgroup label="Results of linked records">${viaEntries.map(([v, t]) => option(v, t, v === sel.y)).join("")}</optgroup>` : ""}</select></label>
      <label id="an-ywhich-l" hidden>Which result<select id="an-ywhich"></select></label>
      <label>X<select id="an-x"><optgroup label="The record's own">${xOwn.map(([v, t]) => option(v, t, v === sel.x)).join("")}</optgroup>${
        xVia.length ? `<optgroup label="Through its links">${xVia.map(([v, t]) => option(v, t, v === sel.x)).join("")}</optgroup>` : ""}</select></label>
      <label id="an-xwhich-l" hidden>Which result<select id="an-xwhich"></select></label>
      <label>Series<select id="an-series">${groups.map(([v, t]) => option(v, t, v === sel.series)).join("")}${option("product", "product (of a result entry)", sel.series === "product")}</select></label>
      <label>Facet<select id="an-facet">${groups.filter(([v]) => v !== "conditions").map(([v, t]) => option(v, t, v === sel.facet)).join("")}</select></label>
      <label>Mark<select id="an-mark">${["point", "line", "bar", "box"].map((m) => option(m, m, m === (s.mark || "point"))).join("")}</select></label>
      <label class="gx-check" title="By default proposals, predictions and superseded records are left out (observations only); tick to count every record, as an inventory"><span><input type="checkbox" id="an-all"${s.population === "all" ? " checked" : ""}> every record</span></label>
      <button type="submit" class="gx-btn gx-btn-primary">Plot</button>
      <fieldset class="gx-an-filters"><legend>Conditions (filters on the records or their links; numbers compared in their unit and context, never converted)</legend>
        <div class="gx-an-fchips" id="an-fchips">${A.filters.map((f, i) => `<span class="gx-an-fchip">${esc(filterLabel(f))}<button type="button" class="gx-icon-btn" data-unfilter="${i}" aria-label="Remove the filter ${esc(filterLabel(f))}">×</button></span>`).join("") || `<span class="gx-subtle">none</span>`}</div>
        <div class="gx-an-fadd"><label>Add a filter on<select id="an-ftarget">${option("", "choose…", true)}<optgroup label="The record's own">${
          filterTargets.filter(([v]) => !v.startsWith("v:")).map(([v, t]) => option(v, t, false)).join("")}</optgroup><optgroup label="Through its links">${
          filterTargets.filter(([v]) => v.startsWith("v:")).map(([v, t]) => option(v, t, false)).join("")}</optgroup></select></label><div id="an-fedit"></div></div>
      </fieldset>
      ${others.length ? `<fieldset class="gx-an-with"><legend>With other graphs (each read on its own, never merged)</legend>${others.map((e) =>
        `<label class="gx-check"><input type="checkbox" data-with="${esc(e.id)}"${A.with.has(e.id) ? " checked" : ""}> ${esc(trunc(e.title || e.id, 50))}</label>`).join("")}</fieldset>` : ""}
    </form>
    <div class="gx-an-out" id="an-out"></div>`;
  body.querySelectorAll("[data-with]").forEach((b) => (b.onchange = () => {
    if (b.checked) A.with.add(b.dataset.with); else A.with.delete(b.dataset.with);
    for (const k of ["y", "x"]) whichResult(k);      // the results present in the graphs now ticked
  }));
  body.querySelectorAll("[data-sug]").forEach((b) => (b.onclick = () => { const x = sugg[Number(b.dataset.sug)]; A.label = x.label; A.filters = []; plotGraph(x.spec); }));
  body.querySelectorAll("[data-unfilter]").forEach((b) => (b.onclick = () => { A.filters.splice(Number(b.dataset.unfilter), 1); A.spec = { ...currentSpec(), filters: [...A.filters] }; A.collapsed = false; renderAnalyze(); }));
  $("an-edit").onclick = () => { A.collapsed = false; $("an-form").hidden = false; body.querySelector(".gx-an-suggest").hidden = false;
    body.querySelector(".gx-an-collapsed").hidden = true; $("an-y").focus(); };
  $("an-label").onchange = () => { A.label = $("an-label").value; A.spec = null; A.filters = []; A.collapsed = false; renderAnalyze(); };
  $("an-ftarget").onchange = () => filterEditor($("an-ftarget").value, $("an-ftarget").selectedOptions[0]?.textContent || "");
  // a result list (a record's own or a linked record's) asks which of its descriptors to plot, the most informative first
  for (const k of ["y", "x"]) {
    $(`an-${k}`).addEventListener("change", () => whichResult(k));
    whichResult(k, s[k]);
  }
  $("an-form").onsubmit = (e) => {
    e.preventDefault();
    if (!$("an-y").value || !$("an-x").value) return;
    plotGraph(currentSpec());
  };
  if (A.result && A.result.kind === "graph") showResult(A.result.res, $("an-out"), { onPick: pickGraph, csv: () => graphCsv(A.result.spec, A.result.graphs) });
  const back = (focused && $(focused) && !$(focused).closest("[hidden]")) ? $(focused) : (collapsed ? $("an-edit") : null);
  if (back) back.focus();
}
// The chart the builder describes now: a result list's axis takes the descriptor chosen (all of them only when asked).
function currentSpec() {
  const spec = { ...specFrom({ label: $("an-label").value, x: $("an-x").value, y: $("an-y").value, series: $("an-series").value,
    facet: $("an-facet").value, mark: $("an-mark").value, filters: A.filters }), ...($("an-all").checked ? { population: "all" } : {}) };
  for (const k of ["x", "y"]) {
    const w = $(`an-${k}which`).value;              // a descriptor whole: its variable, product (null: it states none), unit
    const d = !$(`an-${k}which-l`).hidden && w !== "" && w !== "all" && (A.which[k] || [])[Number(w)];
    if (d && typeof spec[k] === "object") spec[k] = { ...spec[k], variable: d.variable ?? null, target: d.target ?? null, ...(d.unit ? { unit: d.unit } : {}) };
  }
  return spec;
}
const isEntries = (v) => v.startsWith("e:") || (v.startsWith("v:") && v.includes('"entries"'));
// The descriptors of the result list an axis names, from SCALE (scale_plot_data descriptors): each variable and product
// with its points and the spread of its values; the first that varies is chosen, "all, side by side" only on request.
async function whichResult(k, was = null) {
  const sel = $(`an-${k}`), box = $(`an-${k}which-l`), which = $(`an-${k}which`);
  A.which ||= {};
  A.whichRun ||= {};
  const run = A.whichRun[k] = (A.whichRun[k] || 0) + 1;
  A.which[k] = null;                               // nothing chosen while the list is read
  if (!sel || !isEntries(sel.value)) { box.hidden = true; return; }
  const v = sel.value, target = v.startsWith("e:") ? { entries: v.slice(2) } : JSON.parse(v.slice(2));
  const submit = $("an-form").querySelector("button[type=submit]");
  box.hidden = false;
  submit.disabled = true;                          // never plot a descriptor of another axis's list
  which.innerHTML = option("", "reading the results present…", true);
  try {
    const r = await plotCall({ descriptors: { label: $("an-label").value, target } }, A.with.size ? await plotGraphs() : null);
    if (sel.value !== v || run !== A.whichRun[k] || !which.isConnected) return;   // the axis or the builder changed meanwhile
    if (r.error) throw new Error(r.error);
    const ds = A.which[k] = r.descriptors || [];
    const text = (d) => `${[d.variable_name, d.target_name].filter(Boolean).join(", ") || "unnamed"}${d.unit ? ` (${d.unit})` : ""}: ${d.points} point${
      d.points === 1 ? "" : "s"}, ${d.distinct < 2 ? "one value" : `${d.distinct} values, ${d.min}–${d.max}`}`;
    const chosen = was && typeof was === "object" ? ds.findIndex((d) => (d.variable ?? null) === (was.variable ?? null)
      && (d.target ?? null) === (was.target ?? null) && (!was.unit || d.unit === was.unit)) : 0;
    const allChosen = was && typeof was === "object" && !("variable" in was) && !("target" in was) && ds.length > 1;
    which.innerHTML = ds.map((d, i) => option(String(i), text(d), !allChosen && i === Math.max(chosen, 0))).join("")
      + (ds.length > 1 ? option("all", `all ${ds.length}, side by side`, allChosen) : "");
    if (ds.length < 2) box.hidden = ds.length === 0;
  } catch (err) { which.innerHTML = option("all", `all (${err.message || err})`, true); A.which[k] = null; }
  if (run === A.whichRun[k]) submit.disabled = false;
}
function filterLabel(f) {
  const what = f.label || [...(f.via || []).map((h) => h.to), f.path].filter(Boolean).join(" ").replace(/_/g, " ");
  if (f.values) return `${what}: ${f.values.join(", ")}`;
  const u = f.unit ? ` ${f.unit}` : "";
  return "min" in f && "max" in f ? `${what} ${f.min}–${f.max}${u}` : `${what} ${"min" in f ? "≥" : "≤"} ${f.min ?? f.max}${u}`;
}
// A filter's editor: the values present (a category), or a range in one of the units in use (numbers), read by SCALE
// from the graph (scale_plot_data field).
async function filterEditor(value, text) {
  const box = $("an-fedit");
  if (!value) { box.innerHTML = ""; return; }
  // the filter's name as the chart's title will say it: "Electrolyte", "CatalystSample bet area", "temperature"
  const label = text.replace(/ \(category\)$/, "").replace(/\s*\([^)]*\)$/, "").replace(/[→←]\s*/g, "").replace(/:\s*the \w+ itself$/, "")
    .replace(/:\s*/g, " ").trim();
  const target = targetOf(value);
  box.innerHTML = `<span class="gx-subtle">Reading the values present…</span>`;
  try {
    const r = await plotCall({ field: { label: $("an-label").value, target } }, A.with.size ? await plotGraphs() : null);
    if (r.error) throw new Error(r.error);
    if (r.kind === "quantity" && r.units.length) {
      // each unit with how many of its values a filter can compare (the others state no convention, scale, ...)
      const gaps = (u) => Object.keys(u.not_comparable || {}).map((k) => k.split(":").pop().replace(/_/g, " "));
      box.innerHTML = `<label>Unit<select id="an-funit">${r.units.map((u) => option(u.unit || "", `${u.unit || "no unit"}: ${u.comparable ?? u.records} of ${u.records} records comparable, ${u.min}–${u.max}${
        gaps(u).length ? ` (the others state no ${gaps(u).join(", ")})` : ""}`, false)).join("")}</select></label>
        <label>On<select id="an-fctx"></select></label>
        <label>From<input type="number" step="any" id="an-fmin" placeholder="${esc(r.units[0].min)}"></label>
        <label>To<input type="number" step="any" id="an-fmax" placeholder="${esc(r.units[0].max)}"></label>
        <button type="button" class="gx-btn gx-btn-tiny" id="an-fok">Add filter</button>`;
      const ctxText = (c) => Object.entries(c.context).map(([k, v]) => `${k.replace(/_/g, " ")}: ${v}`).join(", ");
      const contexts = () => (r.units.find((u) => (u.unit || "") === $("an-funit").value) || {}).contexts || [];
      const fillCtx = () => {                       // one context: stated; several: the reader picks one, never all
        const cs = contexts();
        $("an-fctx").innerHTML = cs.length ? cs.map((c, i) => option(String(i), `${ctxText(c)} (${c.records})`, i === 0)).join("") : option("", "no context to state", true);
        $("an-fctx").disabled = cs.length < 2;
      };
      $("an-funit").onchange = fillCtx;
      fillCtx();
      $("an-fok").onclick = () => {
        const lo = $("an-fmin").value, hi = $("an-fmax").value;
        if (lo === "" && hi === "") return;
        const ctx = contexts()[Number($("an-fctx").value)];
        A.filters.push({ ...target, label, ...(lo !== "" ? { min: Number(lo) } : {}), ...(hi !== "" ? { max: Number(hi) } : {}), ...($("an-funit").value ? { unit: $("an-funit").value } : {}),
          ...(ctx ? { context: ctx.context } : {}) });
        A.spec = { ...currentSpec(), filters: [...A.filters] }; A.collapsed = false;
        renderAnalyze();
      };
    } else if (r.values.length) {
      box.innerHTML = `<div class="gx-an-fvalues" role="group" aria-label="Values to keep">${r.values.slice(0, 60).map((v, i) =>
        `<label class="gx-check"><input type="checkbox" data-fval="${i}"> ${esc(trunc(v.value, 60))} <span class="gx-subtle">${v.records}</span></label>`).join("")}</div>
        <button type="button" class="gx-btn gx-btn-tiny" id="an-fok">Add filter</button>`;
      $("an-fok").onclick = () => {
        const vals = [...box.querySelectorAll("[data-fval]:checked")].map((c) => r.values[Number(c.dataset.fval)].value);
        if (!vals.length) return;
        A.filters.push({ ...target, label, values: vals });
        A.spec = { ...currentSpec(), filters: [...A.filters] }; A.collapsed = false;
        renderAnalyze();
      };
    } else box.innerHTML = `<span class="gx-subtle">No values to filter on.</span>`;
  } catch (err) { box.innerHTML = `<span class="gx-card-warn">${esc(err.message || err)}</span>`; }
}
const pickGraph = (row) => {
  if (row.record && G.byId.has(row.record) && (!A.result?.aliased || String(row.id).startsWith(`${aliasOf(G.entry.id)}::`))) goTo(row.record);
  else if (row.record) status(`${row.record} is a record of another graph: open that graph to see it.`);
};
// A graph's alias in a call across graphs: its id as letters, digits, _ and -, starting with a letter.
const aliasOf = (id) => { const a = String(id).replace(/[^A-Za-z0-9_-]/g, "-").replace(/^[^A-Za-z]+/, ""); return (a || "graph").slice(0, 40); };
// The graphs to plot together: this one, and the others the reader ticked, each loaded into SCALE here once.
async function plotGraphs() {
  if (!A.with.size) return null;
  const list = [{ alias: aliasOf(G.entry.id), path: G.file }];
  for (const id of [...A.with].sort()) {
    const e = manifest.find((x) => x.id === id);
    if (!e) continue;
    if (!A.loaded.has(id)) {
      const r = await fetch(e.path);
      if (!r.ok) throw new Error(`${e.path}: HTTP ${r.status}`);
      await rpc({ op: "put", name: `${id}.json`, text: await r.text() });
      A.loaded.add(id);
    }
    list.push({ alias: aliasOf(id), path: `${id}.json` });
  }
  return list;
}
// plot_data on this graph, or across the graphs ticked (federation: no graph's records merged with another's)
async function plotCall(args, graphs) {
  return graphs ? rpc({ op: "call", tool: "plot_data", args: { ...args, graphs } }) : scale("plot_data", args);
}
async function graphCsv(spec, graphs) {
  const r = await plotCall({ spec, format: "csv" }, graphs);
  if (r.error) throw new Error(r.error);
  return r.csv;
}
async function plotGraph(spec) {
  const run = A.run;
  A.spec = spec;
  A.result = null;                                  // the builder shows this chart's choices; its result follows
  if (spec.label && spec.label !== A.label) A.label = spec.label;
  await renderAnalyze();
  const out = $("an-out");
  out.innerHTML = `<p class="gx-muted">Plotting… SCALE reads each value under its quantity contract.</p>`;
  try {
    const graphs = await plotGraphs();
    const res = await plotCall({ spec }, graphs);
    if (run !== A.run) return;
    if (res.error) throw new Error(res.error);
    A.result = { kind: "graph", res, spec, graphs, aliased: !!graphs };
    A.collapsed = true;                             // the builder folds away; Edit chart opens it again
    inStore("sessionStorage", (st) => st.setItem(`scale-analyze:${G.entry.id}`, JSON.stringify({ spec, with: [...A.with] })));
    await renderAnalyze();
  } catch (err) { out.innerHTML = `<p class="gx-card-warn">${esc(err.message || err)}</p>`; }
}
// A chart's result: what was plotted and left out, one chart per panel (each with its SVG and PNG), the data as CSV
// (with record ids, units and sources) and as JSON (the result itself: graphs, access, what was left out).
// What a chart is made of, in its caption: points, bounds and ranges; a histogram's values binned and not; a box's.
function caption(p) {
  const n = (k, w) => (k ? `${k} ${w}${k === 1 ? "" : "s"}` : "");
  if (p.histogram) return [`${p.histogram.values} values binned (${p.histogram.records_binned ?? "?"} records)`,
    p.histogram.not_binned ? `${p.histogram.not_binned} bounds or ranges not binned` : ""].filter(Boolean).join(", ");
  if (p.buckets) return `${p.counted ? p.counted.records : p.counts.points} records counted${p.counted?.in_more_than_one_x ? `, ${p.counted.in_more_than_one_x} under more than one x` : ""}`;
  if (p.boxes) return `${p.boxes.reduce((s, b) => s + b.n, 0)} values in boxes (quartiles by linear interpolation, whiskers min–max)${
    p.counts.bounds || p.counts.ranges ? `; ${p.counts.bounds} bounds and ${p.counts.ranges} ranges drawn apart` : ""}`;
  return [n(p.counts.points, "point"), n(p.counts.bounds, "bound"), n(p.counts.ranges, "range"), p.counts.cited ? `${p.counts.cited} cited` : ""].filter(Boolean).join(", ");
}
let resultSeq = 0;
// A bar of a count (or a histogram's bin): the records under it, each a link to its record (in its own graph only).
function listBucket(p, row, box, onPick) {
  const last = row.bin && p.histogram && p.histogram.bins.length && row.bin[1] === Math.max(...p.histogram.bins.map((b) => b.hi));
  const recs = row.bin ? p.points.filter((q) => ["value", "number"].includes(q.x.type) && q.x.value >= row.bin[0] && (q.x.value < row.bin[1] || (last && q.x.value === row.bin[1])))
    : p.points.filter((q) => String(q.x.value) === String(row.bucket) && (row.series == null || (q.series || "") === row.series));
  const at = row.bin ? `${row.bin[0]}–${row.bin[1]}` : row.bucket;
  let list = box.parentElement.querySelector(".gx-an-bucket");
  if (!list) { list = document.createElement("div"); list.className = "gx-an-bucket"; box.after(list); }
  list.innerHTML = `<p class="gx-subtle">${recs.length} record${recs.length === 1 ? "" : "s"} at ${esc(at)}${row.series ? ` (${esc(row.series)})` : ""}:</p><ul>${
    recs.slice(0, 200).map((q, k) => `<li><button type="button" class="gx-link-btn" data-rec="${k}">${esc(trunc(q.name || q.record, 90))}</button></li>`).join("")}</ul>`;
  list.querySelectorAll("[data-rec]").forEach((b) => (b.onclick = () => (onPick || pickGraph)(recs[Number(b.dataset.rec)])));
  list.querySelector("[data-rec]")?.focus();
}
async function showResult(res, el, { onPick = null, csv = null, dark = false, compact = false } = {}) {
  const c = res.counts || {}, left = res.left_out || {}, uid = ++resultSeq;
  const queryLeft = (res.graphs || []).flatMap((g) => Object.entries(g.query_left_out || {}).map(([k, n]) => [g.alias, k, n]));
  const charts = (res.panels || []).flatMap(splitFacets);
  const reasons = Object.entries(left.by_reason || {}).sort((a, b) => b[1] - a[1]);
  const digest = res.digest_check ? `<p class="gx-an-digest is-${esc(res.digest_check)}">${esc({ verified: "The file is the one the record names (its sha256 matches): the rows the graph cites are ringed.",
    mismatch: "The file is not the one the record names (its sha256 differs): no row is shown as cited.", not_recorded: "The record states no sha256: the file cannot be checked against it, and no row is shown as cited." }[res.digest_check])}</p>` : "";
  const warn = [...(res.graphs || []).filter((g) => g.status && !["answered", "no_matching_record"].includes(g.status))
      .map((g) => `${g.alias}: ${g.status}${g.error ? ` (${g.error})` : ""}`),
    ...(res.partial ? ["Partial: not every graph was read; an absence here is not an absence there."] : []),
    ...(res.graphs || []).filter((g) => g.data_status === "synthetic_example").map((g) => `${g.alias}: a synthetic example, not evidence about the world.`),
    ...(res.status && !["plotted", "no_points"].includes(res.status) ? [`The query's answer is ${res.status}.`] : []),
    ...(res.left_out?.not_a_number_rows ? Object.entries(res.left_out.not_a_number_rows).map(([col, rows]) => `${col}: text where numbers are, rows ${rows.join(", ")}`) : [])];
  el.innerHTML = `${digest}${warn.length ? `<div class="gx-an-warn">${warn.map((w) => `<p>${esc(w)}</p>`).join("")}</div>` : ""}
    <p class="gx-an-summary"><b>${esc(res.title || "")}</b> · ${c.points ?? 0} point${c.points === 1 ? "" : "s"} in ${c.panels ?? 0} panel${c.panels === 1 ? "" : "s"}${
      (left.total ?? c.left_out) ? ` · ${left.total ?? c.left_out} left out` : ""}${res.access && res.access.level && res.access.level !== "public" ? ` · access: ${esc(res.access.level)}` : ""}</p>
    ${reasons.length || queryLeft.length ? `<details class="gx-an-left"><summary>What was left out, and why</summary><ul>${reasons.map(([k, n]) => `<li>${esc(reasonText(k))}: ${n}</li>`).join("")}${
      queryLeft.map(([g, k, n]) => `<li>by the query${(res.graphs || []).length > 1 ? ` (${esc(g)})` : ""}: ${esc(reasonText(`row:${k}`).replace(/^row: /, ""))}: ${n}</li>`).join("")}${
      c.filtered_out ? `<li>not matching a category filter (kept out on purpose): ${c.filtered_out}</li>` : ""}</ul></details>` : ""}
    ${(res.panels || []).length && !compact ? `<p class="gx-an-key" aria-label="Key">● a value (its bar: the reported uncertainty) · △▽◁▷ a one-sided bound, pointing the way the value lies · ━ a range, end to end${
      (res.panels || []).some((p) => p.points.some((q) => (q.cited_by || []).length)) ? " · ◯ a row a record cites (dashed: named by a locator only)" : ""}</p>` : ""}
    ${(res.panels || []).length > 1 ? `<p class="gx-subtle">${res.panels.length} panels: their values differ in unit, comparison context or contract, so they never share an axis.</p>` : ""}
    ${charts.length > 2 ? `<div class="gx-an-pick"><label>Show <select id="an-pick-${uid}"><option value="all">all ${charts.length} panels, side by side</option>${
      charts.map((p, i) => `<option value="${i}">${esc(p.title)}</option>`).join("")}</select></label></div>` : ""}
    <div class="gx-an-grid${charts.length > 2 && !compact ? " is-multi" : ""}">
    ${charts.map((p, i) => `<figure class="gx-an-chart" data-fig="${i}"><figcaption>${esc(p.title)} <span class="gx-subtle">· ${caption(p)}</span>${
      p.x.comparability || p.y.comparability ? ` <span class="gx-an-badge" title="${esc(p.y.comparability || p.x.comparability)}">comparability unknown</span>` : ""}</figcaption>
      <div class="gx-an-vega" data-panel="${i}"></div>
      ${compact ? "" : `<div class="gx-an-dl"><button type="button" class="gx-btn gx-btn-tiny" data-svg="${i}">SVG</button><button type="button" class="gx-btn gx-btn-tiny" data-png="${i}">PNG</button></div>`}
      ${p.points.length && !(p.y.type === "count") ? `<details class="gx-an-table"><summary>Points as a table (${p.points.length})</summary><table><thead><tr><th>Record</th><th>${esc(p.y.label)}</th><th>${esc(p.x.label)}</th>${(p.series || []).length ? "<th>Series</th>" : ""}<th>Conditions</th></tr></thead><tbody>${
        p.points.slice(0, 300).map((q) => `<tr><td>${q.record ? `<button type="button" class="gx-link-btn" data-goto="${esc(q.record)}" data-pid="${esc(q.id)}">${esc(trunc(q.name || q.record, 60))}</button>` : esc(q.id)}</td><td>${esc(shownValue(q.y))}</td><td>${esc(shownValue(q.x))}</td>${(p.series || []).length ? `<td>${esc(q.series || "")}</td>` : ""}<td>${esc(Object.entries(q.conditions || {}).filter(([k]) => k !== "source").map(([k, v]) => `${k}: ${v}`).join("; "))}</td></tr>`).join("")}</tbody></table>${p.points.length > 300 ? `<p class="gx-subtle">The first 300 of ${p.points.length}; the CSV holds them all.</p>` : ""}</details>` : ""}
      ${p.y.type === "count" && (p.buckets || p.histogram) ? `<details class="gx-an-table"><summary>Counts as a table</summary><table><thead><tr><th>${esc(p.x.label)}</th>${
        (p.series || []).length ? "<th>Series</th>" : ""}<th>Records</th>${p.buckets ? "<th>Sources</th>" : ""}<th></th></tr></thead><tbody>${
        (p.buckets || []).map((b, j) => `<tr><td>${esc(b.x)}</td>${(p.series || []).length ? `<td>${esc(b.series || "")}</td>` : ""}<td>${b.records}</td><td>${b.sources}</td><td><button type="button" class="gx-link-btn" data-bucket="${i}:${j}">its records</button></td></tr>`).join("")}${
        p.histogram ? p.histogram.bins.filter((b) => b.records).map((b, j) => `<tr><td>${esc(b.lo)}–${esc(b.hi)}</td>${(p.series || []).length ? `<td>${esc(b.series || "")}</td>` : ""}<td>${b.records}</td><td><button type="button" class="gx-link-btn" data-bin="${i}:${b.lo}:${b.hi}">its records</button></td></tr>`).join("") : ""}</tbody></table></details>` : ""}</figure>`).join("")}
    </div>
    ${(res.limitations || []).length && !compact ? `<details class="gx-an-left"><summary>How to read these charts</summary><ul>${res.limitations.map((l) => `<li>${esc(l)}</li>`).join("")}<li>Filled circles are values (bars: error bars), open triangles one-sided bounds pointing the way the value lies, lines from one end to the other ranges.</li></ul></details>` : ""}
    <div class="gx-an-dl">${csv ? `<button type="button" class="gx-btn gx-btn-tiny" data-csv>Data (CSV)</button>` : ""}<button type="button" class="gx-btn gx-btn-tiny" data-json>Data (JSON)</button></div>`;
  const base = (res.title || "chart").replace(/[^A-Za-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 60) || "chart";
  el.querySelector("[data-json]").onclick = () => download(`${base}.json`, new Blob([JSON.stringify(res, null, 1)], { type: "application/json" }));
  if (csv) el.querySelector("[data-csv]").onclick = async () => {
    try { download(`${base}.csv`, new Blob([await csv()], { type: "text/csv" })); } catch (err) { status(err.message || String(err)); }
  };
  el.querySelectorAll("[data-goto]").forEach((b) => (b.onclick = () => (onPick || pickGraph)({ record: b.dataset.goto, id: b.dataset.pid })));
  el.querySelectorAll("[data-bucket]").forEach((b) => (b.onclick = () => {
    const [i, j] = b.dataset.bucket.split(":").map(Number), bk = charts[i].buckets[j];
    listBucket(charts[i], { bucket: bk.x, series: bk.series || null }, el.querySelector(`[data-panel="${i}"]`), onPick);
  }));
  el.querySelectorAll("[data-bin]").forEach((b) => (b.onclick = () => {
    const [i, lo, hi] = b.dataset.bin.split(":");
    listBucket(charts[Number(i)], { bin: [Number(lo), Number(hi)] }, el.querySelector(`[data-panel="${i}"]`), onPick);
  }));
  const picker = el.querySelector(`#an-pick-${uid}`);
  if (picker) picker.onchange = () => {
    const v = picker.value;
    el.querySelector(".gx-an-grid").classList.toggle("is-multi", v === "all");
    el.querySelectorAll("[data-fig]").forEach((f) => (f.hidden = v !== "all" && f.dataset.fig !== v));
    for (const view of views) if (view) view.resize().runAsync();
  };
  const views = [];
  for (const [i, p] of charts.entries()) {
    const box = el.querySelector(`[data-panel="${i}"]`);
    if (!box || !box.isConnected) return;            // another result replaced this one while it was drawn
    try {
      views[i] = await drawChart(box, p, { colors: chartColours(dark), height: compact || charts.length > 2 ? 190 : 240 }, onPick && ((row) => {
        if (row.bucket === undefined && row.bin === undefined) return onPick(row);
        listBucket(p, row, box, onPick);
      }));
    } catch (err) { box.innerHTML = `<p class="gx-card-warn">${esc(err.message || err)}</p>`; }
  }
  el.querySelectorAll("[data-svg]").forEach((b) => (b.onclick = async () => {
    const v = views[Number(b.dataset.svg)]; if (v) download(`${base}-${Number(b.dataset.svg) + 1}.svg`, new Blob([await v.toSVG()], { type: "image/svg+xml" }));
  }));
  el.querySelectorAll("[data-png]").forEach((b) => (b.onclick = async () => {
    const v = views[Number(b.dataset.png)]; if (v) { const url = await v.toImageURL("png", 2); const a = document.createElement("a"); a.href = url; a.download = `${base}-${Number(b.dataset.png) + 1}.png`; a.click(); }
  }));
}

// A linked file (a Dataset's or TimeSeries' own data), attached in the inspector: read here, its sha256 compared with the
// record's, plotted by its columns. It is kept in this tab's memory only and sent nowhere (not to the worker's disk,
// the service or a model).
function linkedFileSection(rec) {
  const f = A.files.get(rec.id), recorded = rec.props?.sha256;
  const state = f ? `<p class="gx-an-digest is-${esc(f.check)}">${esc(f.name)}: ${esc({ verified: "the file is the one this record names (sha256 matches)",
    mismatch: "the file is not the one this record names (its sha256 differs)", not_recorded: "this record states no sha256 to check it against" }[f.check])}</p>
    <button type="button" class="gx-btn gx-btn-tiny" id="act-plot-file">Plot its columns</button>` : "";
  return `<section class="gx-inspector-section"><h3>Linked file</h3>
    <p class="gx-subtle">${rec.props?.uri ? `Kept at ${/^https?:\/\//i.test(String(rec.props.uri)) ? `<a href="${esc(rec.props.uri)}" target="_blank" rel="noopener noreferrer">${esc(trunc(rec.props.uri, 60))}</a>`
      : `<code>${esc(trunc(rec.props.uri, 60))}</code>`}. ` : ""}${recorded ? "The record states its sha256. " : ""}Attach your copy (CSV) to plot it: it is read in this browser and sent nowhere.</p>
    <label class="gx-btn gx-btn-tiny gx-attach">Attach local file<input type="file" id="act-attach" accept=".csv,text/csv,text/plain" hidden></label>
    ${state}</section>`;
}
function wireLinkedFile(rec) {
  $("act-attach").onchange = async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    try {
      const buf = await file.arrayBuffer();
      const hex = await sha256Hex(buf);
      const text = new TextDecoder("utf-8").decode(buf);
      A.files.set(rec.id, { name: file.name, text, sha: hex, check: digestCheck(rec.props?.sha256, hex), recorded: rec.props?.sha256 || null,
        columns: csvHeader(text) });
      showDetails(rec);
      if (!$("analyze").hidden && A.from === rec.id) renderAnalyze();   // a chart of the file it replaced is gone
    } catch (err) { status(`The file could not be read: ${err.message || err}`); }
  };
  const plot = $("act-plot-file");
  if (plot) plot.onclick = () => { A.from = rec.id; A.result = null; openAnalyze(true); };
}
function renderFileBuilder(body, id) {
  const f = A.files.get(id), cols = f.columns, s = f.spec || {};
  const opts = (cur, none = false) => (none ? option("", "none", !cur) : "") + cols.map((c) => option(c, c, c === cur)).join("");
  body.innerHTML = `<p class="gx-muted">${esc(f.name)}, attached to <a href="#" data-id="${esc(id)}">${esc(name(G.byId.get(id)))}</a>: read in this browser, sent nowhere.</p>
    <form class="gx-an-build" id="an-file-form">
      <label>Y<select id="an-fy">${opts(s.y || cols[1])}</select></label>
      <label>X<select id="an-fx">${opts(s.x || cols[0])}</select></label>
      <label>Series<select id="an-fs">${opts(s.series, true)}</select></label>
      <label>Facet<select id="an-ff">${opts(s.facet, true)}</select></label>
      <label>Mark<select id="an-fm">${["point", "line", "bar"].map((m) => option(m, m, m === (s.mark || "point"))).join("")}</select></label>
      <button type="submit" class="gx-btn gx-btn-primary">Plot</button>
    </form><div class="gx-an-out" id="an-out"></div>`;
  wireIds(body);
  $("an-file-form").onsubmit = async (e) => {
    e.preventDefault();
    const spec = { x: $("an-fx").value, y: $("an-fy").value, mark: $("an-fm").value, title: `${$("an-fy").value} vs ${$("an-fx").value} (${f.name})`,
      ...($("an-fs").value ? { series: $("an-fs").value } : {}), ...($("an-ff").value ? { facet: $("an-ff").value } : {}) };
    f.spec = spec;
    const out = $("an-out"), run = A.run;
    out.innerHTML = `<p class="gx-muted">Reading the file…</p>`;
    try {
      const res = await rpc({ op: "table", args: { text: f.text, spec, path: G.loaded ? G.file : "", dataset: id, sha256: f.recorded, file_sha256: f.sha } });
      if (run !== A.run) return;
      if (res.error) throw new Error(res.error);
      showResult(res, out, { onPick: (row) => { if (row.citedBy) goTo(row.citedBy); else status(`Row ${row.row} of ${f.name}: no record of the graph cites it.`); }, csv: async () => res.csv });
    } catch (err) { out.innerHTML = `<p class="gx-card-warn">${esc(err.message || err)}</p>`; }
  };
}

// ------------------------------------------------------------------------------------------ example questions
// Up to five questions to try, shown under the empty question box so a reader sees what the graph answers well: the
// graph's own (graphs/<id>/questions.yaml, carried by the site build) first, then ones made from its records
// (questions.js), each naming records of this graph. A made question is offered only once its query plan, run here by
// SCALE on the graph (or on a bundle's document), returns rows; a bundle without its document gets none, since no model
// answers over it. A click asks it as if it were typed: the same route, the same model, plan and answer.
const madeQuestions = new WeakMap();          // per graph document: the made questions its plans verified
function examplesOf() {
  const B = G.base || G;
  if (B.failed || B.entry.notAnswered || (B.entry.windowed && bundle?.failed)) return [];   // SCALE does not answer it here: nothing to try
  return questionsFor(B.entry, madeQuestions.get(B.doc) || []);
}
async function verifyExamples(g) {
  if (!g.loaded || g.entry.noDocument || madeQuestions.has(g.doc)) return;
  madeQuestions.set(g.doc, []);                // verified once per document, the same each time
  const file = g.file;
  let verified;
  try {
    // a plan the worker fails on is that question's error (left out); SCALE out of memory is the graph's (thrown on)
    verified = await verifyQuestions(g.doc, (plan) => rpc({ op: "call", tool: "query", args: { plan, view: "summary", path: file } })
      .catch((err) => { if (outOfMemory(err.message)) throw err; return { error: err.message }; }));
  } catch (err) {                              // SCALE could not run the plans: none is offered, and the page says why
    const why = { reason: outOfMemory(err.message) ? "memory" : "", error: err.message || String(err) };
    if (g.entry.windowed && bundle?.loaded?.file === file) {
      bundle.failed = notAnsweredHere({ size: bundle.b.document?.size, ...why }, localScale(bundle));
      bundle.loaded = null;
    }
    g.failed = g.entry.windowed && bundle?.failed ? bundle.failed : notAnsweredHere({ what: "this graph", ...why }, localScale());
    g.loaded = false;
    if (G === g) { renderGraphs(); status(g.failed); }
    return;
  }
  madeQuestions.set(g.doc, verified);
  if (G === g && document.activeElement === $("search-input")) showExamples();
}
function showExamples() {
  const box = $("examples"), qs = G ? examplesOf() : [];
  if (!qs.length || $("search-input").value.trim() || box.dataset.closed) { box.hidden = true; return; }
  box.innerHTML = `<div class="gx-examples-head">Try a question this graph answers</div>` + qs.map((q, i) =>
    `<button type="button" class="gx-example" role="option" data-i="${i}">${esc(q.question)}${q.kind ? `<span class="gx-example-kind">${esc(q.kind)}</span>` : ""}</button>`).join("")
    + `<div class="gx-examples-note">Answered from what the sources of this graph report. For a fuller answer, narrow a question to one catalyst, condition or reaction, or ask it in parts.</div>`;
  box.querySelectorAll(".gx-example").forEach((b) => (b.onclick = () => {           // a click, Enter or Space asks it
    $("search-input").value = qs[Number(b.dataset.i)].question;
    box.hidden = true;
    $("search-input").focus({ preventScroll: true });
    $("search-form").requestSubmit();
  }));
  box.hidden = false;
}
function exampleKeys(e) {                     // arrows move through the questions, Escape closes them
  const box = $("examples"), opts = [...box.querySelectorAll(".gx-example")];
  if (box.hidden || !opts.length) return;
  const at = opts.indexOf(document.activeElement);
  if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    e.preventDefault();
    const next = e.key === "ArrowDown" ? (at + 1) % opts.length : at - 1;      // up from the first returns to the box
    (next < 0 ? $("search-input") : opts[next]).focus();
  } else if (e.key === "Escape") {
    box.hidden = true;
    box.dataset.closed = "1";                 // closed until the reader types or leaves the box
    $("search-input").focus();
  }
}
$("search-input").addEventListener("focus", showExamples);
$("search-input").addEventListener("input", () => { delete $("examples").dataset.closed; showExamples(); });
$("search-form").addEventListener("keydown", exampleKeys);
$("search-form").addEventListener("focusout", (e) => {          // hidden once focus leaves the question box and its list
  if (!$("search-form").contains(e.relatedTarget)) { $("examples").hidden = true; delete $("examples").dataset.closed; }
});
$("examples").addEventListener("mousedown", (e) => e.preventDefault());   // a click keeps the focus in the box

// ------------------------------------------------------------------------------------------ controls
$("search-form").onsubmit = (e) => {
  $("examples").hidden = true;
  e.preventDefault();
  const q = $("search-input").value.trim();
  if (!q || !G) return;
  // typed or offered, a question takes one route: the reader's own model over the graph SCALE holds here (a bundle's
  // document included), else the service over a graph opened whole, else the search; a bundle without its document is
  // searched and the card says why no model was asked
  if (G.entry.noDocument) search(q);
  else if (ownKey && G.loaded) askOwnKey(q);
  else if (SERVICE && token && !G.entry.windowed) ask(q); else search(q);
};
$("labels-btn").onclick = () => { S.linkLabels = linkLabelsShown() ? "off" : "on"; draw(); };
$("unhide-btn").onclick = () => { S.hidden.clear(); draw(); };
const menus = [[$("layout-btn"), $("layout-menu")], [$("export-btn"), $("export-menu")], [$("account-btn"), $("account-menu")], [$("ownkey-btn"), $("ownkey-menu")], [$("local-btn"), $("local-menu")]];
for (const [btn, box] of menus) btn.onclick = (e) => { e.stopPropagation(); for (const [, b] of menus) if (b !== box) b.hidden = true; box.hidden = !box.hidden; btn.setAttribute("aria-expanded", String(!box.hidden)); };
document.addEventListener("click", () => { for (const [, b] of menus) b.hidden = true; });
$("account-btn").onclick = (e) => {
  e.stopPropagation();
  for (const [, b] of menus) if (b !== $("account-menu")) b.hidden = true;
  if ($("account-menu").hidden) accountMenu();
  else { $("account-menu").hidden = true; $("account-btn").setAttribute("aria-expanded", "false"); }
};
$("account-menu").onclick = (e) => e.stopPropagation();
$("ownkey-btn").onclick = (e) => {
  e.stopPropagation();
  if ($("ownkey-menu").hidden) openOwnKeyMenu();
  else { $("ownkey-menu").hidden = true; $("ownkey-btn").setAttribute("aria-expanded", "false"); }
};
$("ownkey-menu").onclick = (e) => e.stopPropagation();
renderOwnKey();
// Local SCALE (localscale.js): the menu beside the key; a saved address is reconnected on load
const LOCAL_OFFER = "Too large for this browser? Run SCALE on your computer and connect to it (Local SCALE, at the top): it answers over the whole document.";
function renderLocal() {
  $("local-label").textContent = local.base ? `Local SCALE: ${local.base.replace(/^https?:\/\//, "")}` : "Local SCALE";
  $("local-btn").classList.toggle("gx-ownkey-btn-set", !!local.base);
}
const localEnv = { esc, changed: () => { renderLocal(); localChanged(); } };
$("local-btn").onclick = (e) => {
  e.stopPropagation();
  for (const [, b] of menus) if (b !== $("local-menu")) b.hidden = true;
  const box = $("local-menu");
  if (box.hidden) { localMenu(box, local, localEnv); box.hidden = false; $("local-btn").setAttribute("aria-expanded", "true"); $("local-url").focus(); }
  else { box.hidden = true; $("local-btn").setAttribute("aria-expanded", "false"); }
};
$("local-menu").onclick = (e) => e.stopPropagation();
// a saved address: connected to once before, so SCALE is set up here; it may still be starting (a login item), so the
// page keeps trying for two minutes
if (local.saved) local.wait(local.saved, { until: 2 * 60 * 1000 }).then((ok) => (ok ? localEnv.changed() : renderLocal()));
renderLocal();
$("layout-menu").querySelectorAll("[data-layout]").forEach((b) => (b.onclick = () => {
  S.layout = b.dataset.layout;
  $("layout-label").textContent = { force: "Force", hierarchical: "Hierarchical", radial: "Radial" }[S.layout];
  $("layout-menu").querySelectorAll("[data-layout]").forEach((x) => x.setAttribute("aria-checked", String(x === b)));
  applyLayout(S.layout);
}));
$("zoom-in").onclick = () => S.zoom && svg.transition().duration(200).call(S.zoom.scaleBy, 1.3);
$("zoom-out").onclick = () => S.zoom && svg.transition().duration(200).call(S.zoom.scaleBy, 1 / 1.3);
$("fit").onclick = () => fit();
$("locate").onclick = () => { const n = S.nodes.find((x) => x.id === S.selected); if (n) { S.viewMoved = true; svg.transition().duration(450).call(S.zoom.translateTo, n.x, n.y); } };
$("refresh").onclick = () => { if (!G) return; S.pos.clear(); S.nodes = []; draw(); };
function download(file, blob) { const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = file; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 2000); }
function svgText() {
  const clone = svg.node().cloneNode(true), cs = getComputedStyle(document.documentElement);
  clone.setAttribute("xmlns", "http://www.w3.org/2000/svg");
  clone.querySelectorAll(".gx-node circle").forEach((c) => { c.setAttribute("stroke", cs.getPropertyValue("--node-stroke")); c.setAttribute("stroke-width", "1.5"); });
  clone.querySelectorAll(".gx-node text").forEach((t) => { t.setAttribute("font-size", "11"); t.setAttribute("text-anchor", "middle"); t.setAttribute("fill", cs.getPropertyValue("--fg")); t.setAttribute("font-family", "Inter, sans-serif"); });
  clone.querySelectorAll("#links path").forEach((l) => { l.setAttribute("stroke-width", "1.6"); l.setAttribute("fill", "none"); });
  return new XMLSerializer().serializeToString(clone);
}
$("export-menu").querySelectorAll("[data-export]").forEach((b) => (b.onclick = () => {
  if (!G) return;
  const kind = b.dataset.export, csv = (rows) => rows.map((r) => r.map((v) => `"${String(v ?? "").replace(/"/g, '""')}"`).join(",")).join("\n");
  if (S.big && kind === "svg") { alert("This graph is drawn on a canvas: export it as PNG, or download the graph as JSON."); return; }
  if (S.big && kind === "png") {
    const from = $("gx-canvas"), c = document.createElement("canvas");
    c.width = from.width; c.height = from.height;
    const ctx = c.getContext("2d"); ctx.fillStyle = getComputedStyle(document.body).backgroundColor; ctx.fillRect(0, 0, c.width, c.height);
    ctx.drawImage(from, 0, 0);
    c.toBlob((blob) => download(`${G.entry.id}.png`, blob));
    return;
  }
  if (kind === "svg") download(`${G.entry.id}.svg`, new Blob([svgText()], { type: "image/svg+xml" }));
  if (kind === "nodes-csv") download(`${G.entry.id}-nodes.csv`, new Blob([csv([["id", "label", "name"], ...S.nodes.map((n) => [n.id, n.label, n.name])])], { type: "text/csv" }));
  if (kind === "edges-csv") download(`${G.entry.id}-relationships.csv`, new Blob([csv([["id", "type", "source", "target"], ...S.links.map((e) => [e.id, e.type, e.source.id ?? e.source, e.target.id ?? e.target])])], { type: "text/csv" }));
  if (kind === "graph") download(`${G.entry.id}.json`, new Blob([JSON.stringify(G.doc)], { type: "application/json" }));
  if (kind === "png") {
    const [W, H] = size(), img = new Image(), url = URL.createObjectURL(new Blob([svgText()], { type: "image/svg+xml" }));
    img.onload = () => {
      const c = document.createElement("canvas"); c.width = W * 2; c.height = H * 2;
      const ctx = c.getContext("2d"); ctx.fillStyle = getComputedStyle(document.body).backgroundColor; ctx.fillRect(0, 0, c.width, c.height);
      ctx.drawImage(img, 0, 0, c.width, c.height); URL.revokeObjectURL(url);
      c.toBlob((blob) => download(`${G.entry.id}.png`, blob));
    };
    img.src = url;
  }
}));
function panel(which, on) {
  $("grid").classList.toggle(`${which}-off`, !on);
  $(`${which}-show`).hidden = on;
  relayout();
}
// The canvas changed width: the graph re-centres once (not on every frame of a drag).
function relayout() {
  if (S.sim && !S.viewMoved) setTimeout(() => fit(), 50);
}
// The panels' widths are the reader's: a drag on a border (measured from the grid's edge), the arrow keys (Shift for
// bigger steps), double-click or Home for the default. Each is kept between its minimum and half the window, and
// remembered on this device.
function resizer(handle, prop, side, min, def) {
  const grid = $("grid"), key = `scale-explorer-${prop}`;
  const max = () => Math.max(min, Math.round(window.innerWidth * 0.5));
  let width = def;
  try { width = Number(localStorage.getItem(key)) || def; } catch { /* storage off */ }
  const paint = () => { const shown = Math.min(width, max()); grid.style.setProperty(`--${prop}`, `${shown}px`); handle.setAttribute("aria-valuenow", String(shown)); };
  const apply = (px) => { width = Math.round(Math.min(Math.max(px, min), max())); paint(); };
  const keep = () => { try { localStorage.setItem(key, String(width)); } catch { /* storage off */ } relayout(); };
  handle.setAttribute("aria-valuemin", String(min));
  apply(width);
  let dragging = false;
  handle.addEventListener("pointerdown", (e) => {
    dragging = true; handle.dataset.dragging = "true"; document.body.dataset.resizing = "true";
    try { handle.setPointerCapture(e.pointerId); } catch { /* unsupported */ }
    e.preventDefault();
  });
  handle.addEventListener("pointermove", (e) => {
    if (!dragging) return;
    const r = grid.getBoundingClientRect();
    apply(side === "left" ? e.clientX - r.left : r.right - e.clientX);
  });
  const end = (e) => {
    if (!dragging) return;
    dragging = false; delete handle.dataset.dragging; delete document.body.dataset.resizing;
    try { handle.releasePointerCapture(e.pointerId); } catch { /* released */ }
    keep();
  };
  handle.addEventListener("pointerup", end);
  handle.addEventListener("pointercancel", end);
  handle.addEventListener("dblclick", () => { apply(def); keep(); });
  handle.addEventListener("keydown", (e) => {
    const step = e.shiftKey ? 48 : 16, grow = side === "left" ? 1 : -1;
    let next = null;
    if (e.key === "ArrowLeft") next = width - step * grow;
    else if (e.key === "ArrowRight") next = width + step * grow;
    else if (e.key === "Home") next = def;
    if (next === null) return;
    e.preventDefault(); apply(next); keep();
  });
  window.addEventListener("resize", paint);                 // a narrower window shows less, the chosen width is kept
}
resizer($("rail-resizer"), "rail-w", "left", 200, 280);
resizer($("inspector-resizer"), "inspector-w", "right", 240, 300);
$("rail-collapse").onclick = () => panel("rail", false);
$("rail-show").onclick = () => panel("rail", true);
$("inspector-collapse").onclick = () => panel("inspector", false);
$("inspector-show").onclick = () => panel("inspector", true);
matchMedia("(prefers-color-scheme: dark)").addEventListener?.("change", (e) => { document.documentElement.dataset.theme = e.matches ? "dark" : "light"; });

// ------------------------------------------------------------------------------------------ Curate a source
// One dialog for any source (addsource.js): a table read by the built-in mappings and confirmed, a publication curated
// in this browser; the private graphs it makes, with their working copy and their download.
// Optional model help for a table's columns not read: the reader's own key, one call, only those headers and three
// sample values each, and only after the egress gate's approval for the graph's access levels.
async function modelHelp(columns, roles, doc) {
  if (!ownKey) throw new Error("set your API key first");
  const levels = closedLevels(doc), provider = ownProvider, name = providerName();
  const check = egressGate(levels, provider, name, egressApprovals);
  try { check(); } catch (err) {
    if (!confirm(`${err.message}\n\nSend ${columns.length} column headers and up to three sample values each to ${name} (${modelLabel()}) from this page?`)) throw err;
    egressApprove(levels, provider, egressApprovals);
  }
  const tool = { name: "suggest", description: "Say which role each column fills, or leave it out when none fits.",
    input_schema: { type: "object", properties: { bindings: { type: "object", additionalProperties: { type: "string" },
      description: "role -> the column's header, exactly as given" } }, required: ["bindings"] } };
  const r = await modelLoop({ system: "You match the columns of a laboratory's data table to the roles of a SCALE data mapping. Suggest a column for a role only when its header and values clearly fit; never guess. Call suggest once.",
    tools: [tool], first: JSON.stringify({ roles, columns }), stop: "suggest", run: async () => "", wrapUp: "Call suggest now.",
    stopNow: () => false, progress: () => {}, alive: () => true, gate: check });
  return r?.stopInput?.bindings || {};
}
const addUI = addSource({ $, esc, rpc, status, download,
  changed: () => { renderGraphs(); },
  showLab: async (l, view) => {
    if (new URLSearchParams(location.hash.slice(1)).get("g") !== l.id) history.pushState(null, "", `#g=${encodeURIComponent(l.id)}`);
    await openGraph(l.entry, l.text, l.doc);
    if (view === "analyze") openAnalyze(true);
  },
  curateFile: async (file, el, bound, supporting) => {
    if (curating) throw new Error("another curation is under way (the Curate dialog): add this paper again when it ends");
    $("curate-job").innerHTML = "";
    return curateCore(file, el, bound, supporting);
  },
  pdfPages: (f) => pdfPages(f),
  paperTitle: (f, lookup) => paperTitle(f, lookup),
  openGraphFile: (f) => openGraphFile(f),
  modelHelp: (cols, roles, doc) => modelHelp(cols, roles, doc),
  contribute: (entry) => contribute(entry),
  key: () => (ownKey ? `${providerName()} (${modelLabel()})` : ""),
  visibilityLabel: (e) => visibilityOf(e)[0],
  openKeyMenu: (edit) => setTimeout(() => openOwnKeyMenu(edit)),   // after the click that asked, which closes open menus
  modelNote: () => modelNote(),
  paper: () => paper,
});
$("add-open").onclick = () => addUI.open();

start().catch((err) => status(`Could not start: ${err.message}`));
