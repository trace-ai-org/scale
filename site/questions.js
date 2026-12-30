// Questions to try on a graph, five at most: the graph's own (graphs/<id>/questions.yaml) first, then questions made
// from the records the graph holds. A made question follows one of a few directions a catalysis reader asks in, the
// same for every graph (DIRECTIONS): how a condition changes an outcome, what role a component plays, what makes the
// catalysts fail, how two kinds of catalyst compare or what adding a component changes, what the explanations rest on, and, in reserve, how the catalysts
// were prepared (a graph too small for these is asked what it tested). Each graph fills a direction in with its own records: the reaction, component or poison that the most
// sources speak of, never the one with the most records, since one long paper would then set the question. A graph of
// ten sources or more is asked only what at least three of them speak of; a direction it cannot fill is left out.
//
// Each made question carries a graph query plan (`plan`, the plan language of tools/pgraph_query.py and
// docs/querying.md) that groups the records it is about and counts their sources. The explorer runs that plan in the
// page before it offers the question and offers it only when enough groups come back (`least`, verifyQuestions); the
// plan only verifies that the graph holds the records, it is not the answer: asked, the question goes the way a typed
// one goes (the model writes its own plan, runs it and answers from the rows). No model is called, and the same graph
// always gives the same questions.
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
// outcomes, and those asked about only when no other is stated (a fuel cell's tests give the current, not a
// selectivity). A question asks only about those the tests it names carry values for.
const CONDITIONS = {
  electro: ["electrode_potential", "current_density", "cell_voltage", "temperature", "relative_humidity", "back_pressure"],
  photo: ["irradiance", "wavelength", "photon_flux"],
  plasma: ["discharge_power", "specific_energy_input", "applied_voltage"],
  electrothermo: ["temperature", "heating_power", "pressure", "space_velocity"],
  thermo: ["temperature", "pressure", "space_velocity", "flow_rate", "time_on_stream"],
};
const ALL_CONDITIONS = [...new Set(Object.values(CONDITIONS).flat())];
const OUTCOMES = ["faradaic_efficiency", "partial_current_density", "selectivity", "conversion", "yield", "production_rate",
  "space_time_yield", "apparent_quantum_yield", "quantum_yield", "energy_yield", "photocurrent_density"];
const LAST_OUTCOMES = ["current_density"];
// conditions that say little of an outcome: a partial current is part of the current, a current against its potential a
// polarization curve
const SAME = { partial_current_density: ["current_density", "current"], current_density: ["electrode_potential", "cell_voltage", "current"] };
const WORDS = {                         // how a property reads in a question, one and several
  electrode_potential: ["electrode potential", "electrode potentials"], current_density: ["current density", "current densities"],
  cell_voltage: ["cell voltage", "cell voltages"], relative_humidity: ["relative humidity", "relative humidities"],
  back_pressure: ["back pressure", "back pressures"], irradiance: ["irradiance", "irradiances"],
  wavelength: ["wavelength", "wavelengths"], photon_flux: ["photon flux", "photon fluxes"],
  discharge_power: ["discharge power", "discharge powers"], specific_energy_input: ["specific energy input", "specific energy inputs"],
  applied_voltage: ["applied voltage", "applied voltages"], temperature: ["temperature", "temperatures"],
  heating_power: ["heating power", "heating powers"], pressure: ["pressure", "pressures"],
  space_velocity: ["space velocity", "space velocities"], flow_rate: ["flow rate", "flow rates"],
  time_on_stream: ["time on stream", "times on stream"], faradaic_efficiency: ["Faradaic efficiency"],
  partial_current_density: ["partial current density"], selectivity: ["selectivity"], conversion: ["conversion"],
  yield: ["yield"], production_rate: ["production rate"], space_time_yield: ["space-time yield"],
  apparent_quantum_yield: ["apparent quantum yield"], quantum_yield: ["quantum yield"], energy_yield: ["energy yield"],
  photocurrent_density: ["photocurrent density"],
};
// the words a statement names a condition by, where they are enough to tell it ("a potential catalyst" names no potential)
const STATED = { temperature: "temperature", pressure: "pressure", space_velocity: "space velocity", electrode_potential: "electrode potential",
  current_density: "current density", relative_humidity: "humidity", flow_rate: "flow rate" };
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
// a value as text, to tell whether tests differ in it
function valueOf(n, prop) {
  for (const k of ALIASES[prop] || [prop]) {
    const v = n?.props?.[k], text = n?.props?.[`${k}_as_reported`];
    for (const x of Array.isArray(v) ? v : [v]) if (present(x)) return JSON.stringify([x.value, x.text_value, x.lower, x.upper, x.unit]);
    if (typeof text === "string" && text.trim()) return text.trim();
  }
  return "";
}
function forcesOf(n) {
  let f = n?.props?.driving_forces;
  if (typeof f === "string") { try { f = JSON.parse(f); } catch { f = [f]; } }
  return Array.isArray(f) ? f.filter((x) => typeof x === "string") : [];
}

