// Questions to try on a graph, five at most: the graph's own (graphs/<id>/questions.yaml) first, then questions made
// from the records the graph holds. A made question names records of this graph (its most tested reaction, the
// driving force of those tests, the condition and outcome properties they carry values for, a catalyst, an
// electrolyte, a poison, a component) and carries the records that answer it (`records`) and the properties to show
// for them (`show`), so it is offered only when that set is not empty, and asking it shows those records even where the
// question box has no model to ask (a bundle drawn a window at a time, a page with no model). No template is offered
// on the mere presence of a label, no model is called, and the same graph always gives the same questions.
//
// It reads what the explorer holds: a scale-catal document (a value is a value object with its status) or a bundle's
// graph as site/bundle.js reads it (a quantity is a present value object, a value the export kept as text is
// `<property>_as_reported`, a gauge pressure is `pressure_gauge`, a list is read back from its JSON text).

export const MAX_QUESTIONS = 5;

const SHORT = 60;                       // a name longer than this reads badly inside a question

function nameOf(n) {
  const v = n?.props?.name;
  return typeof v === "string" && v.trim() && v.length <= SHORT ? v.trim() : "";
}

// The properties a test's conditions are stated in, by driving force, in the order they are asked about; then its
// outcomes. A question asks only about those the tests it names carry values for.
const CONDITIONS = {
  electro: ["electrode_potential", "current_density", "cell_voltage", "current"],
  photo: ["irradiance", "wavelength", "photon_flux"],
  plasma: ["discharge_power", "specific_energy_input", "applied_voltage"],
  electrothermo: ["temperature", "heating_power", "pressure", "space_velocity"],
  thermo: ["temperature", "pressure", "space_velocity", "flow_rate", "time_on_stream"],
};
const ALL_CONDITIONS = [...new Set(Object.values(CONDITIONS).flat())];
const OUTCOMES = ["faradaic_efficiency", "partial_current_density", "selectivity", "conversion", "yield", "production_rate",
  "space_time_yield", "apparent_quantum_yield", "quantum_yield", "energy_yield", "photocurrent_density"];
const FORCE = { thermo: "thermal", electrothermo: "electrothermal", electro: "electrochemical", photo: "photocatalytic", plasma: "plasma" };
const WORDS = {                         // how a property reads in a question
  electrode_potential: "electrode potentials", current_density: "current densities", cell_voltage: "cell voltages",
  current: "currents", irradiance: "irradiances", wavelength: "wavelengths", photon_flux: "photon fluxes",
  discharge_power: "discharge powers", specific_energy_input: "specific energy inputs", applied_voltage: "applied voltages",
  temperature: "temperatures", heating_power: "heating powers", pressure: "pressures", space_velocity: "space velocities",
  flow_rate: "flow rates", time_on_stream: "times on stream", faradaic_efficiency: "Faradaic efficiencies",
  partial_current_density: "partial current densities", selectivity: "selectivities", conversion: "conversions",
  yield: "yields", production_rate: "production rates", space_time_yield: "space-time yields",
  apparent_quantum_yield: "apparent quantum yields", quantum_yield: "quantum yields", energy_yield: "energy yields",
  photocurrent_density: "photocurrent densities",
};
// the names a bundle gives a value the scale-catal document keeps under one property
const ALIASES = { pressure: ["pressure", "pressure_gauge"], space_velocity: ["space_velocity", "space_velocity_h2", "space_velocity_exit_gas"] };

const present = (v) => !!v && typeof v === "object" && !Array.isArray(v) && v.status === "present"
  && (v.value != null || v.text_value != null || v.lower != null || v.upper != null);
// the value a record carries for a property, as reported: a value object, a list of them, or the bundle's text
function valueOf(props, prop) {
  for (const k of ALIASES[prop] || [prop]) {
    const v = props?.[k];
    if (present(v)) return v;
    if (Array.isArray(v) && v.some(present)) return v.filter(present);
    const text = props?.[`${k}_as_reported`];
    if (typeof text === "string" && text.trim()) return text.trim();
  }
  return null;
}
const has = (n, prop) => valueOf(n?.props, prop) != null;
function forcesOf(n) {
  let f = n?.props?.driving_forces;
  if (typeof f === "string") { try { f = JSON.parse(f); } catch { f = [f]; } }
  return Array.isArray(f) ? f.filter((x) => typeof x === "string") : [];
}

