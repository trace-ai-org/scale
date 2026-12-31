// A paper's facts made in the reader's browser: factsworker.js runs SCALE's recorder and says which model calls are due;
// this module makes them through the page's own provider call, several at a time, and hands the answers back. The PDF
// goes to the worker of this page only. Nothing is stored and nothing is sent to SCALE.
const AT_ONCE = 4;                                        // calls under way together
const WAITS = [4, 15, 45];                                // seconds before a call the provider could not take is made again
const STEP = { tables: "Reading tables from the page image", names: "Listing the names used", facts: "Writing facts", layout: "Reading the tables", gaps: "Filling the gaps", thin: "Adding details left out",
  check: "Checking the facts against the text", missing: "Adding what the check found", fixes: "Correcting", reword: "Rewording copied phrases" };
const stepName = (label) => STEP[String(label).replace(/\d.*$/, "")] || "Working";
// Busy, or the network; an error inside a reply that began well (status 200) is the provider's too. A provider that was
// never reached is not waited for: that is said at once (`begun`: a call of this run was answered).
export const mayRetry = (e, begun = true) => e.status === 429 || e.status >= 500 || e.status === 200 || e instanceof TypeError || (!!e.unreachable && begun);

// Makes the calls, AT_ONCE together, each kept in `got` as it comes, so that a run that stops can go on without asking
// again. A refusal that asking again would not change (the key, the credit) ends it.
export async function answerAll(due, got, call, { stopped = () => false, done = () => {}, wait = null, begun = () => Object.keys(got).length > 0 } = {}) {
  const left = due.filter((q) => !(q.id in got));
  let failed = null;
  wait ||= async (s) => { for (let i = 0; i < s && !failed && !stopped(); i++) await new Promise((r) => setTimeout(r, 1000)); };   // Stop ends it
  const one = async () => {
    for (let q; !failed && !stopped() && (q = left.shift());) {
      for (let n = 0; ; n++) {
        try { got[q.id] = await call(q); done(); break; } catch (e) {
          if (!mayRetry(e, begun()) || n >= WAITS.length || stopped()) { failed ||= e; break; }
          await wait(WAITS[n]);
          if (failed || stopped()) break;
        }
      }
    }
  };
  await Promise.all(Array.from({ length: AT_ONCE }, one));
  if (failed) throw failed;
  if (stopped()) throw new Error("Stopped, as you asked.");
}

let worker = null, seq = 0;
const pending = new Map();
function drop(why) {                                       // the worker and the PDF in it, gone
  worker?.terminate();
  worker = null;
  for (const p of pending.values()) p.reject(new Error(why));
  pending.clear();
}
function rpc(msg, transfer = []) {
  if (!worker) {
    worker = new Worker("factsworker.js");
    worker.onmessage = ({ data: m }) => { const p = pending.get(m.id); pending.delete(m.id); if (p) m.ok ? p.resolve(m.result) : p.reject(new Error(m.error)); };
    worker.onerror = (e) => { e.preventDefault(); drop(`the fact step could not start in this browser (${e.message || "its files could not be loaded"})`); };
  }
  return new Promise((resolve, reject) => { const id = ++seq; pending.set(id, { resolve, reject }); worker.postMessage({ id, ...msg }, transfer); });
}