// The graph as the questions read it: each record, its links out and in, and each test's reaction and catalyst.
function graphOf(doc) {
  const nodes = doc?.nodes || [], links = doc?.links || [];
  const byId = new Map(nodes.map((n) => [n.id, n])), out = new Map();
  for (const e of links) {
    if (!byId.has(e.source) || !byId.has(e.target)) continue;
    (out.get(e.source) || out.set(e.source, []).get(e.source)).push(e);
  }
  const targets = (id, type, label) => (out.get(id) || []).filter((e) => e.type === type).map((e) => byId.get(e.target))
    .filter((t) => !label || t.label === label);
  // a test's catalyst, named: the Catalyst its sample is a formulation of (via "sample"), else the record it uses
  // (via "direct"), so that a plan follows the same links; `any` takes one whose name is too long for a question
  const catalystOf = (t, any = false) => {
    const named = (n) => any || nameOf(n);
    for (const s of targets(t.id, "USES_CATALYST")) {
      const c = s.label === "CatalystSample" ? targets(s.id, "HAS_FORMULATION", "Catalyst").find(named) : null;
      if (c) return { rec: c, via: "sample" };
      if (named(s)) return { rec: s, via: "direct" };
    }
    const e = targets(t.id, "EXAMINES", "Catalyst").find(named);        // some graphs say only which catalyst a test examines
    if (e) return { rec: e, via: "examines" };
    return null;
  };
  return { nodes, byId, targets, links: (id, type) => (out.get(id) || []).filter((e) => e.type === type), catalystOf };
}

// a name's first word in lower case inside a sentence, but not a person's (Fischer-Tropsch, Sabatier)
const PERSONS = /^([A-Z][a-z]+[-\u2013][A-Z][a-z]|(Boudouard|Deacon|Guerbet|Haber|Heck|Knoevenagel|Sabatier|Sonogashira|Suzuki|Ullmann)\b)/;
const lower = (s) => (/^[A-Z][a-z]/.test(s) && !PERSONS.test(s) ? s[0].toLowerCase() + s.slice(1) : s);
const and = (words) => words.length < 2 ? words.join("") : `${words.slice(0, -1).join(", ")} and ${words.at(-1)}`;

// ---- names a reader can follow
// Metals by symbol and name: a catalyst's component is asked about when it is one or holds one, and "Cu" and "copper"
// are one element when two kinds of catalyst are told apart.
const METALS = { Li: "lithium", Na: "sodium", Mg: "magnesium", Al: "aluminium", K: "potassium", Ca: "calcium", Sc: "scandium", Ti: "titanium",
  V: "vanadium", Cr: "chromium", Mn: "manganese", Fe: "iron", Co: "cobalt", Ni: "nickel", Cu: "copper", Zn: "zinc", Ga: "gallium",
  Ge: "germanium", Sr: "strontium", Y: "yttrium", Zr: "zirconium", Nb: "niobium", Mo: "molybdenum", Ru: "ruthenium", Rh: "rhodium",
  Pd: "palladium", Ag: "silver", Cd: "cadmium", In: "indium", Sn: "tin", Sb: "antimony", Ba: "barium", La: "lanthanum", Ce: "cerium",
  Hf: "hafnium", Ta: "tantalum", W: "tungsten", Re: "rhenium", Os: "osmium", Ir: "iridium", Pt: "platinum", Au: "gold", Pb: "lead", Bi: "bismuth" };