// The graph as the questions read it: each record, its links out and in, and each test's reaction and catalyst.
function graphOf(doc) {
  const nodes = doc?.nodes || [], links = doc?.links || [];
  const byId = new Map(nodes.map((n) => [n.id, n])), out = new Map(), inn = new Map();
  for (const e of links) {
    if (!byId.has(e.source) || !byId.has(e.target)) continue;
    (out.get(e.source) || out.set(e.source, []).get(e.source)).push(e);
    (inn.get(e.target) || inn.set(e.target, []).get(e.target)).push(e);
  }
  const targets = (id, type, label) => (out.get(id) || []).filter((e) => e.type === type).map((e) => byId.get(e.target))
    .filter((t) => !label || t.label === label);
  const sources = (id, type, label) => (inn.get(id) || []).filter((e) => e.type === type).map((e) => byId.get(e.source))
    .filter((s) => !label || s.label === label);
  // a test's catalyst: the Catalyst its sample is a formulation of, else the sample (or catalyst) it uses, by name
  const catalystOf = (t) => {
    for (const s of targets(t.id, "USES_CATALYST")) {
      const c = s.label === "Catalyst" ? s : targets(s.id, "HAS_FORMULATION", "Catalyst").find(nameOf);
      if (nameOf(c)) return c;
      if (nameOf(s)) return s;
    }
    return null;
  };
  const scaleIds = new Map(nodes.filter((n) => n.props?.scale_id).map((n) => [n.props.scale_id, n]));
  return { nodes, byId, out, inn, targets, sources, catalystOf, find: (id) => byId.get(id) || scaleIds.get(id) };
}

const byCount = (m) => [...m].sort((a, b) => b[1].length - a[1].length || a[0].localeCompare(b[0]));
const group = (items, key) => {
  const m = new Map();
  for (const x of items) { const k = key(x); if (k) (m.get(k) || m.set(k, []).get(k)).push(x); }
  return m;
};
const ids = (records) => [...new Set(records.map((r) => r.id))].sort();
// the property, of `props`, that the most of `tests` carry a value for (ties: the first listed), and those tests
function best(tests, props) {
  let top = null;
  for (const p of props) {
    const with_ = tests.filter((t) => has(t, p));
    if (with_.length && (!top || with_.length > top.tests.length)) top = { prop: p, tests: with_ };
  }
  return top;
}
const lower = (s) => (/^[A-Z][a-z]/.test(s) ? s[0].toLowerCase() + s.slice(1) : s);
const and = (words) => words.length < 2 ? words.join("") : `${words.slice(0, -1).join(", ")} and ${words.at(-1)}`;

