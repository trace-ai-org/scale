// Questions to try on a graph, five at most: the graph's own (graphs/<id>/questions.yaml) first, then questions made
// from the records the graph holds. A made question names records of this graph (its most tested reaction, the
// driving force of those tests, the condition and outcome properties they carry values for, a catalyst, an
// electrolyte, a poison, a component) and carries a graph query plan (`plan`, the plan language of
// tools/pgraph_query.py and docs/querying.md) that finds the records answering it. The explorer runs that plan in the
// page before it offers the question and offers it only when the plan returns rows (verifyQuestions); the plan only
// verifies the question, it is not its answer: asked, the question goes the way a typed one goes (the model writes its
// own plan, runs it and answers from the rows). No template is offered on the mere presence of a label, no model is
// called, and the same graph always gives the same questions.
//
// It reads what the explorer holds: a scale-catal document (a value is a value object with its status) or a bundle's
// window as site/bundle.js reads it (a quantity is a present value object, a value the export kept as text is
// `<property>_as_reported`, a gauge pressure is `pressure_gauge`, a list is read back from its JSON text). The plan
// names properties and records as the scale-catal document does, the document it runs on (a bundle's own document).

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
// whether a record carries a value for a property: a value object, a list of them, or the bundle's text
function has(n, prop) {
  for (const k of ALIASES[prop] || [prop]) {
    const v = n?.props?.[k], text = n?.props?.[`${k}_as_reported`];
    if (present(v) || (Array.isArray(v) && v.some(present)) || (typeof text === "string" && text.trim())) return true;
  }
  return false;
}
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
  // a test's catalyst, named: the Catalyst its sample is a formulation of (via "sample"), else the record it uses
  // (via "direct"), so that a plan follows the same links
  const catalystOf = (t) => {
    for (const s of targets(t.id, "USES_CATALYST")) {
      const c = s.label === "CatalystSample" ? targets(s.id, "HAS_FORMULATION", "Catalyst").find(nameOf) : null;
      if (c) return { rec: c, via: "sample" };
      if (nameOf(s)) return { rec: s, via: "direct" };
    }
    return null;
  };
  return { nodes, targets, sources, catalystOf };
}

const byCount = (m) => [...m].sort((a, b) => b[1].length - a[1].length || a[0].localeCompare(b[0]));
const group = (items, key) => {
  const m = new Map();
  for (const x of items) { const k = key(x); if (k) (m.get(k) || m.set(k, []).get(k)).push(x); }
  return m;
};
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

// plan pieces: a record by name, the steps from a test to its reaction and to its catalyst
const named = (value) => ({ where: [{ prop: "name", op: "eq", value }] });
const exists = (props) => props.map((prop) => ({ prop, op: "exists" }));
const reactionStep = (rx) => ({ from: "test", edge: "OF_REACTION", to: "Reaction", as: "reaction", ...named(rx) });
function catalystSteps(c, name) {
  const where = name ? named(name) : {};
  return c?.via === "sample"
    ? [{ from: "test", edge: "USES_CATALYST", to: "CatalystSample", as: "sample" },
      { from: "sample", edge: "HAS_FORMULATION", to: "Catalyst", as: "catalyst", ...where }]
    : [{ from: "test", edge: "USES_CATALYST", ...(c ? { to: c.rec.label } : {}), as: "catalyst", ...where }];
}
const testPlan = (props, steps) => ({ match: { label: "CatalyticTest", as: "test", where: exists(props) }, steps,
  return: ["test.name", "catalyst.name", ...props.map((p) => `test.${p}`)], limit: 50 });