const METAL_NAMES = Object.entries(METALS).map(([s, n]) => [new RegExp(`\\b${n}\\b`, "gi"), s]);
const symbols = (name) => METAL_NAMES.reduce((s, [re, sym]) => s.replace(re, sym), name);
// a symbol is no part of a word: "Carbon" holds no Ca
const metalsOf = (name) => (symbols(name).match(/[A-Z][a-z]?(?![a-z])/g) || []).filter((s) => METALS[s]);
// A label a paper gives its own sample or batch ("Catalyst No. 1 granular powder"), a note in brackets, a list, an
// adsorbed state or an ion says little outside its paper.
const plain = (name) => name.length <= 36 && !/\bno\. ?\d|\d{3}|[,;:*+\u2212]|\(class|as named|not (stated|identified)|unspecified|sample|series|batch|\([^)]{6,}\)/i.test(name);
const component = (name) => plain(name) && metalsOf(name).length > 0 && !/foam|foil|mesh|paper|cloth|felt|plate|steel/i.test(name);
// a name as a key: words in one case, a formula in its own (CO is not Co)
const keyOf = (name) => (/[a-z]{3}/.test(name) ? name.toLowerCase() : name);
// one name within another ("zinc" and "zinc oxide", "Cu" and "copper oxide"): not two things to tell apart
const within = (a, b) => { const [x, y] = [symbols(a).toLowerCase(), symbols(b).toLowerCase()]; return x.includes(y) || y.includes(x); };
// A reaction's name reads in a sentence when it holds a word ("co2rr co" and "her" do not) or is an equation.
const equation = (name) => /->|\u2192|=/.test(name);
const sayable = (name) => equation(name) || /[a-z]{5}/i.test(name);
const saidOf = (name) => (equation(name) ? `the reaction ${name}` : `${/reaction\b/i.test(name) ? "the " : ""}${lower(name)}`);
// One reaction goes by many names ("CO2 reduction reaction (CO2RR)", "Electrochemical CO2 reduction"): its key.
const reactionKey = (name) => equation(name) ? name.replace(/\s+/g, "") : name.toLowerCase().replace(/\([^)]*\)/g, " ")
  .replace(/electro(chemical|catalytic)?(ly)?[- ]?/g, " ").replace(/\b(the|reaction|overall|of)\b/g, " ").replace(/\s+/g, " ").trim();

// ---- plan pieces: a record by one of its names, the steps from a test to its reaction and its catalyst's components,
// and the sources each group rests on
const named = (names) => ({ where: [names.length > 1 ? { prop: "name", op: "in", value: names } : { prop: "name", op: "eq", value: names[0] }] });
const exists = (props) => props.map((prop) => ({ prop, op: "exists" }));
const reactionStep = (rx) => ({ from: "test", edge: "OF_REACTION", to: "Reaction", as: "reaction", ...named(rx.names) });
const componentSteps = (via, label, names) => [...(via === "sample"
  ? [{ from: "test", edge: "USES_CATALYST", to: "CatalystSample", as: "sample" }, { from: "sample", edge: "HAS_FORMULATION", to: "Catalyst", as: "catalyst" }]
  : [{ from: "test", edge: via === "examines" ? "EXAMINES" : "USES_CATALYST", to: "Catalyst", as: "catalyst" }]),
{ from: "catalyst", edge: "HAS_COMPONENT", to: label, as: "component", ...named(names) }];
const bySource = (match, steps, key, from, need) => ({ match, steps: [...steps, { from, edge: "REPORTED_IN", to: "Source", as: "source" }],
  group_by: [key], aggregate: [{ fn: "count_distinct", var: "source", as: "sources" }], having: [{ prop: "sources", op: "ge", value: need }], limit: 50 });

