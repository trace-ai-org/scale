// The mailbox for what a source is curated again from: where the graph explorer leaves the facts recorded from a paper
// (tools/factrecord.py: its record and the few pictures facts cannot stand for), or the PDF and page text of a paper its
// contributor agreed to have kept, until the maintainers' computer collects them (scaleweb/mailbox.py) and empties it.
// The explorer is a static page and that computer sits behind a university's network, so neither can reach the other;
// both reach this. Nothing here is public: a paper goes in with a GitHub sign-in and comes out only with the key.
//
// Bindings (README.md): BUCKET, a private R2 bucket; MAILBOX_KEY, a secret of 32 characters or more; ALLOWED_ORIGINS,
// the explorer's origins; ACCEPT, "open" (the default: only a paper Crossref records under a Creative Commons licence)
// or "any" (once the maintainers know they may receive the others).
const MAX_BYTES = 45 * 2 ** 20, MAX_WAITING = 50;
const MAX_RECORD = 8 * 2 ** 20, MAX_FIELD = 2000, MAX_PICTURES = 60, PICTURE = /^[A-Za-z0-9_-]{1,80}\.pdf$/;
const PARTS = { "paper.pdf": "application/pdf", "pages.txt": "text/plain; charset=utf-8", "meta.json": "application/json" };
const FIELDS = { doi: 300, title: 1000, year: 10, venue: 500, authors: 20000, source_id: 300, slug: 100, schema_version: 20, agreed_to: 1000 };
const allowed = (env) => (env.ALLOWED_ORIGINS || "").split(",").map((s) => s.trim().replace(/\/$/, "")).filter(Boolean);
const accepts = (env) => (env.ACCEPT === "any" ? "any" : "open");
const hex = (buf) => [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");
const sha256 = async (bytes) => hex(await crypto.subtle.digest("SHA-256", bytes));

async function hasKey(request, env) {              // compared by digest, so that the time taken says nothing of the key
  if (!env.MAILBOX_KEY || env.MAILBOX_KEY.length < 32) return false;
  const enc = new TextEncoder(), given = (request.headers.get("authorization") || "").replace(/^Bearer /, "");
  return (await sha256(enc.encode(given))) === (await sha256(enc.encode(env.MAILBOX_KEY)));
}

// The Creative Commons licence Crossref records for the DOI's published text, in force today; "" when there is none,
// null when Crossref could not say
export async function openLicence(doi, today = new Date().toISOString().slice(0, 10)) {
  const r = await fetch(`https://api.crossref.org/works/${encodeURIComponent(doi)}`, { headers: { Accept: "application/json", "User-Agent": "scale-source-mailbox" } });
  if (!r.ok) return r.status === 404 ? "" : null;
  const lics = (await r.json()).message?.license || [];
  const start = (l) => ((l.start?.["date-parts"] || [[]])[0] || []).map((n) => String(n).padStart(2, "0")).join("-");
  return lics.filter((l) => ["vor", "unspecified", undefined].includes(l["content-version"]) && start(l) <= today)
    .map((l) => String(l.URL || "")).find((u) => /creativecommons\.org\//i.test(u)) || "";
}

const isPdf = (bytes) => new TextDecoder("latin1").decode(bytes.slice(0, 1024)).indexOf("%PDF-") >= 0;

// The GitHub login of the request's token; "" when there is none
async function signedIn(request) {
  const token = (request.headers.get("authorization") || "").replace(/^Bearer /, "");
  const who = token ? await fetch("https://api.github.com/user", { headers: { Authorization: `Bearer ${token}`,
    Accept: "application/vnd.github+json", "User-Agent": "scale-source-mailbox" } }) : null;
  const login = who?.ok ? String((await who.json()).login || "").toLowerCase() : "";
  return /^[a-z0-9-]{1,39}$/.test(login) ? login : "";
}

function details(given) {                          // what identifies a source, and nothing else that was sent
  const meta = {};
  for (const [k, max] of Object.entries(FIELDS)) {
    const v = given[k];
    if (k === "authors") meta[k] = Array.isArray(v) ? v.filter((x) => typeof x === "string").map((x) => x.slice(0, 200)).slice(0, 500) : [];
    else if (typeof v === "string" || typeof v === "number") meta[k] = typeof v === "string" ? v.slice(0, max) : v;
  }
  return meta;
}

async function whole(env, prefix) {                // the names of what is there with its details, so wholly sent
  const names = [];
  let cursor;
  do {
    const page = await env.BUCKET.list({ prefix, cursor });
    names.push(...page.objects.filter((o) => o.key.endsWith("/meta.json")).map((o) => o.key.slice(0, -"/meta.json".length)));
    cursor = page.truncated ? page.cursor : undefined;
  } while (cursor);
  return names;
}
const tooMany = async (env, kind, login) => (await whole(env, `${kind}/${login}/`)).length >= MAX_WAITING;

async function receive(request, env) {
  if (Number(request.headers.get("content-length") || 0) > MAX_BYTES) return [413, "the paper is too large (45 MB at most)"];
  const login = await signedIn(request);
  if (!login) return [401, "sign in with GitHub first"];
  let form;
  try { form = await request.formData(); } catch { return [400, "not a paper"]; }
  const pdf = form.get("pdf"), text = form.get("text");
  let given;
  try { given = JSON.parse(form.get("meta")); } catch { return [400, "its details are not readable"]; }
  if (!given || typeof given !== "object" || typeof pdf === "string" || !pdf || typeof text !== "string") return [400, "a paper is its PDF, its page text and its details"];
  if (pdf.size + text.length > MAX_BYTES) return [413, "the paper is too large (45 MB at most)"];
  if (given.agreed !== true) return [403, "its contributor did not agree to a private copy"];
  const bytes = await pdf.arrayBuffer();
  if (!isPdf(bytes)) return [415, "not a PDF"];
  const meta = details(given), licence = meta.doi ? await openLicence(meta.doi) : "";
  if (accepts(env) === "open" && !licence) return [403, "only open access papers are kept for now"];
  const sha = await sha256(bytes), at = `papers/${login}/${sha}/`;
  if (await tooMany(env, "papers", login)) return [429, "too many of your papers are waiting to be collected; try again tomorrow"];
  await env.BUCKET.put(at + "paper.pdf", bytes);
  await env.BUCKET.put(at + "pages.txt", text);
  // last, so that a paper with its details is a whole one
  await env.BUCKET.put(at + "meta.json", JSON.stringify({ ...meta, licence: licence || "", pdf_sha256: sha, text_sha256: await sha256(new TextEncoder().encode(text)), github: login, agreed_at: new Date().toISOString() }));
  return [201, { kept: sha }];
}

// The facts recorded from a paper, of any licence: they are in the record's own words. The pictures beside them are the
// publisher's, so they are taken as a paper is: under an open licence, or when the maintainers may receive the others.
// A fact is a few words and a number: a text longer than that, wherever it stands in the record, is none
function bounded(record) {
  for (const todo = [record]; todo.length;) {
    const v = todo.pop();
    if (typeof v === "string" && v.length > MAX_FIELD && (v.length > 20 * MAX_FIELD || v.replace(/[^A-Za-z\u00aa-\uffff]+/g, "").length > MAX_FIELD)) return false;   // a list of numbers is no text
    if (v && typeof v === "object") for (const [k, x] of Object.entries(v)) { if (k.length > MAX_FIELD) return false; todo.push(x); }
  }
  return true;
}
const plainDoi = (d) => String(d || "").trim().toLowerCase().replace(/^(https?:\/\/(dx\.)?doi\.org\/|doi:)/, "");
async function receiveFacts(request, env) {
  if (Number(request.headers.get("content-length") || 0) > MAX_BYTES) return [413, "the facts are too large (45 MB at most)"];
  const login = await signedIn(request);
  if (!login) return [401, "sign in with GitHub first"];
  let form, given, record;
  try { form = await request.formData(); } catch { return [400, "not a fact record"]; }
  const text = form.get("record"), pictures = form.getAll("picture");
  try { given = JSON.parse(form.get("meta")); record = JSON.parse(text); } catch { return [400, "the record or its details are not readable"]; }
  if (!given || typeof given !== "object" || !/^scale-fact-record\//.test(record?.format || "") || !Array.isArray(record.facts) || !record.facts.length) return [400, "not a fact record"];
  if (given.agreed !== true) return [403, "its contributor did not agree to have the facts kept"];
  if (pictures.length > MAX_PICTURES || pictures.some((p) => typeof p === "string" || !PICTURE.test(p.name || ""))) return [400, "a picture of a record is a small PDF named in it"];
  const raw = new TextEncoder().encode(text);
  if (raw.length > MAX_RECORD) return [413, "the record is too large (8 MB at most)"];
  if (record.facts.some((f) => !f || typeof f !== "object" || Array.isArray(f)) || !bounded(record)) return [400, "not a fact record"];
  if (raw.length + pictures.reduce((n, p) => n + p.size, 0) > MAX_BYTES) return [413, "the facts are too large (45 MB at most)"];
  const listed = new Map((Array.isArray(record.figures?.kept) ? record.figures.kept : []).map((k) => [k?.file, k?.sha256]));
  const meta = details(given), own = plainDoi(record.source?.doi);
  if (own && plainDoi(meta.doi) !== own) return [400, "the record is of another DOI than its details give"];
  const licence = meta.doi ? await openLicence(meta.doi) : "", take = accepts(env) === "any" || !!licence;
  if (licence === null && pictures.length && !take) return [503, "Crossref did not say whether the paper is open access; try again in a while"];
  const files = {};
  for (const p of take ? pictures : []) {
    const bytes = await p.arrayBuffer(), sha = await sha256(bytes);
    if (!isPdf(bytes) || listed.get(p.name) !== sha) return [400, "a picture is not the one its record lists"];
    files[p.name] = bytes;
  }
  if (await tooMany(env, "facts", login)) return [429, "too many of your records are waiting to be collected; try again tomorrow"];
  const sha = await sha256(raw), at = `facts/${login}/${sha}/`, names = Object.keys(files);
  await env.BUCKET.put(at + "record.json", text);
  for (const n of names) await env.BUCKET.put(at + n, files[n]);
  await env.BUCKET.put(at + "meta.json", JSON.stringify({ ...meta, licence: licence || "", licence_checked: licence !== null, record_sha256: sha, pictures: names, github: login, agreed_at: new Date().toISOString() }));
  return [201, { kept: sha, pictures: names.length, not_taken: pictures.length - names.length }];
}

async function collect(request, env, path) {
  if (!(await hasKey(request, env))) return new Response("no", { status: 401 });
  const kind = path.split("/")[1];
  if (path === `/${kind}` && request.method === "GET") return Response.json({ [kind]: (await whole(env, `${kind}/`)).map((k) => k.slice(kind.length + 1)) });
  const m = path.match(/^\/(?:papers|facts)\/([a-z0-9-]{1,39}\/[0-9a-f]{64})(?:\/([A-Za-z0-9_-]{1,80}\.(?:pdf|txt|json)))?$/);
  if (!m) return new Response("not found", { status: 404 });
  const at = `${kind}/${m[1]}/`;
  if (request.method === "DELETE" && !m[2]) {
    let gone = [];
    do {
      const page = await env.BUCKET.list({ prefix: at });
      gone = page.objects.map((o) => o.key);
      if (gone.length) await env.BUCKET.delete(gone);
    } while (gone.length);
    return new Response(null, { status: 204 });
  }
  const o = request.method === "GET" && m[2] ? await env.BUCKET.get(at + m[2]) : null;
  return o ? new Response(o.body, { headers: { "Content-Type": PARTS[m[2]] || (m[2].endsWith(".pdf") ? "application/pdf" : "application/json"), "Cache-Control": "no-store" } }) : new Response("not found", { status: 404 });
}

export default {
  async fetch(request, env) {
    const path = new URL(request.url).pathname, origin = request.headers.get("origin") || "";
    const cors = allowed(env).includes(origin) ? { "Access-Control-Allow-Origin": origin, Vary: "Origin",
      "Access-Control-Allow-Methods": "GET, POST", "Access-Control-Allow-Headers": "authorization", "Access-Control-Max-Age": "600" } : null;
    if (request.method === "OPTIONS") return new Response(null, { status: cors ? 204 : 403, headers: cors || {} });
    if (path === "/" && request.method === "GET") return Response.json({ accepts: accepts(env), facts: true }, { headers: cors || {} });
    if ((path === "/papers" || path === "/facts") && request.method === "POST") {
      if (!cors) return new Response("not from here", { status: 403 });
      let status, out;
      try { [status, out] = await (path === "/facts" ? receiveFacts : receive)(request, env); } catch { [status, out] = [502, "the mailbox could not take it"]; }
      return Response.json(typeof out === "string" ? { error: out } : out, { status, headers: cors });
    }
    return /^\/(papers|facts)(\/|$)/.test(path) ? collect(request, env, path) : new Response("not found", { status: 404 });
  },
};