export function makeQuestions(doc) {
  const g = graphOf(doc);
  if (!g.nodes.length) return [];
  const out = [];
  // names: the records' names the question is made from, each said in it as the graph names it; plan: the query that
  // verifies it
  const add = (question, kind, plan, names) => {
    if (!out.some((q) => q.question === question)) out.push({ question, kind, made: true, names, plan });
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
    const sel = o ? o.tests : c1?.tests || [];
    const c2 = best(sel, conds.filter((p) => p !== c1?.prop));
    const asked = [c1?.prop, c2 && c2.tests.length * 2 >= sel.length ? c2.prop : null].filter(Boolean);
    const at = asked.length ? `at what ${and(asked.map((p) => WORDS[p]))}` : "";
    if (sel.length) {
      const asks = [at, o ? `with what ${WORDS[o.prop]}` : ""].filter(Boolean);
      add(`Which catalysts were tested for ${rx}${force}, ${asks.length > 1 ? `${asks[0]}, and ${asks[1]}` : `and ${asks[0]}`}?`,
        "conditions and outcomes", testPlan([...asked, ...(o ? [o.prop] : [])], [reactionStep(rxName), ...catalystSteps(null)]), [rxName]);
    }
    // one catalyst of them, the most tested, when they name more than one
    const lead = o || c1, cats = byCount(group(lead ? lead.tests : [], (t) => nameOf(g.catalystOf(t).rec)));
    if (cats.length > 1) {
      const [cat, its] = cats[0], c = g.catalystOf(its[0]);
      const cond = c1 && o && best(its, [c1.prop]);
      add(o ? `What ${WORDS[o.prop]} did ${cat} give for ${rx}${cond ? `, and at what ${WORDS[c1.prop]}` : ""}?`
        : `At what ${WORDS[c1.prop]} was ${cat} tested for ${rx}?`, "conditions and outcomes",
      testPlan([...(cond || !o ? [c1.prop] : []), ...(o ? [o.prop] : [])], [reactionStep(rxName), ...catalystSteps(c, cat)]), [cat, rxName]);
    }
    // the electrolyte most of an electrochemical reaction's tests ran in
    if (o && forces.includes("electro")) {
      const els = byCount(group(o.tests, (t) => g.targets(t.id, "IN_ELECTROLYTE", "Electrolyte").map(nameOf).find(Boolean)));
      if (els.length) add(`Which catalysts were tested for ${rx} in ${els[0][0]}, and with what ${WORDS[o.prop]}?`, "conditions and outcomes",
        testPlan([o.prop], [reactionStep(rxName), { from: "test", edge: "IN_ELECTROLYTE", to: "Electrolyte", as: "electrolyte",
          ...named(els[0][0]) }, ...catalystSteps(null)]), [rxName, els[0][0]]);
    }
    // has it been done: the component of the catalysts of the reaction's tests reported earliest, before the decade after
    const yearOf = (n) => Math.min(...g.targets(n.id, "REPORTED_IN", "Source").map((s) => Number.parseInt(s.props?.year, 10)).filter(Number.isFinite));
    const early = [];
    for (const t of rxTests) {
      const y = yearOf(t), c = g.catalystOf(t);
      if (!Number.isFinite(y) || c.rec.label !== "Catalyst") continue;
      for (const s of g.targets(c.rec.id, "HAS_COMPONENT", "ChemicalSpecies")) if (nameOf(s)) early.push({ part: nameOf(s), y, c });
    }
    const years = [...new Set(rxTests.map(yearOf).filter(Number.isFinite))];
    if (early.length && years.length > 1) {
      const [part, its] = byCount(group(early, (x) => x.part))[0];
      const first = its.reduce((a, x) => (x.y < a.y ? x : a)), before = Math.floor(first.y / 10) * 10 + 10;
      if (before <= Math.max(...years)) add(`Was ${part} reported as a catalyst for ${rx} before ${before}?`, "has this been done",
        { ...testPlan([], [reactionStep(rxName), ...catalystSteps(first.c),
          { from: "catalyst", edge: "HAS_COMPONENT", to: "ChemicalSpecies", as: "component", ...named(part) }]),
        published_before: `${before}-01-01` }, [part, rxName]);
    }
  }

  // A poison: the species most often named as inhibiting a catalyst or a test, and those it inhibits.
  const inhibited = g.nodes.filter((n) => ["Catalyst", "CatalystSample", "CatalyticTest"].includes(n.label))
    .flatMap((n) => g.targets(n.id, "INHIBITED_BY").filter(nameOf).map((s) => ({ poison: nameOf(s), label: n.label })));
  const poison = byCount(group(inhibited, (x) => x.poison))[0];
  if (poison) add(`What activity losses did the sources attribute to ${poison[0]}, and on which catalysts?`, "what failed and why",
    { match: { label: "ChemicalSpecies", as: "poison", ...named(poison[0]) },
      steps: [{ from: "poison", edge: "INHIBITED_BY", direction: "in", as: "inhibited" }],
      return: ["poison.name", "inhibited.name"], limit: 50 }, [poison[0]]);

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
    const preps = [...cats].flatMap((c) => g.sources(c, "HAS_FORMULATION", "CatalystSample")).flatMap((s) => g.targets(s.id, "PREPARED_BY", "Preparation"));
    if (preps.length) made.push([part, preps]);
  }
  const top = (list) => list.sort((a, b) => b[1].length - a[1].length || a[0].localeCompare(b[0]));
  const role = top(said)[0];
  if (role) add(`What do the sources say ${role[0]} does in the catalysts that contain it?`, "authors' interpretations",
    { match: { label: "ChemicalSpecies", as: "component", ...named(role[0]) },
      steps: [{ from: "component", edge: "ABOUT", direction: "in", as: "statement" },
        { from: "statement", edge: "ABOUT", to: "Catalyst", as: "catalyst" },
        { from: "catalyst", edge: "HAS_COMPONENT", to: "ChemicalSpecies", as: "held", ...named(role[0]) }],
      return: ["statement.name", "catalyst.name"], limit: 50 }, [role[0]]);
  const preps = top(made), prep = preps.find(([p]) => p !== role?.[0]) || preps[0];
  if (prep) add(`How were the catalysts containing ${prep[0]} prepared?`, "preparation",
    { match: { label: "ChemicalSpecies", as: "component", ...named(prep[0]) },
      steps: [{ from: "component", edge: "HAS_COMPONENT", direction: "in", to: "Catalyst", as: "catalyst" },
        { from: "catalyst", edge: "HAS_FORMULATION", direction: "in", to: "CatalystSample", as: "sample" },
        { from: "sample", edge: "PREPARED_BY", to: "Preparation", as: "preparation" }],
      return: ["catalyst.name", "preparation.name", "preparation.method"], limit: 50 }, [prep[0]]);

  // A comparison: the catalyst compared most often, and those it was compared with.
  const compared = group(g.nodes.filter((n) => n.label === "Catalyst" && nameOf(n)).flatMap((n) => [
    ...g.targets(n.id, "COMPARED_WITH"), ...g.sources(n.id, "COMPARED_WITH")].map((m) => ({ n, m }))), (x) => nameOf(x.n));
  const cmp = byCount(compared)[0];
  if (cmp) add(`Which catalysts were compared with ${cmp[0]}, and which performed better?`, "comparisons",
    { match: { label: "Catalyst", as: "catalyst", ...named(cmp[0]) },
      steps: [{ from: "catalyst", edge: "COMPARED_WITH", direction: "both", as: "other" }],
      return: ["catalyst.name", "other.name"], limit: 50 }, [cmp[0]]);

  // A characterization: the catalyst whose samples were characterized most, and what was found.
  const chars = group(g.nodes.filter((n) => n.label === "Characterization").flatMap((ch) => g.targets(ch.id, "CHARACTERIZES", "CatalystSample")
    .flatMap((s) => g.targets(s.id, "HAS_FORMULATION", "Catalyst")).filter(nameOf).map((c) => ({ ch, c: nameOf(c) }))), (x) => x.c);
  const ch = byCount(chars)[0];
  if (ch) add(`What did the characterizations of ${ch[0]} show?`, "characterization",
    { match: { label: "Catalyst", as: "catalyst", ...named(ch[0]) },
      steps: [{ from: "catalyst", edge: "HAS_FORMULATION", direction: "in", to: "CatalystSample", as: "sample" },
        { from: "sample", edge: "CHARACTERIZES", direction: "in", to: "Characterization", as: "characterization" }],
      return: ["characterization.name", "characterization.technique"], limit: 50 }, [ch[0]]);
  return out;
}

// Whether a query result answers a made question: its plan ran and returned rows.
export const answers = (r) => !!r && !r.error && r.status === "answered" && Number(r.returned?.matched) > 0;

// The list the explorer offers: the graph's own questions first, then the made ones its plans verified, five at most.
export function questionsFor(entry, verified = []) {
  const own = (entry?.questions || []).map((q) => ({ question: q.question, ...(q.kind ? { kind: q.kind } : {}) }));
  const list = own.slice(0, MAX_QUESTIONS);
  for (const q of verified) {
    if (list.length >= MAX_QUESTIONS) break;
    if (!list.some((x) => x.question === q.question)) list.push(q);
  }
  return list;
}

// The made questions of a graph that its plans verify, run by `query` (the page's SCALE worker, or any runner of the
// plan language), in order and one at a time. A plan that returns no row, or an error of its own ({error}), leaves its
// question out; a runner that fails (it throws: SCALE could not read or hold the graph) is no verdict on any question,
// so it is thrown on to the caller, which offers none and says why, never an empty list that looks like a verdict.
export async function verifyQuestions(doc, query) {
  const out = [];
  for (const q of makeQuestions(doc)) {
    const r = await query(q.plan);
    if (answers(r)) out.push(q);
  }
  return out;
}