const MANY = 10, NEED = 3;              // from MANY sources on, a question is one that NEED of them speak of
const EXPLAINS = ["mechanism", "causal", "structure_property"];
const CATALYSTS = ["Catalyst", "CatalystSample", "CatalyticTest"];

export function makeQuestions(doc) {
  const g = graphOf(doc);
  if (!g.nodes.length) return [];
  const sourceCount = g.nodes.filter((n) => n.label === "Source").length, need = sourceCount >= MANY ? NEED : 1;
  const cited = new Map();
  const sourcesOf = (n) => cited.get(n.id) || cited.set(n.id, g.targets(n.id, "REPORTED_IN", "Source").map((s) => s.id)).get(n.id);
  // Records gathered under a key, each key with the sources that speak of it, the most sources first. A record shared
  // by many papers (a merged reaction) would lend its sources to whatever it is linked to, so what is gathered here is
  // always a paper's own record: a test, a catalyst, a statement.
  const rank = (pairs) => {
    const m = new Map();
    for (const [key, name, rec] of pairs) {
      const x = m.get(key) || m.set(key, { key, by: new Map(), recs: new Set(), sources: new Set() }).get(key);
      x.recs.add(rec);
      const s = x.by.get(name) || x.by.set(name, new Set()).get(name);
      for (const id of sourcesOf(rec)) { x.sources.add(id); s.add(id); }
    }
    return [...m.values()].map((x) => {
      const names = [...x.by].sort((a, b) => b[1].size - a[1].size || a[0].localeCompare(b[0]));
      return { key: x.key, name: names[0][0], names: names.map(([n]) => n).slice(0, 20), lead: names[0][1].size, recs: [...x.recs], n: x.sources.size };
    }).filter((x) => x.n >= need).sort((a, b) => b.n - a.n || b.recs.length - a.recs.length || a.key.localeCompare(b.key));
  };
  // what the plan asks of a group: the sources its leading name has here, NEED at most (a group is of one name)
  const atLeast = (x) => Math.max(1, Math.min(need, x.lead));

  const used = new Map();                // a reaction already asked about counts half as much each time, so they vary
  const pick = (list) => [...list].sort((a, b) => b.n / 2 ** (used.get(b.key) || 0) - a.n / 2 ** (used.get(a.key) || 0))[0];
  const use = (x) => { if (x) used.set(x.key, (used.get(x.key) || 0) + 1); return x; };
  const reactionsOf = (n, edge) => g.targets(n.id, edge, "Reaction").map(nameOf).filter((r) => r && sayable(r));
  const byReaction = (recs, edge) => rank(recs.flatMap((r) => reactionsOf(r, edge).map((name) => [reactionKey(name), name, r])));

  const tests = g.nodes.filter((n) => n.label === "CatalyticTest");
  const statements = g.nodes.filter((n) => n.label === "Claim" || n.label === "Hypothesis");
  const condsOf = (ts) => { const f = [...new Set(ts.flatMap(forcesOf))].flatMap((x) => CONDITIONS[x] || []); return f.length ? [...new Set(f)] : ALL_CONDITIONS; };
  // all of them as one group, for a graph whose tests name no reaction
  const together = (ts) => { const r = rank(ts.map((t) => ["", "", t]))[0]; return r ? [{ ...r, names: [] }] : []; };
  const ofReaction = (ts) => byReaction(ts, "OF_REACTION");
  const inRx = (rx) => (rx.names.length ? [reactionStep(rx)] : []);
  const q = (question, kind, names, plan, least = 1) => ({ question, kind, made: true, names, plan, least });

  // How a condition changes a reaction: what the sources state of it where several do, else what their tests measured.
  const effect = () => concluded() || measured();

  // The statements about a reaction that name a condition its tests state. Tests of different papers differ in more than
  // that condition (catalyst, pressure, what a rate is given per), so their values seldom show its effect side by side;
  // what each paper concludes does. Of the conditions many speak of, the first in the order of CONDITIONS.
  function concluded() {
    const found = [];
    for (const c of condsOf(tests)) {
      const word = STATED[c];
      if (word && tests.some((t) => has(t, c))) {
        for (const rx of byReaction(statements.filter((s) => s.label === "Claim" && String(s.props?.statement || "").toLowerCase().includes(word)), "ABOUT")) {
          if (rx.lead >= NEED) found.push({ ...rx, c, word });
        }
      }
    }
    const top = pick(found), x = use(top && found.find((f) => f.key === top.key && f.n * 2 >= top.n));
    return x && q(`What do the sources conclude about the effect of ${WORDS[x.c][0]} on ${saidOf(x.name)}, and where do they disagree?`, "condition effects", [x.name],
      bySource({ label: "Claim", as: "statement", where: [{ prop: "statement", op: "contains", value: x.word }] },
        [{ from: "statement", edge: "ABOUT", to: "Reaction", as: "reaction", ...named(x.names) }], "reaction.name", "statement", atLeast(x)));
  }

  // The outcome measured at several values of the condition: in a graph of many sources, by a source on one catalyst.
  function measured() {
    const found = [];
    const series = (ts, c) => {
      if (sourceCount < MANY) return ts;
      const m = new Map(), key = (t) => `${sourcesOf(t).join()}|${g.catalystOf(t)?.rec.id || ""}`;
      for (const t of ts) (m.get(key(t)) || m.set(key(t), new Set()).get(key(t))).add(valueOf(t, c));
      return ts.filter((t) => m.get(key(t)).size > 1);
    };
    for (const groups of [ofReaction, together]) {
      for (const outcomes of [OUTCOMES, LAST_OUTCOMES]) {
        for (const o of found.length ? [] : outcomes) {
          const withO = tests.filter((t) => has(t, o));
          for (const c of withO.length ? condsOf(withO) : []) {
            if (c === o || (SAME[o] || []).includes(c)) continue;
            for (const rx of groups(series(withO.filter((t) => has(t, c)), c))) {
              if (new Set(rx.recs.map((t) => valueOf(t, c))).size > 1) found.push({ ...rx, c, o });
            }
          }
        }
      }
    }
    const x = use(pick(found)), trend = need > 1 ? " within each study, and do the studies agree on the trend" : "";
    return x && q(`How does ${WORDS[x.c][0]} change the ${WORDS[x.o][0]} ${x.name ? `in ${saidOf(x.name)}` : trend ? "" : "of the catalysts tested"}${trend}?`.replace("  ", " "), "condition effects",
      x.name ? [x.name] : [], bySource({ label: "CatalyticTest", as: "test", where: exists([x.c, x.o]) }, inRx(x),
        x.name ? "reaction.name" : "test.test_kind", "test", x.name ? atLeast(x) : 1));
  }

  // What harms a catalyst or a test: the poisons the most sources name, three at most; else the tests of stability.
  const inhibited = g.nodes.filter((n) => CATALYSTS.includes(n.label)).flatMap((n) => g.targets(n.id, "INHIBITED_BY").map(nameOf)
    .filter((p) => p && plain(p)).map((p) => [keyOf(p), p, n]));
  const poisons = rank(inhibited);
  function failure() {
    const top = [];
    for (const p of poisons) if (top.length < 3 && !top.some((t) => within(t.name, p.name))) top.push(p);
    if (top.length) {
      const names = top.map((p) => p.name), one = names.length < 2;
      return q(`How ${one ? "does" : "do"} ${and(names)} harm the catalysts, and what do the sources say prevents it?`, "failure and stability", names,
        bySource({ label: "ChemicalSpecies", as: "poison", ...named(names) }, [{ from: "poison", edge: "INHIBITED_BY", direction: "in", as: "inhibited" }],
          "poison.name", "inhibited", Math.min(...top.map(atLeast))), names.length);
    }
    const aged = tests.filter((t) => t.props?.test_kind === "stability"), byRx = ofReaction(aged);
    const x = use(pick(byRx.length ? byRx : together(aged)));
    return x && q(`What makes ${x.name ? `catalysts for ${saidOf(x.name)}` : "these catalysts"} lose activity over time, and what do the sources say prevents it?`,
      "failure and stability", x.name ? [x.name] : [], bySource({ label: "CatalyticTest", as: "test", where: [{ prop: "test_kind", op: "eq", value: "stability" }] },
        inRx(x), x.name ? "reaction.name" : "test.test_kind", "test", x.name ? atLeast(x) : need));
  }

  // The components of catalysts, by name: those that hold a metal, with the catalysts that hold them.
  const isPart = (e) => !["support", "binder", "ligand", "adsorbate", "precursor", "other"].includes(e.props?.role);
  const partsOf = (c, all) => g.links(c.id, "HAS_COMPONENT").filter((e) => all || isPart(e)).map((e) => g.byId.get(e.target))
    .filter((s) => s && nameOf(s) && component(nameOf(s)));
  // a component's key says which kind of record it is, since a plan matches one: a species and a material of one name
  // are gathered apart
  const partKey = (s) => `${s.label}|${keyOf(nameOf(s))}`, labelOf = (x) => x.key.split("|")[0];

  // The role of a component: one that catalysts hold and the most sources make statements about, not one named a poison.
  function role() {
    const held = new Set(g.nodes.filter((n) => n.label === "Catalyst").flatMap((c) => partsOf(c, true).map((s) => keyOf(nameOf(s)))));
    const bad = new Set(inhibited.map(([k]) => k));
    const said = rank(statements.flatMap((st) => g.targets(st.id, "ABOUT").filter((s) => ["ChemicalSpecies", "Material"].includes(s.label) && nameOf(s))
      .filter((s) => held.has(keyOf(nameOf(s))) && !bad.has(keyOf(nameOf(s)))).map((s) => [partKey(s), nameOf(s), st])));
    const x = said[0];
    return x && q(`What role do the sources give ${x.name} in the catalysts that contain it, and what evidence supports each explanation?`, "roles and mechanism", [x.name],
      bySource({ label: labelOf(x), as: "component", ...named(x.names) }, [{ from: "component", edge: "ABOUT", direction: "in", as: "statement" }],
        "component.name", "statement", atLeast(x)));
  }

  // Two kinds of catalyst tested for one reaction. Values of different papers seldom compare, so what counts is the
  // papers that tested both kinds themselves. Of two components that mostly stay in different catalysts, how the kinds
  // compare; of two that many catalysts hold together ("copper" and "zinc oxide"), what adding the one to the other does.
  function comparison() {
    const found = [];
    for (const groups of [ofReaction, together]) {
      for (const outcomes of [OUTCOMES, LAST_OUTCOMES]) {
        if (found.length) continue;
        const withO = tests.filter((t) => outcomes.some((o) => has(t, o)) || t.props?.results?.length);
        for (const rx of withO.length ? groups(withO) : []) found.push(...kinds(rx, outcomes));
      }
    }
    const x = use(pick(found));
    if (!x) return compared();
    const of = x.name ? ` for ${saidOf(x.name)}` : "", names = [x.a.name, x.b.name, ...(x.name ? [x.name] : [])];
    if (x.added) {
      return q(`How does adding ${x.a.name} to catalysts containing ${x.b.name} change their activity and selectivity${of} within each study, and how much of it is best?`,
        "comparison", names, bySource({ label: "CatalyticTest", as: "test" }, [...inRx(x), ...componentSteps(x.via, x.label, x.a.names),
          { from: "catalyst", edge: "HAS_COMPONENT", to: x.label, as: "base", ...named(x.b.names) }],
        x.name ? "reaction.name" : "test.test_kind", "test", Math.min(need, x.studies)));
    }
    const conds = condsOf(x.ts).filter((c) => !x.outcomes.includes(c) && x.ts.filter((t) => has(t, c)).length * 2 >= x.ts.length).slice(0, 2);
    return q(`How do catalysts containing ${x.a.name} compare with those containing ${x.b.name}${of}`
      + `${conds.length ? `, at similar ${and(conds.map((c) => WORDS[c][1]))}` : ", under similar conditions"}?`, "comparison", names,
    bySource({ label: "CatalyticTest", as: "test" }, [...inRx(x), ...componentSteps(x.via, x.label, [x.a.name, x.b.name])],
      "component.name", "test", Math.min(atLeast(x.a), atLeast(x.b))), 2);
  }

  // The pairs of components a reaction's tests tell apart, each with the sources that show it (n): "Cu", "copper" and
  // "CuO" are one metal here, so that a catalyst of copper oxide and zinc oxide is not taken for one without copper.
  function kinds(rx, outcomes) {
    const cat = new Map(rx.recs.map((t) => [t, g.catalystOf(t, true)]).filter(([, c]) => c?.rec.label === "Catalyst"));
    const metals = new Map([...cat].map(([t, c]) => [t, new Set(g.links(c.rec.id, "HAS_COMPONENT").map((e) => nameOf(g.byId.get(e.target))).flatMap(metalsOf))]));
    const parts = rank([...cat].flatMap(([t, c]) => partsOf(c.rec).map((s) => [partKey(s), nameOf(s), t])));
    const out = [], top = parts.slice(0, 8), metal = (x) => { const m = [...new Set(metalsOf(x.name))]; return m.length === 1 ? m[0] : ""; };
    const holding = (yes, no) => [...metals].filter(([, m]) => m.has(yes) && !m.has(no)).map(([t]) => t);
    const by = (ts) => new Set(ts.flatMap(sourcesOf));
    for (let i = 0; i < top.length; i++) for (let j = i + 1; j < top.length; j++) {
      let [a, b] = [top[i], top[j]];
      const [ma, mb] = [metal(a), metal(b)];
      if (labelOf(a) !== labelOf(b) || within(a.name, b.name) || !ma || !mb || ma === mb) continue;
      let [onlyA, onlyB] = [holding(ma, mb), holding(mb, ma)];
      const both = [...metals].filter(([, m]) => m.has(ma) && m.has(mb)).map(([t]) => t);
      const added = both.length * 2 > Math.min(onlyA.length, onlyB.length);
      if (added && onlyA.length > onlyB.length) [a, b, onlyA, onlyB] = [b, a, onlyB, onlyA];       // the base is the one tested alone
      const [x, y] = added ? [by(both), by(onlyB)] : [by(onlyA), by(onlyB)], n = [...x].filter((id) => y.has(id)).length;
      if (n < (need > 1 ? 2 : 1) || (!added && (a.n < need || b.n < need))) continue;
      // the names a plan matches a metal's records by; a plan matches one kind of record
      const names = (m, z) => [...new Set([...z.names, ...parts.filter((p) => labelOf(p) === labelOf(z) && metal(p) === m).flatMap((p) => p.names)])].slice(0, 20);
      const ts = added ? [...both, ...onlyB] : [...onlyA, ...onlyB], ways = ts.map((t) => cat.get(t).via);
      const via = ["sample", "examines", "direct"].sort((v, w) => ways.filter((w_) => w_ === w).length - ways.filter((w_) => w_ === v).length)[0];
      out.push({ ...rx, n, studies: x.size, added, ts, outcomes, via, label: labelOf(a), a: added ? { ...a, names: names(metal(a), a) } : a,
        b: added ? { ...b, names: names(metal(b), b) } : b });
    }
    return out;
  }

  // Where the tests do not tell two kinds apart: the comparisons the sources themselves state, of a reaction or at all.
  function compared() {
    const stated = statements.filter((s) => s.props?.claim_kind === "comparison"), byRx = byReaction(stated, "ABOUT");
    const x = use(pick(byRx.length ? byRx : together(stated)));
    return x && q(`Which catalysts do the sources report as better than others${x.name ? ` for ${saidOf(x.name)}` : ""}, and how do they explain the difference?`, "comparison",
      x.name ? [x.name] : [], bySource({ label: "Claim", as: "statement", where: [{ prop: "claim_kind", op: "eq", value: "comparison" }] },
        x.name ? [{ from: "statement", edge: "ABOUT", to: "Reaction", as: "reaction", ...named(x.names) }] : [],
        x.name ? "reaction.name" : "statement.claim_kind", "statement", x.name ? atLeast(x) : need));
  }

  // What the explanations of a reaction rest on: the statements that explain it, else any about it.
  function evidence() {
    const explains = statements.filter((s) => s.label === "Hypothesis" || EXPLAINS.includes(s.props?.claim_kind));
    const why = byReaction(explains, "ABOUT"), x = use(pick(why.length ? why : byReaction(statements, "ABOUT")));
    return x && q(`Which ${why.length ? "explanations of" : "conclusions about"} ${saidOf(x.name)} rest on measurements, which on calculations, and which are only proposed?`, "strength of evidence", [x.name],
      bySource({ label: "Reaction", as: "reaction", ...named(x.names) }, [{ from: "reaction", edge: "ABOUT", direction: "in", as: "statement" }],
        "reaction.name", "statement", atLeast(x)));
  }

  // In reserve, and the main one of a graph of syntheses: how the catalysts that hold a component were prepared.
  function preparation() {
    const madeBy = new Map();              // a preparation and its sample are linked from either end
    for (const p of g.nodes) if (p.label === "Preparation") for (const s of g.targets(p.id, "HAS_OUTPUT", "CatalystSample")) madeBy.set(s, "out");
    for (const s of g.nodes) if (s.label === "CatalystSample" && g.targets(s.id, "PREPARED_BY", "Preparation").length) madeBy.set(s, "by");
    const found = ["by", "out"].flatMap((way) => rank([...madeBy].filter(([, w]) => w === way).flatMap(([s]) => g.targets(s.id, "HAS_FORMULATION", "Catalyst")
      .flatMap((c) => partsOf(c).map((p) => [partKey(p), nameOf(p), s])))).slice(0, 1).map((x) => ({ ...x, way })));
    const x = found.sort((a, b) => b.n - a.n)[0];
    return x && q(`How do the ways of preparing catalysts containing ${x.name} differ, and what do the sources say each changes?`, "preparation", [x.name],
      bySource({ label: labelOf(x), as: "component", ...named(x.names) }, [
        { from: "component", edge: "HAS_COMPONENT", direction: "in", to: "Catalyst", as: "catalyst" },
        { from: "catalyst", edge: "HAS_FORMULATION", direction: "in", to: "CatalystSample", as: "sample" },
        x.way === "by" ? { from: "sample", edge: "PREPARED_BY", to: "Preparation", as: "preparation" }
          : { from: "sample", edge: "HAS_OUTPUT", direction: "in", to: "Preparation", as: "preparation" }], "component.name", "sample", atLeast(x)));
  }

  // What was tested at all: for a small graph (one paper, a few tests) that fills in none of the directions above.
  function tested() {
    const x = use(pick(ofReaction(tests)));
    return x && q(`Which catalysts were tested for ${saidOf(x.name)}, under what conditions and with what results?`, "conditions and outcomes", [x.name],
      bySource({ label: "CatalyticTest", as: "test" }, inRx(x), "reaction.name", "test", atLeast(x)));
  }

  // The directions in the order offered, then a second reaction for those that ask about one, to fill the list of a
  // graph that leaves a direction out.
  const out = [];
  for (const direction of [effect, role, failure, comparison, evidence, preparation, effect, evidence]) {
    const made = direction();
    if (made && !out.some((x) => x.question === made.question)) out.push(made);
  }
  if (out.length < 2) { const made = tested(); if (made) out.push(made); }
  return out;
}

// Whether a query result answers a made question: its plan ran and returned the groups it needs (`least`: both kinds of
// catalyst of a comparison, one otherwise).
export const answers = (r, least = 1) => !!r && !r.error && r.status === "answered" && Number(r.returned?.matched) >= least;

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
// plan language), in order and one at a time, until there are five. A plan that returns too few groups, or an error of
// its own ({error}), leaves its question out; a runner that fails (it throws: SCALE could not read or hold the graph)
// is no verdict on any question, so it is thrown on to the caller, which offers none and says why, never an empty list
// that looks like a verdict.
export async function verifyQuestions(doc, query) {
  const out = [];
  for (const q of makeQuestions(doc)) {
    const r = await query(q.plan);
    if (answers(r, q.least)) out.push(q);
    if (out.length >= MAX_QUESTIONS) break;
  }
  return out;
}
