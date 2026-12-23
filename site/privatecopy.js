// A private copy of a contributed paper, for curating it again when SCALE improves (service/source-mailbox). Only when
// site/config.js names a mailbox: Contribute then shows a box, ticked, that lets the maintainers keep the paper's PDF and
// page text; the reader unticks it to keep the paper to themselves. The contribution is the same either way. The PDF is the one curated in this tab, or one the
// reader chooses; the page keeps no copy of its own.
const letters = (s) => String(s || "").toLowerCase().replace(/[^a-z0-9]+/g, "");
export const AGREED = "Keep a private copy (the PDF, its text and that of its supporting files) with the SCALE maintainers, so that it can be curated again when SCALE improves. It is never published.";

// The Creative Commons licence in a Crossref record (its answer, as text), for the published text and in force
export function openLicence(record, today = new Date().toISOString().slice(0, 10)) {
  let m;
  try { m = JSON.parse(record).message; } catch { return ""; }
  const start = (l) => ((l.start?.["date-parts"] || [[]])[0] || []).map((n) => String(n).padStart(2, "0")).join("-");
  return (m?.license || []).filter((l) => ["vor", "unspecified", undefined].includes(l["content-version"]) && start(l) <= today)
    .map((l) => String(l.URL || "")).find((u) => /creativecommons\.org\//i.test(u)) || "";
}
// The papers of a graph: what identifies each, so that it is found in an index of the literature, and whether it is open
export function papersOf(doc, registry = {}) {
  return (doc.nodes || []).filter((n) => n.label === "Source" && !["dataset", "database"].includes(n.props?.kind)).map((n) => {
    const p = n.props || {}, doi = String(p.doi || p.identifiers?.doi || "").toLowerCase(), record = registry[doi];
    let m = {};
    try { m = JSON.parse(record).message || {}; } catch { /* Crossref did not answer: the record's own details */ }
    return { source_id: n.id, slug: n.id.split("/").pop().slice(0, 100), doi, title: p.title || p.name || "", year: p.year || "", venue: p.venue || "",
      authors: (m.author || []).map((a) => [a.given, a.family].filter(Boolean).join(" ") || a.name || "").filter(Boolean),
      sha256: p.text_sha256 || "", open: !!openLicence(record) };
  });
}
// Whether a PDF is this paper: the file that was curated, or one whose first pages print its DOI or its title
export function isPaper(p, sha, text) {
  if (p.sha256 && p.sha256 === sha) return true;
  const head = String(text || "").split("[page 4]")[0], low = head.toLowerCase();
  if (p.doi && low.split(p.doi).slice(1).some((after) => !/^[a-z0-9]/.test(after))) return true;
  return letters(p.title).length >= 20 && letters(head).includes(letters(p.title));
}

// Supporting files' pages, headed as the curation reads them (skills/curate-corpus/scripts/si_pages.py)
export function supportingText(files) {
  let n = 0;
  return files.flatMap((s) => s.pages.map((p) => `[page S${++n}]\nSupporting information file: ${s.name}\n${p.trimEnd()}\n`)).join("\n");
}

export function privateCopies(env) {               // env: {$, esc, url, pdfText, sha256}
  const { $, esc } = env, held = new Map();        // sha256 -> the PDF curated in this tab
  const extras = new Map();                        // that PDF -> the pages of its supporting files, as they were read
  let chosen = [];
  async function ask(doc, registry, schema, go) {
    chosen = [];
    let accepts = "";
    try { accepts = (await (await fetch(env.url, { signal: AbortSignal.timeout(5000) })).json()).accepts; } catch { /* no mailbox today */ }
    const papers = accepts ? papersOf(doc, registry).filter((p) => p.open || accepts === "any") : [];
    if (!papers.length) return false;              // nothing it may keep: the contribution goes on without a question
    const files = papers.map((p) => held.get(p.sha256) || null);
    const draw = () => {
      $("keep-list").innerHTML = papers.map((p, i) => `<li><span>${esc(p.title)}</span>${files[i]
        ? `<small title="${esc(files[i].name)}">PDF ready: ${esc(files[i].name)}</small>`
        : `<label class="gx-btn gx-btn-tiny">Choose its PDF<input type="file" accept=".pdf,application/pdf" data-paper="${i}" hidden></label>`}</li>`).join("");
      $("keep-list").querySelectorAll("input").forEach((el) => (el.onchange = () => pick(Number(el.dataset.paper), el.files[0])));
      $("keep-list").hidden = !$("keep-agree").checked;
      const missing = $("keep-agree").checked ? files.filter((f) => !f).length : 0;    // never holds the contribution up
      $("keep-missing").textContent = !missing ? "" : files.length === 1 ? "Without its PDF, no copy is sent." : `${missing} of ${files.length} have no PDF: no copy of those is sent.`;
    };
    const pick = async (i, f) => {
      if (!f) return;
      $("keep-note").textContent = `Reading ${f.name}…`;
      try {
        if (!isPaper(papers[i], await env.sha256(f), (await env.pdfText(f)).text)) throw new Error(`${f.name} does not look like this paper: its first pages print neither its DOI nor its title`);
        files[i] = f;
        $("keep-note").textContent = "";
      } catch (e) { $("keep-note").textContent = e.message; }
      draw();
    };
    $("keep-agree").checked = true;                 // on unless the reader unticks it; what was shown is recorded (agreed_to)
    $("keep-agree").onchange = draw;
    $("keep-text").textContent = AGREED;
    $("keep-note").textContent = "";
    draw();
    $("keep-go").onclick = () => {                 // in the click, so that the sign-in window opens
      if ($("keep-agree").checked) chosen = papers.map((p, i) => ({ p: { ...p, schema_version: schema }, f: files[i] })).filter((x) => x.f);
      $("keep-dialog").close();
      go();
    };
    $("keep-dialog").showModal();
    return true;
  }
  // after the contribution is on its way: the papers agreed to, one at a time; says what was sent
  async function send(token) {
    const list = chosen;
    chosen = [];
    let sent = 0, why = "";
    for (const { p, f } of list) {
      try {
        const { sha256: _, open: __, ...about } = p, form = new FormData();
        form.set("pdf", f, "paper.pdf");
        const own = (await env.pdfText(f)).text, more = extras.get(f) || [];
        form.set("text", more.length ? `${own.trimEnd()}\n\n${supportingText(more)}` : own);
        form.set("meta", JSON.stringify({ ...about, agreed: true, agreed_to: `${AGREED} (a box ticked by default, left ticked)` }));
        const r = await fetch(`${env.url}/papers`, { method: "POST", body: form, headers: { Authorization: `Bearer ${token}` } });
        if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || `it answered ${r.status}`);
        sent++;
      } catch (e) { why = e.message; }
    }
    return !list.length ? "" : sent === list.length ? ` The private ${sent === 1 ? "copy was" : "copies were"} sent.`
      : ` ${list.length - sent} private ${list.length - sent === 1 ? "copy was" : "copies were"} not sent (${why}); your contribution is not affected.`;
  }
  return { hold: async (f, supporting = []) => { extras.set(f, supporting); const s = await env.sha256(f); if (s) held.set(s, f); }, ask, send };
}