export function makeQuestions(doc) {
  const g = graphOf(doc);
  if (!g.nodes.length) return [];
  const out = [];
  // names: the records' names the question is made from, each said in it as the graph names it
  const add = (question, kind, records, show = [], names = []) => {
    if (!records.length || out.some((q) => q.question === question)) return;
    out.push({ question, kind, made: true, records: ids(records), show, names });
  };

  // Tests: those of a named reaction that use a named catalyst and carry a value for a condition or an outcome.
  const tests = g.nodes.filter((n) => n.label === "CatalyticTest" && g.catalystOf(n)
    && [...ALL_CONDITIONS, ...OUTCOMES].some((p) => has(n, p)));
  const byReaction = byCount(group(tests, (t) => g.targets(t.id, "OF_REACTION", "Reaction").map(nameOf).find(Boolean)));
  const [rxName, rxTests] = byReaction[0] || [];
  if (rxName) {
    const rx = lower(rxName);
    const forces = byCount(group(rxTests.flatMap((t) => forcesOf(t).map((f) => ({ f }))), (x) => x.f)).map(([f]) => f);
    const conds = [...new Set([...forces.flatMap((f) => CONDITIONS[f] || []), ...(forces.length ? [] : ALL_CONDITIONS)])];
    const force = forces.length === 1 && FORCE[forces[0]] ? ` (${FORCE[forces[0]]} tests)` : "";
    // the condition most of them state, the outcome most of those state, and a second condition most of those state
    const c1 = best(rxTests, conds);
    const o = best(c1 ? c1.tests : rxTests, OUTCOMES);
    let sel = o ? o.tests : c1?.tests || [];
    const c2 = best(sel, conds.filter((p) => p !== c1?.prop));
    const asked = [c1?.prop, c2 && c2.tests.length * 2 >= sel.length ? c2.prop : null].filter(Boolean);
    if (asked.length > 1) sel = c2.tests;
    const at = asked.length ? `at what ${and(asked.map((p) => WORDS[p]))}` : "";
    if (sel.length) {
      const asks = [at, o ? `with what ${WORDS[o.prop]}` : ""].filter(Boolean);
      add(`Which catalysts were tested for ${rx}${force}, ${asks.length > 1 ? `${asks[0]}, and ${asks[1]}` : `and ${asks[0]}`}?`, "conditions and outcomes", sel,
      [...asked, ...(o ? [o.prop] : [])], [rxName]);
    }
    // one catalyst of them, the most tested, when they name more than one
    const lead = o || c1, cats = byCount(group(lead ? lead.tests : [], (t) => nameOf(g.catalystOf(t))));
    if (cats.length > 1) {
      const [cat, its] = cats[0];
      const cond = c1 && o ? best(its, [c1.prop]) : null;
      add(o ? `What ${WORDS[o.prop]} did ${cat} give for ${rx}${cond ? `, and at what ${WORDS[c1.prop]}` : ""}?`
        : `At what ${WORDS[c1.prop]} was ${cat} tested for ${rx}?`, "conditions and outcomes",
      cond ? cond.tests : its, [...(cond || !o ? [c1.prop] : []), ...(o ? [o.prop] : [])], [cat, rxName]);
    }
    // the electrolyte most of an electrochemical reaction's tests ran in
    if (o && forces.includes("electro")) {
      const els = byCount(group(o.tests, (t) => g.targets(t.id, "IN_ELECTROLYTE", "Electrolyte").map(nameOf).find(Boolean)));
      if (els.length) add(`Which catalysts were tested for ${rx} in ${els[0][0]}, and with what ${WORDS[o.prop]}?`, "conditions and outcomes", els[0][1], [o.prop], [rxName, els[0][0]]);
    }
    // has it been done: the component of the catalysts of the reaction's tests reported earliest, before the decade after
    const yearOf = (n) => Math.min(...g.targets(n.id, "REPORTED_IN", "Source").map((s) => Number.parseInt(s.props?.year, 10)).filter(Number.isFinite));
    const early = [];
    for (const t of rxTests) {
      const y = yearOf(t);
      if (!Number.isFinite(y)) continue;
      const c = g.catalystOf(t);
      for (const s of c.label === "Catalyst" ? g.targets(c.id, "HAS_COMPONENT", "ChemicalSpecies") : []) if (nameOf(s)) early.push({ id: t.id, part: nameOf(s), y });
    }
    const years = [...new Set(rxTests.map(yearOf).filter(Number.isFinite))];
    if (early.length && years.length > 1) {
      const parts = byCount(group(early, (x) => x.part));
      const [part, its] = parts[0], first = Math.min(...its.map((x) => x.y)), before = Math.floor(first / 10) * 10 + 10;
      if (before <= Math.max(...years)) add(`Was ${part} reported as a catalyst for ${rx} before ${before}?`, "has this been done",
        its.filter((x) => x.y < before).map((x) => g.byId.get(x.id)), [], [part, rxName]);
    }
  }

  // A poison: the species most often named as inhibiting a catalyst or a test, and those it inhibits.
  const inhibited = g.nodes.filter((n) => ["Catalyst", "CatalystSample", "CatalyticTest"].includes(n.label))
    .flatMap((n) => g.targets(n.id, "INHIBITED_BY").filter(nameOf).map((s) => ({ id: n.id, poison: nameOf(s) })));
  const poison = byCount(group(inhibited, (x) => x.poison))[0];
  if (poison) add(`What activity losses did the sources attribute to ${poison[0]}, and on which catalysts?`, "what failed and why",
    poison[1].map((x) => g.byId.get(x.id)), [], [poison[0]]);

  // A component: what the sources say it does (statements about it and about a catalyst that contains it), and how
  // the catalysts that contain it were prepared (the preparations of their samples).
  const holders = group(g.nodes.filter((n) => n.label === "Catalyst").flatMap((c) =>
    g.targets(c.id, "HAS_COMPONENT", "ChemicalSpecies").filter(nameOf).map((s) => ({ c, s }))), (x) => x.s.id);
  const said = [], made = [];
  for (const [sid, xs] of holders) {
    const part = nameOf(xs[0].s), cats = new Set(xs.map((x) => x.c.id));
    const statements = ["Claim", "Hypothesis"].flatMap((l) => g.sources(sid, "ABOUT", l))
      .filter((st) => g.targets(st.id, "ABOUT").some((t) => cats.has(t.id)));
    if (statements.length) said.push([part, statements]);
    const preps = [...cats].flatMap((c) => g.sources(c, "HAS_FORMULATION")).flatMap((s) => g.targets(s.id, "PREPARED_BY", "Preparation"))
      .filter((p) => p.props?.method || p.props?.steps || (p.props?.evidence || []).length);
    if (preps.length) made.push([part, preps]);
  }
  const roles = said.sort((a, b) => b[1].length - a[1].length || a[0].localeCompare(b[0]));
  if (roles[0]) add(`What do the sources say ${roles[0][0]} does in the catalysts that contain it?`, "authors' interpretations", roles[0][1], [], [roles[0][0]]);
  const preps = made.sort((a, b) => b[1].length - a[1].length || a[0].localeCompare(b[0]));
  const prep = preps.find(([p]) => p !== roles[0]?.[0]) || preps[0];
  if (prep) add(`How were the catalysts containing ${prep[0]} prepared?`, "preparation", prep[1], [], [prep[0]]);

  // A comparison: the catalyst compared most often, and those it was compared with.
  const compared = group(g.nodes.filter(nameOf).flatMap((n) => g.targets(n.id, "COMPARED_WITH").filter(nameOf)
    .flatMap((m) => [{ n, m }, { n: m, m: n }])), (x) => nameOf(x.n));
  const cmp = byCount(compared).find(([, xs]) => xs[0].n.label === "Catalyst");
  if (cmp) add(`Which catalysts were compared with ${cmp[0]}, and which performed better?`, "comparisons", cmp[1].map((x) => x.m), [], [cmp[0]]);

  // A characterization: the catalyst whose samples were characterized most, and what was found.
  const chars = group(g.nodes.filter((n) => n.label === "Characterization" && (n.props?.results || (n.props?.evidence || []).length))
    .flatMap((ch) => g.targets(ch.id, "CHARACTERIZES").flatMap((s) => (s.label === "Catalyst" ? [s] : g.targets(s.id, "HAS_FORMULATION", "Catalyst")))
      .filter(nameOf).map((c) => ({ ch, c: nameOf(c) }))), (x) => x.c);
  const ch = byCount(chars)[0];
  if (ch) add(`What did the characterizations of ${ch[0]} show?`, "characterization", ch[1].map((x) => x.ch), [], [ch[0]]);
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

// A value as the source reported it, for the records card: its reported text, else its value and unit; a list of
// values one by one, each with what it is of (its target's name).
function valueText(v, g) {
  if (typeof v === "string") return v;
  if (Array.isArray(v)) return v.map((x) => valueText(x, g)).join("; ");
  const t = v.target ? g.find(v.target) : null;
  const text = v.as_reported || (v.value != null ? `${v.value}${v.unit ? ` ${v.unit}` : ""}`
    : v.text_value != null ? String(v.text_value) : `${v.lower ?? ""}–${v.upper ?? ""}${v.unit ? ` ${v.unit}` : ""}`);
  return t ? `${text} (${nameOf(t) || t.props?.formula || t.id})` : text;
}

// The records a made question was built from, as rows for the explorer's card: each record's name, its catalyst and
// reaction for a test, the values of the properties the question asks about, and its first quote. The same rows in a
// graph opened whole and in a bundle's window, with no model.
export function answerRows(doc, q) {
  const g = graphOf(doc);
  return (q?.records || []).map((id) => g.byId.get(id)).filter(Boolean).map((n) => {
    const ev = (n.props?.evidence || []).find((e) => e.quote) || (n.props?.evidence || [])[0] || {};
    const values = (q.show || []).map((p) => [WORDS[p] ? p.replace(/_/g, " ") : p, valueOf(n.props, p)])
      .filter(([, v]) => v != null).map(([p, v]) => [p, valueText(v, g)]);
    return { id: n.id, label: n.label, name: n.props?.name || n.props?.title || n.id,
      ...(n.label === "CatalyticTest" ? { catalyst: g.catalystOf(n)?.props?.name || "",
        reaction: g.targets(n.id, "OF_REACTION", "Reaction").map(nameOf).find(Boolean) || "" } : {}),
      values, quote: ev.quote || "", locator: typeof ev.locator === "string" ? ev.locator : "" };
  });
}