// One run: go() makes the record, or throws; when begun() it can be called again and goes on from the answers it has.
export function makeFacts({ file, name, doi, crossref, version, call, say }) {
  let due = null, got = {}, calls = 0, halt = false, live = null;
  const all = {};                                          // every answer of this run: a worker that died is begun again from them
  async function open() {
    const bytes = new Uint8Array(await file.arrayBuffer());
    const slug = name.replace(/\.pdf$/i, "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 60) || "source";
    const first = await rpc({ op: "start", bytes, name: `${slug}.pdf`, doi, crossref, version }, [bytes.buffer]);
    live = worker;
    return Object.keys(all).length ? rpc({ op: "step", answers: all }) : first;
  }
  drop("another paper was started");
  return {
    begun: () => !!due,
    stop: () => { halt = true; },
    async go() {
      halt = false;
      if (!due || worker !== live) {
        say("Preparing SCALE's reader in this browser (the first time, up to a minute)");
        due = await open();
      }
      while (due.ask) {
        const show = () => { const n = due.ask.filter((q) => q.id in got).length; if (!halt) say(`${stepName(due.ask[0].label)}: ${n} of ${due.ask.length} · ${calls} model calls so far`); };
        show();
        await answerAll(due.ask, got, call, { stopped: () => halt, begun: () => calls > 0, done: () => { calls += 1; show(); } });
        Object.assign(all, got);
        try { due = await rpc({ op: "step", answers: got }); } catch (e) {
          if (worker === live) drop(e.message);            // what failed in it (its memory, say) may have broken it: the next go() begins a new one
          throw e;
        }
        got = {};
      }
      const { record } = due;
      drop("done");
      return record;
    },
  };
}

export const recordFile = (rec, name) => `${String(rec.source?.slug || name.replace(/\.pdf$/i, "")).replace(/[^\w.-]+/g, "-")}.facts.json`;
const pagesOf = (f) => f.page ? [f.page] : [...new Set((f.sentences || []).map((s) => String(s).split(".")[0]))];
const SHOWN = 200;
// The record as the reader sees it: what it holds, what it does not, and its facts, to search and to download.
export function factsView(el, rec, { esc, save }) {
  const c = rec.counts, no = rec.not_captured, use = Object.values(rec.tokens || {});
  const sum = (k) => use.reduce((n, u) => n + (u[k] || 0), 0).toLocaleString();
  const tile = (n, label) => `<div><b>${Number(n).toLocaleString()}</b><span>${esc(label)}</span></div>`;
  const list = (title, items) => items.length ? `<details><summary>${esc(title)} (${items.length})</summary><ul>${items.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></details>` : "";
  const scans = no.pages_without_text || [], figs = (no.tables_and_figures || []).filter((x) => /figures were not read/.test(x)).map((x) => x.split(":")[0].replace(/^fig/, "Figure "));
  const others = (no.tables_and_figures || []).filter((x) => !/figures were not read/.test(x));
  const texts = rec.facts.map((f) => [f.subject, f.statement, f.value, f.unit, f.context].filter(Boolean).join(" ").toLowerCase());
  el.innerHTML = `<div class="gx-done-head"><span class="gx-done-mark">✓</span><div><b>Facts made</b><div class="gx-subtle">${esc(rec.title || "")}</div></div></div>
    <div class="gx-done-stats">${tile(c.facts, "facts")}${tile(c.numbers, "numbers in the text")}${tile(c.numbers_not_captured, "numbers not captured")}${tile(c.table_facts, "from tables")}</div>
    ${rec.failed_calls?.length ? `<p class="gx-card-warn">${rec.failed_calls.length} model ${rec.failed_calls.length === 1 ? "call" : "calls"} failed, so a part of the paper may be missing.</p>` : ""}
    ${figs.length || scans.length ? `<p class="gx-card-warn">Not read: ${esc([figs.length ? figs.join(", ") : "", scans.length ? `pages without a text layer (${scans.join(", ")})` : ""].filter(Boolean).join("; "))}. These facts do not replace the paper.</p>` : ""}
    ${no.supporting_files ? '<p class="gx-subtle">Its supporting files, if it has any, were not read.</p>' : ""}
    <label class="gx-facts-find">Find <input type="search" id="facts-find" placeholder="a sample, a property, a value"></label>
    <div class="gx-facts-list"><table><thead><tr><th>Page</th><th>About</th><th>Fact</th><th>Value</th><th>Conditions</th></tr></thead><tbody id="facts-rows"></tbody></table></div>
    <p class="gx-subtle" id="facts-shown"></p>
    ${list("Sentences no fact holds", (no.sentences || []).map((s) => `page ${s.split(".")[0]}, sentence ${s.split(".")[1]}`))}
    ${list("Numbers no fact holds", Object.entries(no.numbers || {}).map(([s, n]) => `page ${s.split(".")[0]}: ${n.join(", ")}`))}
    ${list("Tables not fully read", others)}
    <p class="gx-subtle">The record can hold every value of a table: if the paper is in copyright, keep the file as private as the paper.
      It used ${sum("calls")} model calls, ${sum("prompt")} input (${sum("cached")} from the cache) and ${sum("completion")} output tokens on your API account.</p>
    <div class="gx-done-next"><button type="button" class="gx-btn gx-btn-primary" id="facts-save">Download the facts</button></div>`;
  const $ = (id) => el.querySelector(`#${id}`);
  const draw = () => {
    const words = $("facts-find").value.toLowerCase().split(/\s+/).filter(Boolean);
    const hits = rec.facts.filter((_, i) => words.every((w) => texts[i].includes(w)));
    $("facts-rows").innerHTML = hits.slice(0, SHOWN).map((f) => `<tr><td>${esc(pagesOf(f).join(", "))}</td><td>${esc(f.subject)}</td><td>${esc(f.statement)}${f.cited ? " <small>(cited)</small>" : ""}${
      f.problem || String(f.check || "").startsWith("disputed") ? ` <small class="gx-err">(${esc(f.problem || f.check)})</small>` : ""}</td><td>${esc([f.value, f.unit].filter(Boolean).join(" "))}</td><td>${esc(f.context || "")}</td></tr>`).join("");
    $("facts-shown").textContent = hits.length > SHOWN ? `The first ${SHOWN} of ${hits.length.toLocaleString()} facts; the download holds them all.` : `${hits.length.toLocaleString()} facts`;
  };
  $("facts-find").oninput = draw;
  $("facts-find").onkeydown = (e) => { if (e.key === "Enter") e.preventDefault(); };   // Enter would close the dialog it is in
  $("facts-save").onclick = save;
  draw();
}
