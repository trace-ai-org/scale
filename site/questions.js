// Questions to try on a graph, five at most: the graph's own (graphs/<id>/questions.yaml) first, then questions made
// from what the graph holds (its most tested reaction, the species it names as poisons, its catalysts' commonest
// components, its preparations, comparisons, hypotheses and characterizations), so a graph with no list of its own,
// a private one or catal-commons as it grows, still offers some. Each template is used only when the graph holds the
// records that answer it; no model is called and the same graph always gives the same questions.

export const MAX_QUESTIONS = 5;

const SHORT = 60;                       // a name longer than this reads badly inside a question

function nameOf(n) {
  const v = n?.props?.name;
  return typeof v === "string" && v.trim() && v.length <= SHORT ? v.trim() : "";
}

// the names most linked, by links of `type` whose target has `label` (and whose source has `from`, when given)
function ranked(doc, byId, type, label, from) {
  const count = new Map();
  for (const e of doc.links) {
    if (e.type !== type) continue;
    const t = byId.get(e.target);
    if (!t || t.label !== label || (from && byId.get(e.source)?.label !== from)) continue;
    const name = nameOf(t);
    if (name) count.set(name, (count.get(name) || 0) + 1);
  }
  return [...count].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])).map(([name]) => name);
}

const lower = (s) => (/^[A-Z][a-z]/.test(s) ? s[0].toLowerCase() + s.slice(1) : s);

export function makeQuestions(doc) {
  const nodes = doc?.nodes || [], links = doc?.links || [];
  if (!nodes.length) return [];
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const labels = new Map();
  for (const n of nodes) labels.set(n.label, (labels.get(n.label) || 0) + 1);
  const has = (l) => (labels.get(l) || 0) > 0;
  const linked = (type) => links.some((e) => e.type === type);
  const g = { doc: { nodes, links }, byId };
  const reaction = ranked(g.doc, byId, "OF_REACTION", "Reaction")[0];
  const poison = ranked(g.doc, byId, "INHIBITED_BY", "ChemicalSpecies")[0];
  const parts = ranked(g.doc, byId, "HAS_COMPONENT", "ChemicalSpecies", "Catalyst");
  const years = nodes.filter((n) => n.label === "Source").map((n) => Number(n.props?.year)).filter(Number.isFinite).sort((a, b) => a - b);
  const out = [];
  const add = (question, kind) => { if (!out.some((q) => q.question === question)) out.push({ question, kind, made: true }); };
  if (reaction && has("CatalyticTest"))
    add(`Which catalysts were tested for ${lower(reaction)}, and at what temperatures and pressures?`, "conditions and outcomes");
  if (poison)
    add(`What activity losses did the sources attribute to ${poison}, and on which catalysts?`, "what failed and why");
  if (parts[0])
    add(`What do the sources say ${parts[0]} does in the catalysts that contain it?`, "authors' interpretations");
  if (has("Preparation"))
    add(parts[1] ? `How were the catalysts containing ${parts[1]} prepared?` : "How were the catalysts prepared, and under what conditions?", "preparation");
  if (reaction && parts[0] && years.length > 1) {
    const mid = Math.round(years[Math.floor(years.length / 2)] / 10) * 10;
    if (mid > years[0]) add(`Was ${parts[0]} reported as a catalyst for ${lower(reaction)} before ${mid}?`, "has this been done");
  }
  if (linked("COMPARED_WITH")) add("Which catalysts were compared with one another, and which performed better?", "comparisons");
  if (has("Hypothesis")) add("Which hypotheses do the sources put forward, and what evidence supports them?", "authors' interpretations");
  if (has("Characterization")) add("Which characterization methods were used on the catalysts, and what did they show?", "characterization");
  if (has("Claim")) add("What are the main findings the sources report?", "what a source reports");
  return out;
}

// the list the explorer offers: the graph's own questions first, then made ones, five at most
export function questionsFor(entry, doc) {
  const own = (entry?.questions || []).map((q) => ({ question: q.question, ...(q.kind ? { kind: q.kind } : {}) }));
  const list = own.slice(0, MAX_QUESTIONS);
  for (const q of makeQuestions(doc)) {
    if (list.length >= MAX_QUESTIONS) break;
    if (!list.some((x) => x.question === q.question)) list.push(q);
  }
  return list;
}
