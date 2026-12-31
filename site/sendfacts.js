// The facts made from a paper (facts.js), left with the SCALE maintainers so that the source can be curated again when
// SCALE improves (service/source-mailbox). SCALE collects no original paper: neither the PDF nor its text is ever sent.
// Only when site/config.js names a mailbox that takes facts, and only when the reader presses the button that says so.
export const AGREED = "Send these facts to the SCALE maintainers, who keep them privately to curate this source again when SCALE improves. The paper itself is not sent.";

export async function takesFacts(url) {
  try { return !!url && (await (await fetch(url, { signal: AbortSignal.timeout(5000) })).json()).facts === true; } catch { return false; }   // no mailbox today
}

// What identifies the source, so that it is found in an index of the literature. crossref: Crossref's answer, as text.
export function aboutOf(rec, crossref = "", version = "") {
  let m = {};
  try { m = JSON.parse(crossref).message || {}; } catch { /* Crossref did not answer, or there is no DOI */ }
  const first = (x) => (Array.isArray(x) ? x[0] : x) || "";
  return { doi: String(rec.source?.doi || "").toLowerCase(), title: rec.title || first(m.title), slug: String(rec.source?.slug || "").slice(0, 100),
    year: m.issued?.["date-parts"]?.[0]?.[0] || "", venue: first(m["container-title"]), schema_version: version,
    authors: (m.author || []).map((a) => [a.given, a.family].filter(Boolean).join(" ") || a.name || "").filter(Boolean) };
}

// token: the reader's GitHub sign-in, which says whose the facts are and is kept nowhere
export async function sendFacts(url, rec, about, token) {
  const form = new FormData();
  form.set("record", JSON.stringify(rec));
  form.set("meta", JSON.stringify({ ...about, agreed: true, agreed_to: `${AGREED} (a button pressed)` }));
  const r = await fetch(`${url}/facts`, { method: "POST", body: form, headers: { Authorization: `Bearer ${token}` } });
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || `the mailbox answered ${r.status}`);
}

// The offer under a finished record. signIn: opens GitHub's window, so it is called in the click itself.
export async function offerToSend(el, rec, about, { esc, url, signIn }) {
  if (!(await takesFacts(url)) || !el.isConnected) return;
  const box = document.createElement("div");
  box.className = "gx-facts-send";
  box.innerHTML = `<p>${esc(AGREED)} Optional; ask for them to be deleted by an issue on
      <a href="https://github.com/trace-ai-org/scale/issues" target="_blank" rel="noopener">the repository</a>.</p>
    <button type="button" class="gx-btn gx-btn-tiny">Send the facts to SCALE</button> <span class="gx-subtle" role="status"></span>`;
  const button = box.querySelector("button"), said = box.querySelector("span");
  button.onclick = async () => {
    button.disabled = true;
    said.textContent = "Signing in with GitHub…";
    try {
      const { token, win } = await signIn();
      win?.close();
      said.textContent = "Sending…";
      await sendFacts(url, rec, about, token);
      said.textContent = "Sent. Thank you.";
    } catch (e) { said.textContent = `Not sent: ${e.message}`; button.disabled = false; }
  };
  el.append(box);
}
