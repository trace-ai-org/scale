# Queries that return context, not just answers

The one-page reference is [plan-cheatsheet.md](plan-cheatsheet.md); this page gives every detail.

Procedure: [`skills/query-graph/SKILL.md`](../skills/query-graph/SKILL.md). Competency
questions: [`domain/competency/`](../domain/competency). The plan format is
documented in `tools/pgraph_query.py`.

## Query plans

```yaml
question: Which ammonia Faradaic efficiencies were measured, under which control mode, on which catalyst?
match:                                   # the records the answer is about
  label: CatalyticTest                   # a label (labels that is_a it included)
  as: test
  where:
    - {prop: faradaic_efficiency, op: exists}
steps:                                   # follow edges; each binds a new variable
  - {from: test, edge: USES_CATALYST, to: CatalystSample, as: sample}
  - {from: sample, edge: HAS_FORMULATION, to: Catalyst, as: catalyst}
  - {from: test, edge: CONTROL_FOR, direction: in, to: Experiment, as: control, optional: true}
where:                                   # filters on bound records, in a stated unit
  - {var: test, prop: temperature, op: le, value: 300, unit: K}
  - {var: test, prop: "faradaic_efficiency.*[target=ex:df-electro/species/ammonia]", op: ge, value: 80, unit: "%"}
return: [test.name, test.control_mode, test.faradaic_efficiency, catalyst.name, control.name]
evidence: true                           # the rows' evidence: source, locator, quote, year
order_by: [{var: test, prop: temperature}]
limit: 50
```

(Competency questions are written in block-style YAML; the flow style here is for brevity.)

A step's `to` binds the label and every label that is_a it, and its `edge` follows the edge type and every edge type
that specializes it: a step on `CONTROL_FOR` also follows `DARK_CONTROL_FOR` (a dark control is a control), on
`HAS_INPUT` also `FED_WITH`, `IN_ELECTROLYTE` and `USES_ELECTRODE`, on `USES_INSTRUMENT` also `IN_REACTOR`, `IN_CELL`,
`ILLUMINATED_BY`, `USES_PLASMA`, `HEATED_BY` and `TEMPERATURE_MEASURED_BY`. Name the specialized type to follow it
alone. CQ-11 binds dark controls both ways.

```bash
scale graph query domain/examples/scale-catal/driving-force-examples/electro.json plan.yaml --format markdown
```

On one graph the command prints a summary unless a format is named (status, sizes, the distinct records, each stage's
rows, what was left out, the first rows; no evidence): `--format model [--offset N] [--page-size N]` gives pages with
evidence, `--format json` the whole result (what a script or `scale gap from-query` reads), `--format markdown` a
readable table. Across graphs (`--graph`) it gives the whole result.

Without numpy (`pip install scale-catal` without the `search` extra), the evidence index is a pure-Python keyword
index with the same words and BM25 scores: a search in another mode runs as a keyword search and its result says so
(`mode: keyword`, `note`), and a query whose plan searches the text says which search ran (`search: hybrid` or
`search: keyword-only`): the two rank quotes differently and may keep different rows. A plan may also search the evidence by words and meaning (`text: {query, vars, mode, min_score}`,
which reads the evidence index saved by `scale graph index`, or builds it in memory from the document when
none is saved beside it), ask for sources published before a date
(`published_before`), leave out rows that rest only on second-hand evidence (`own_work_only: true`) and read embargoes on a
given day (`as_of`, see Result).

A plan's text search ranks only the evidence of the records its rows still hold, after the plan's other filters
(`where`, retractions, `published_before`): its `k` hits (500 by default) and an `rrf` fusion are counted among
them, so quotes of rows a filter left out never crowd out those of the rows it kept. The text search has four modes. `hybrid` (the default) averages BM25 keyword relevance, scaled to the best hit, with
the cosine of the quote vectors (negative counted as 0), so its scores run from 0 to 1; `keyword` and `vector` use one
of them; `rrf` (reciprocal rank fusion) adds 1 / (60 + rank) from the keyword ranking and from the vector ranking,
each read to its 1000th item (with a filter, such as `published_before`, a ranking of the items it keeps), so an `rrf` score is at most 2/61, about 0.033, and a `min_score` written for
`hybrid` (0.25, say) leaves out every row in `rrf`. Every mode is exact: each quote is scored, and ties go by item id.
For large graphs, `scale graph index` saves the index (`<graph>.evidence.jsonl`, `.i8` and `.terms`, its keyword
postings) so that a query reads it instead of building it; in a long-running process (the agent tools, MCP) the
vectors are kept in memory after the first query when they fit 2 GB (about a million quotes).

To run several plans on one document from Python, build its query graph once, `g = pgraph_query.Graph(doc, spec)`,
and pass it to each `pgraph_query.run(doc, spec, plan, index, g)`: what every query needs whatever its plan (the
document's digest and access, its sources' publication status, its evidence quotes) is computed once. The agent
tools do this for a document given by path and keep it until the file changes.

An evidence index records the digest of the document it was built from (`graph_sha256`). `scale graph
query` (text) and `scale graph search`, and the agent tools, use an index only for a document whose evidence quotes it
holds exactly, whatever digest it records (a header is no proof of what the index holds); another document's index,
a less open one, a stale copy or one that names the document but holds other text, is refused with the advice to rebuild it, and a text
plan never lets a quote the queried document does not hold choose a row. A `scale graph search` result
carries `access` as a query result does: its hits are the document's verbatim quotes.

Before writing filters, `scale graph stats <graph>` shows what the document holds: the properties in
use per label, the units in use per label (or link type) and property path (`units_in_use`, map
entries as `results.<key>`, list entries as `<property>.*`; a value that states no unit, the
placeholder `not stated` included, is counted under `(no unit)`), and the link patterns
(`link_patterns`: source label, link type, target label and count).

A text filter (`eq`, `contains`) ignores case, except for a chemical formula or element symbol, whose case is
meaningful: `formula eq Co` finds cobalt, never CO (carbon monoxide), and `contains CO` never matches `Co3O4`. Search
does the same: the default embedder, `scale-hash-v2`, keeps formulas in their case (CO and Co are two words, each with
its alias, carbon monoxide and cobalt); an index built with `scale-hash-v1` is still read with its own words.

How an answer is found, written and checked from these results (in the graph explorer and for any agent): [answering.md](answering.md).

## Units

A numeric filter compares numbers in the unit it states: `lt`, `le`, `gt`, `ge`, and `eq`, `ne`
with a number or `in` with numbers (`temperature eq 380 °C` holds for 380 °C, or for a reported
range that holds 380 °C; `ne` for neither). One rule decides which values it compares, and nothing
is converted unless the filter asks (`convert: true`, below):

- The filter states its `unit`. A value is compared only when it holds a number (`value`, or
  `lower`/`upper`), its `unit` is text spelled as the filter's, case included, once each run of
  whitespace counts as one space and the ends are trimmed (`°C` and ` °C ` are one unit; `mPa` and
  `MPa`, `°c` and `°C`, `mol %` and `mol%` are two each), and its `basis` is the filter's `basis`,
  compared the same way, or absent as the filter's is. There are no synonyms and no
  conversion tables: `mol%` is not `%`, `barg` is not `bar`, `1/h` is not `h-1`, and a value in K
  or °F is never compared with a filter in °C.
- Any other value is left out with its reason, and counted (`coverage.excluded.by_reason`, or on a
  step's own `where` the step's `left_out_by_reason`):
  - `unit_unstated`: the filter states no unit, the value states none, or a plain number meets a
    filter that states one. A value whose unit is `not stated` (in any case and spacing: the
    placeholder a curator writes for a number the source prints without a unit) states none: its
    number may be in any unit, so it is never compared, and a filter in `not stated` is a plan
    error. Never plan on it;
  - `incompatible_unit`: the value's unit is another, or is not text (a number, a list);
  - `other_basis`: the value states another basis, or a basis is stated on one side only (`3 MPa`
    with `basis: gauge` against `le 5 MPa`; a selectivity on `carbon basis` against a filter that
    states none; a value that states none against a filter with `basis: carbon basis`);
  - `not_a_number`: the value holds no finite number (text, a boolean, NaN).

  A malformed value (a unit, basis, number or note of the wrong kind) never stops a query. `limitations` counts the values left out for their unit
  or basis: run one plan per unit and basis (`scale graph stats` lists the units in use) and report
  each apart.
- No basis is read from anything but `basis`: not from the unit (`psig` is simply another unit),
  the reported text (`20 bar (gauge)`) or the note. A value whose basis is written only there is
  compared as one that states none, so `coverage.compared_in_unit` counts the values compared and a
  limitation says to read each one's `as_reported` and `note` before stating it. Curate a basis in
  `basis`.
- A numeric filter without `unit` on a property the schema declares as a value is a plan error.
  Where the schema cannot tell (a step without `to`), the value is left out as `unit_unstated`. A
  plain number (a source's `year`) has no unit: a filter without one compares it. On a step's own
  `where`, such values are counted on the step (`left_out_by_reason`,
  `coverage.not_evaluated_in_steps`) and `limitations` says so. A row that a required step leaves out
  because none of its links passed and one could not be compared is counted too
  (`rows_not_evaluated`), and with no row returned it makes the status `missing_context`, not
  `no_matching_record`. An optional step's comparisons, and those on rows that pass the step (and
  that a later stage may leave out), are only counted: they never change the status.
- A unit that is not non-empty text, a `basis` that is not non-empty text or sits on a filter that
  compares no number in a unit, a filter number that is not a number, and a `convert` that is not
  true or false, or sits on a filter that compares no number, are plan errors. `convert: true` on a
  numeric filter also compares values in another unit of the same quantity, converted exactly
  (temperature: K, °C, °F; absolute pressure: Pa, kPa, MPa, bar, mbar, atm, Torr, mmHg, psi; time:
  s, min, h, d); nothing else is converted (no gauge pressure, no basis, no unit read from a text).
  Without it, run one plan per unit.
- A value that is a one-sided bound (its `bound`: `upper`, "did not exceed 1 %", or `lower`, "at
  least 2") is never read as the exact number. It passes a filter only when every number the bound
  allows passes (at most 1 % passes `le 2 %`), fails when none does (`gt 1.5 %`), and is left out
  otherwise with the reason `one_sided_bound` (at most 1 % against `gt 0.5 %`), counted, and
  `limitations` says so. `eq` and `in` never hold for a bound alone. `order_by` sorts a bound by its
  number, as reported.
- A value with the status `below_detection_limit` or `below_quantification_limit` (its `value` the limit, with
  its unit) can only lie below that limit, so a numeric filter reads it as `bound: upper` at the limit, keeping the
  unit and basis checks: `le 5 %` passes a value below a 2 % limit, `ge 5 %` fails it, `le 1 %` leaves it out as
  `one_sided_bound` (named "below the detection limit 2 %; le 1 cannot be decided"), and `eq` and `in` never hold.
  Without a number it stays absent (reason: its status). A scientific `order_by` does not rank it (`one_sided_bound`);
  `exists` still counts it as present. The limit itself counts as possible, so a strict `lt`, `gt` or `ge` at exactly
  the limit is left out as `one_sided_bound` rather than decided.

## Scientific comparison

A plan compares values as reported unless it says otherwise: a number in the filter's unit and on its basis (above). With
`comparison: scientific` (scale-catal 0.3.0 on), every numeric filter and every `order_by` also reads each value under
its **quantity contract** (core/graph/README.md, "Quantity contracts"): the kind its property is bound to (`quantity:` in
the schema; `scale graph describe` shows it), or the `quantity_kind` of the Variable it names.

- **Dimension.** The value's unit must read as one of its kind's dimensions (`kg` is no temperature, `mol/L` no
  fraction): otherwise it is left out as `incompatible_unit`, and so is a unit the vocabulary cannot read (`L/h per 3 cc
  catalyst`), whose dimension is unknown. A filter in a unit of another dimension on a bound property is a plan error.
- **Context.** A kind lists the contexts two of its values must share (`compare_by`): an electrode potential its
  `potential_reference` (the scale: RHE, SHE, Ag/AgCl …), a current density its `current_normalization` (geometric area,
  ECSA, catalyst mass), a pressure its `pressure_convention` (absolute or gauge), a volumetric flow and a gas space
  velocity their `flow_reference` (STP, NTP, normal, standard, operating conditions), a space velocity its
  `space_velocity_basis` (GHSV, LHSV, WHSV, per catalyst mass), a composition fraction its `fraction_basis`, and a
  selectivity, yield, conversion, Faradaic efficiency, quantum or photonic yield, energy yield or partial current
  density, and a turnover frequency (scale-catal 0.6.0), the `species` its target names; a selectivity also what it
  counts (`selectivity_count`: carbon atoms, moles, mass) and what it is a share of (`selectivity_whole`: all the
  reactant converted with CO2 included, the products other than CO2, or one pool of products named by the value's
  `relative_to`), a value that states either kept apart from the others as `not stated`, never assumed. A context is read from what
  the value states (its unit: `V vs RHE`, `barg`,
  `sccm`; its `basis` and `definition`; its `target`; the property its `normalized_by` names) and from the sibling
  property its binding names (`reference_scale`, `current_normalization`, `fraction_basis`). The statements must agree.
- **Kind.** Values of two kinds are never compared, even in one unit (scale-catal 0.7.0 on: the group is the kind
  too): an electronic adsorption energy and an adsorption free energy are both in eV, a fraction and an efficiency
  both in %, and each stays in its own group. An entries step's `kind` selects the kinds a plan compares.
- **Check or group.** A filter or a ranking that states a context, `context: {potential_reference: rhe}`, checks it: a
  value on another one is left out as `incompatible_context`. One that states none groups: every row carries
  `comparison_group` and `compared` (the unit, kind and contexts of each value it was compared on, an evidenced
  conversion, the denominator it is divided by, and what its producer states of the properties its kind shows),
  `comparison.groups` lists the groups, and a ranking orders rows within a group only. There is no ranking across
  groups. An `order_by` may also state its `unit`, then ranking only values in it. A value bound by an `edge_as` link
  (a degree of rate control on its `RATE_CONTROL` link) is ranked like a node's.
- **Never assumed.** A value whose context nothing states, or states as `other` or `not_reported`, is left out as
  `missing_context` (a current density with no stated normalization is not taken as geometric). One whose statements
  disagree (its basis says ECSA, its record `geometric_area`) is left out as `incompatible_context` and the validator
  reports it. The exception is an **evidenced conversion**: a value derived or computed (`origin`) by the experiment
  its `produced_by` names, on another context than its record's (a potential converted from Ag/AgCl to RHE by a stated
  Analysis), keeps its own context and may enter that context's ranking; nothing is converted by the query.
- **Denominators.** A value whose `normalized_by` names a value that is not reported, or that the view withholds, is
  left out as `missing_context`. One divided by a one-sided bound is compared as reported (a rate divided by at most
  30 µmol/g of sites is at least the quotient, `bound: lower`; the validator warns when it does not say so). A row
  compared on a denominator whose own `origin` is `assumed` is named in `limitations`, and the row's `compared` gives
  the denominator's record, path, origin and bound.
- **Turnover frequencies** (scale-catal 0.6.0) are used as reported, with how they were calculated: what each is
  divided by (`normalized_by`) and, in its `basis` or `definition`, what was counted as sites and how. Rates of one
  product per exposed atom, per site of a kind and per atom are compared with one another, each row showing its basis
  and denominator, so a reader sees how each was calculated; none is left out for its count. The validator warns about
  one that does not say how it was calculated. CQ-15 shows five rates of one methanol rate side by side.
- **Computed energies** (scale-catal 0.7.0) are compared by kind (a total electronic energy, a reaction or adsorption
  energy, an enthalpy, a free energy, an elementary activation energy or activation free energy), by the reaction or
  step they are the energy change of (`process`: the record its target names, or the step that holds it, whose
  participants are the reference states), by the computation's `level_of_theory` and by its `charge_treatment`
  (constant charge or constant potential). The last two are read from the value's **producer**: the experiment its
  `produced_by` names, then the experiment that holds it. A value whose producer has no level of theory (a measurement,
  a fit) is compared apart from computed ones, never left out; a computed value whose producer does not state its
  level of theory is left out as `missing_context`, and says so (`its producer … states its level_of_theory as not
  reported`), and so is one that names no reaction (`its unresolved_target … names no process`). A value whose
  producer states no charge treatment is compared with the values that state none (`charge_treatment: not stated`), a
  group of its own, as the contract has said since it was added (`unstated: group`, scale-catal 0.7.0); the tools
  left such a value out as `missing_context` until they were fixed, whatever version a document pins, and now group it
  under every version that has the contract. A constant-charge value converted to constant potential by a stated Analysis (an evidenced
  conversion) is compared with constant-potential ones. What the producer states of its dispersion, `hubbard_u`, spin,
  solvation, temperature, pressure and potential is shown (`compared` … `shows`), never grouped by; a group whose
  values state one differently is named in `limitations`. An apparent activation energy is compared by its product;
  a degree of rate control by its product, showing the temperature and pressure of its run. CQ-23 to CQ-26 run on the
  computation example.
- **Catalysis subdomains** (scale-catal 0.7.1): a transport criterion is compared by the criterion its `basis` or
  `definition` names (`transport_criterion`: Weisz-Prater, Mears, Carberry, Anderson; one that names none is left out
  as `missing_context`), and a Mears criterion also by the transport it judges (`transport_mode`: external or internal
  mass transfer, heat transfer to, in or across the particles); an effectiveness factor by whether it is internal or
  overall, a Thiele modulus by its length and form; an energy consumption by the energy it counts and its boundary
  (`energy_input`, `system_boundary`). An enzyme activity per time (U, kat), per mass (U/mg) and per volume (U/mL),
  like an energy consumption per amount (kJ/mol) and per mass (kWh/kg), are kept apart by their units; a turnover
  number is never compared with a turnover frequency. Each is compared by the species it counts. CQ-27 and CQ-28 run
  on the area example.
- **Transients and fitted constants** (scale-catal 0.7.3): a surface residence time, an amount of surface
  intermediates, a phase delay and a response time constant are compared by the species they are of (their target).
  A phase delay is also compared by what its analysis measured it against (`phase_reference`: the stimulus, or the
  response of another species, then also by `phase_reference_species`), the period it was read at
  (`modulation_period`) and the harmonic (`demodulation_harmonic`, those that state none together): a lag behind the
  stimulus and a lag behind another response, or lags at two periods, are never compared (a period by its exact
  number and unit), and a delay whose analysis states no reference, no period (or one not measured), or no species
  for the response it is measured against is left out as `missing_context`, as is a delay recorded on the test
  itself, with no analysis to say what it was measured against (`without_property: unstated`).
  An elementary step's activation energy also shows how the fit that produced it treated the reactor (`reactor_model`,
  read from the producer, as dispersion is shown for a computed one): constants fitted to one data set as plug flow and
  as a differential reactor stay in one group, each row showing its treatment, and the limitations name the group as
  mixing treatments, so that a reader compares them knowingly. A fitted value states how its
  interval was obtained (`interval_method`) and whether the data determined it (`identifiability`), so that a plan can
  keep only the identifiable ones (`where: [{var: …, prop: identifiability, op: eq, value: identifiable}]`). CQ-31 to
  CQ-33 run on the transient example.
- **Basis.** On a kind whose contexts read the value's `basis`, a scientific filter states `context`, not `basis`
  (a plan error otherwise), and a value's basis is read through the contexts. A turnover frequency's basis says how it
  was calculated and is read, never compared as text. On any other kind the basis is compared as text, as in an
  ordinary plan.

```yaml
question: Which current densities have compatible area bases and potential references?
comparison: scientific
match: {label: CatalyticTest, as: test, where: [{prop: current_density, op: exists}]}
return: [test.name, test.electrode_potential, test.reference_scale, test.current_density, test.current_normalization]
order_by:
  - {var: test, prop: electrode_potential}                  # grouped by unit and reference scale
  - {var: test, prop: current_density, context: {current_normalization: geometric_area}}   # checked: geometric only
```

The answer's status follows the usual rule: rows left out only for their context make it `missing_context`. `coverage`
gains `comparison` (the mode, the number of groups, the values left out for their context by reason) and `limitations`
say how many groups there are and why values were left out. An ordinary plan is unchanged; when its numeric filters or
ranking compared values on several contexts (or on none stated), a limitation names them and points here. Competency
question CQ-06 (`domain/competency/cq-06-comparable-current-densities.yaml`) runs this on the public comparison example.

## Results

A result is identified by more than its record: its metric, its product, the assay that measured it, its phase and
its interval (core/graph/README.md, "Result entries"). A plan binds **one result per row** with an `entries` step,
and every filter, returned value, ranking and evidence item on that variable is then that result's:

```yaml
question: Which methanol yields were measured, by which assay and in which phase?
match: {label: CatalyticTest, as: test}
steps:
  - {from: test, entries: [result_values, yield], kind: product_yield, as: result}   # one row per yield
  - {from: result, field: target, to: ChemicalSpecies, as: product,
     where: [{prop: formula, op: eq, value: CH3OH}]}
  - {from: result, field: produced_by, to: Experiment, as: assay, optional: true}
where:
  - {var: result, prop: value, op: ge, value: 30, unit: "%", basis: carbon}
return: [test.name, result, result.phase, assay.name, product.name]
evidence: true
```

- **`entries`** names a value property of a node variable (`result_values`, a per-product list such as
  `faradaic_efficiency`, a map such as `results`, a scalar such as `yield`), or a list of them; `kind` keeps the
  entries of those quantity kinds (the property's binding, else the entry's Variable's `quantity_kind`), so
  `kind: product_yield` never binds a selectivity or a conversion. A filter on the bound variable reads `value` (the
  value object itself, compared in its unit as any value is), `kind`, or a field of the value (`phase`, `stream`,
  `basis`, `status`, `unresolved_target`, `id`, …). The row's `bound` names the entry as a record_ref (`record`,
  `path`: `/result_values/<id>`) with its `kind`.
- **`field`** follows a field of a bound entry that names a record (`target`, `variable`, `produced_by`, `calibration`,
  `ref_value`, `normalized_by`) and binds it, of the label `to` names only: a Source never binds as a `ChemicalSpecies`.
  An entry whose product the source does not identify (`unresolved_target`) is left out of a step that follows its
  target, counted as `unresolved_target`, never taken for one species.
- **Evidence.** A row cites the evidence items its bound entry names (`evidence_ids`), labelled with the entry's
  variable and `entry` path, and never an item of its record that only other results cite; an item no value cites
  stays the record's. The assay's evidence comes with it when a field step binds it. A value imported from a table (`scale data add`) cites its cells: each
  item names its Dataset and its `dataset_cell` (column and row key), and its quote is the cell's text
  ([data.md](data.md)).
- **Repetition.** Two results of one record that nothing tells apart (one variable, target, producer, phase, stream,
  basis, definition and normalization) are an ambiguous repetition: an ordinary answer returns both, each row flagged
  (`ambiguous_repetition`), and a scientific comparison leaves them out (counted in `coverage.comparison.left_out`).
  They are never averaged. Results told apart by their assay, interval or phase are distinct rows.
- **Scientific comparison.** A bound entry is read under its contract like any value (its property's, else its
  Variable's), with its record's siblings; a filter in a unit of another dimension than the entry's kind leaves that
  entry out as `incompatible_unit` (entries of several kinds may be bound) rather than stopping the plan.

Competency questions CQ-01 (ammonia's Faradaic efficiency, never hydrogen's), CQ-07 (a methanol yield, never a
selectivity) and CQ-08 (Faradaic efficiencies by product, phase and assay) bind results this way.

A value's `normalized_by` may name a link: a turnover frequency's site count is a value on the `HAS_SITE` from the
state the sites were counted in. A field step follows it into that link when it names the link's type and which end
it binds (scale-catal 0.6.0):

```yaml
steps:
  - {from: test, entries: result_values, kind: turnover_frequency, as: tof}
  - {from: tof, field: normalized_by, link: HAS_SITE, end: source, to: CatalystState, as: counted_in, edge_as: count}
  - {from: tof, field: normalized_by, link: HAS_SITE, end: target, to: ActiveSite, as: site}
  - {from: test, edge: IN_STATE, to: CatalystState, as: measured_in}
return: [tof, measured_in.name, counted_in.name, site.name, count.site_inventory, count.exposed_metal_count]
```

`link` names the edge type (its specializations count), `end` the end `as` binds (`source` or `target`), `edge_as`
binds the link for filters and returns, and `edge_where` filters it; the row cites the link's evidence. An entry whose
`normalized_by` names a node, a link of another type or nothing is left out of the step with its reason
(`names_a_node`, `names_another_link`, `not_curated`), and a field step without `link` that meets a link is left out
as `names_a_link`. CQ-15 follows rates to their site counts and shows when a count was made in another state than the
rate.

## Paths into maps and lists

A filter's `prop` and a `return` field may address an entry of a map or a list of values:

| path | addresses |
|---|---|
| `results.methanol_yield` | the map entry with that key |
| `levels.0` | the list entry at that position |
| `results.*` | every entry |
| `results.*[target=ex:t/species/co]` | the entries whose value refers to that record (`value.target`) |
| `levels.*[variable=ex:t/variable/p]` | the entries whose value names that variable (`value.variable`) |
| `result_values.meoh_yield_gc` | the list entry with that `id` (a result entry is named so) |
| `result_values.*[variable=…][target=…][produced_by=…]` | the entries with every one of these fields (also `calibration`, `phase`, `stream`, `id`) |
| `selectivity[target=…]` | a single value, if it refers to that record |

Filters on one path that selects entries are held by **one entry together**: `results.*[target=…] ge 70` and
`results.*[target=…] le 50` hold only for a record with one entry meeting both, never for two assays meeting one each,
and returning that path gives the entries that held them (and the row cites their evidence, below, "Results"). A
filter on several entries holds when one of them passes and fails only when every one of them fails.
When none passes and one cannot be compared (not reported, withheld, in another unit, a one-sided bound),
the record is left out with that entry's reason (`missing_context`), never taken as failing: an entry that
fails never hides one that might pass. A record with the map but no entry that the path selects is left out
with `no_matching_entry`, and a returned path that selects none gives the same reason. A numeric filter on a
whole map or list of values (`energy_yield ge 0`) is a plan error: name its entries (`energy_yield.*`). A
returned path gives the entry it names, or the entries it selects (by key for a map, in order for a list).
`exists` holds when one selected entry is there and `missing` when none is; neither can be decided on a
value withheld from the view (`withheld`), which is left out with that reason. Put the species, product or basis of a value
in its `target`, `basis` or `variable` rather than in the key when curating: a key such as
`selectivity_co_250c` can be found only by its spelling.

## Second-hand evidence and source kinds

Every evidence item carries its source's `source_kind` (article, patent, thesis, preprint, report;
`dataset` for a Dataset) and `source_peer_reviewed` (as recorded; `null` when the graph does not say).
An item whose `evidence_type` is ECO:0000033 (author statement supported by traceable reference: the
source reports another work's result) or its child ECO:0000304 carries `second_hand: true`. A row whose
evidence is all second-hand carries `second_hand` (`cited_by`, the citing sources, and a note:
"second-hand (cited by …)", naming each source by title when the whole document is public and by id
otherwise). `own_work_only: true` leaves such rows out, with the reason
`second_hand_only` and the sources. Like a row resting on a retracted source, it is left out on purpose,
not for missing context.

## Optional variables

A filter on an optional variable that found nothing holds for `missing` and fails for every other op,
so a plan can ask for what has no link of a kind: bind it optionally and filter
`{var: notice, prop: id, op: missing}` ("the tests whose source no notice reaches"). Before this was
fixed (2026-10-06), such a filter dropped every row. A `where` filter names a variable that `match` or a
step declares; any other name (a misspelling) is an error, not a filter that every row passes.

## Joins, paths, patterns and groups

A question that reasons across records (one that closes a loop, follows a chain of any length, asks what is not
there, or counts) is one plan, not several plans read side by side. Each construct keeps what a row already carries:
its records, the links it cites and what was left out by reason.

```yaml
question: Which claims are about a catalyst that the test supporting them used?
match: {label: CatalyticTest, as: test}
steps:
  - {from: test, edge: SUPPORTS, to: Claim, as: claim}
  - {from: test, edge: USES_CATALYST, to: CatalystSample, as: sample}
  - {from: sample, edge: HAS_FORMULATION, to: Catalyst, as: catalyst}
  - {from: claim, edge: ABOUT, to: Catalyst, as: catalyst}    # catalyst is bound: the claim's must be the test's
group_by: [claim]                                             # each claim once, however many rows reach it
```

- **Alternatives and either direction.** A step's `edge` may be a list (`edge: [SUPPORTS, TESTS, CONTRADICTS]`:
  a link of any of them, each with its specializations) and its `direction` `both` (a link either way, for a relation
  that has no direction of its own: `COMPETES_WITH`, `COMPARED_WITH`, `PRECEDES` read backwards and forwards). A step
  with alternatives takes no `edge_where` on a property only one of them declares.
- **Joins.** A step whose `as` names a variable already bound keeps a row only when the record it reaches is that
  variable's: a pattern that closes on itself (a feed species that is also a component of the test's catalyst, a
  comparison between two catalysts of one source). An optional join keeps the row as it is when it finds nothing.
  Only an edge step joins.
- **Comparing two records.** A plan-level filter `{var: a, op: same | differs, other: b}` keeps the rows whose two
  variables bind the same record, or two different ones (a control that used another sample than its test); `{var:
  a, op: before, other: b}` keeps the rows whose `a` record's id sorts before `b`'s, so that each unordered pair (two
  co-authors, two compared catalysts) is listed once; a row whose variable is unbound passes none of them.
- **Paths of any length.** `hops` on an edge step follows its edge type (and the types that specialize it) several
  times in its direction: `hops: 3` exactly three links, `hops: {min: 1, max: 20}` one to twenty, `{min: 1}` one to
  32 (at most 256). Intermediate records may have any label, or the one `via` names; `to` and `where` apply to the
  record reached. Each record reached is bound once, with the links of the first, shortest, walk that reaches it,
  cited as a one-link step's link is; the row's `paths` gives its number of links and the records passed. A walk may
  pass a record twice, so a step from `u` with `as: u` and `hops: {min: 1}` finds the records on a loop (a recycle
  stream). A walk cut at its max with records further along is named in `limitations`. A path step takes no
  `edge_as` or `edge_where`.
- **Patterns: what is there and what is not.** A pattern may list alternatives, `{from: x, exists: {any: [[steps],
  [steps]]}}` (or `absent: {any: ...}`): a match in any alternative is a match, and when none matches but one could
  not decide, the pattern is undecided, never a no (each alternative sees the variables bound before the pattern, and
  none sees another's). `{from: x, exists: [steps]}` keeps the rows whose steps, run from
  the row, match; `{from: x, absent: [steps]}` the rows whose steps match nothing. A pattern binds nothing in the row:
  its variables are its own, its records are not cited (bind them with ordinary steps to cite them), and a step of it
  that names a variable bound outside closes on that record, so "a claim about no catalyst its test used" is an
  `absent` pattern that ends on the outer `catalyst`. Its steps may filter, follow paths and nest patterns. An
  absence is decided only when every comparison the pattern needed could be made: a row whose pattern found nothing
  because a value it compares is missing, in another unit or a one-sided bound is left out with the reason
  `absence_undecided` (and an `exists` that could not decide counts as `rows_not_evaluated`), so the status is
  `missing_context`, never an absence the graph does not show. A pattern is undecided when any candidate on the way
  could not be compared, even when another candidate passed that step and failed later, and an undecided pattern
  nested in another leaves that one undecided too. A match whose added links and records rest only on retracted or
  withdrawn sources does not count, as such a row is left out (`include_retracted: true` counts it), and so do the
  other rules a row follows: under `published_before` a match citing a source of that year or later does not count
  and one with no dated source leaves the pattern undecided, under `own_work_only` a match resting only on
  second-hand evidence does not count (each named in `coverage.pattern_matches_not_counted`); matches that bind
  the same records are one. A step starts from a variable bound where it stands: a pattern sees what is bound before
  it and keeps its own variables, so two sibling patterns may each bind `v`. What is absent in this graph may be reported
  elsewhere, or not curated.
- **What a result holds.** Every result says whether it gives rows or groups (`result_kind`) and how many it
  matched and returned (`returned: {kind, matched, returned}`; a grouped one also the rows it grouped): a plan's limit
  that kept fewer than it matched is named in `limitations`, and the answer is incomplete until the plan runs with a
  larger limit. The model view pages groups as it pages rows (`counts.groups_matched`, `groups_returned`,
  `page.next`).
- **Groups.** `group_by` (variables, or `variable.property`) turns the rows into groups, one per distinct key: the
  result's `groups` give each group's `key`, the `names` of its records, its `rows` and every `aggregate`, and, with
  `evidence: true`, the `evidence_sources` its rows cite, their `evidence_source_count` and the
  `earliest_source_year`. Aggregates (`fn`, `as`):
  `count` (rows: one per combination of the records bound, so a test with two components counts twice),
  `count_distinct` and `collect` (a variable's distinct records; collect lists up to 200 and gives the total),
  `min` and `max` (a property's smallest or largest number over the group's distinct records, with the record it
  comes from: a plain number such as a source's `year`, or a value in the aggregate's `unit`, compared as a filter
  compares one: spelled as written, never converted, a one-sided bound never read as its number, a range read at its
  lower end for min and its upper end for max, what was left out counted by reason in the group's `left_out`).
  `having` filters groups by an aggregate with a number (`{prop: sources, op: ge, value: 3}`; a group whose
  aggregate has no value is neither kept nor failed but listed in `groups_not_evaluated`, and the status is
  `missing_context` when no group is left), `order_by` orders them by an
  aggregate or a key, and `limit` limits them. A grouped plan returns `groups` and `group_count`, not rows; with no
  aggregate, it lists each key once (distinct). A limit that would cut through groups tied on the `order_by` values is
  named in `limitations`; `limit_ties: true` keeps every group of the tie (`returned.tied_at_limit`), so a top 5 never
  drops a group that has the same count as the fifth. Group keys and aggregated properties are checked against the schema
  (an undeclared one is a `schema_gap`); `min` and `max` read only the entries a row's filters selected. With
  `evidence: true`, a group names the publication status of a retracted or corrected source it rests on
  (`source_status`) and counts its second-hand rows; for locators and quotes, run the plan without `group_by`. A
  federated query and a TRACE-AI crosswalk take no `group_by`. Counts are of records curated in this graph: a count of sources is not
  a count of independent works. A `comparison: scientific` plan groups its rows by unit and context itself and takes
  no `group_by`.

```yaml
question: Which components appear in the catalysts of tests from at least 8 sources, and since when?
match: {label: CatalyticTest, as: test}
steps:
  - {from: test, edge: USES_CATALYST, to: CatalystSample, as: sample}
  - {from: sample, edge: HAS_FORMULATION, to: Catalyst, as: catalyst}
  - {from: catalyst, edge: HAS_COMPONENT, to: ChemicalSpecies, as: species}
  - {from: test, edge: REPORTED_IN, to: Source, as: source}
group_by: [species]
aggregate:
  - {fn: count_distinct, var: source, as: sources}
  - {fn: min, var: source, prop: year, as: first_year}
having: [{prop: sources, op: ge, value: 8}]
order_by: [{prop: sources, desc: true}]
```

## scale ask

`scale ask <graph> "<question>"` (`scale_ask`, `scale call ask`) answers one question in a fixed loop of a few model
calls, on this executor: code gathers the context (an evidence search for the question, a digest of the labels,
properties, units and links the graph uses, and the closest worked plans), the model writes one plan, `scale graph
query`'s executor runs it, and a plan that fails or returns no rows goes back with `scale graph explain`'s diagnostics
(at most `--max-revisions` times; `--depth thorough` gives more context, more revisions and a second retrieval route
before an absence). The answer is written from the rows and checked by code
([answering.md](answering.md#scale-ask)). The plans it runs are ordinary plans: the result shows each one, so it can
be rerun with `scale graph query`.

The loop is also a set of model-free steps (`scale.ask.prepare` and `scale.ask.step`, the agent tool `scale_ask_step`)
for a caller that calls its own model; the graph explorer answers a question with a reader's own key this way, the steps
in its worker and the reader's provider called from the page between them. Neither the toolkit nor the explorer needs a
model package; only the command line's default client does.

## Graph computations

A plan reads records and their values; a **graph computation** reads only how records are linked. `scale graph compute
G --op OP [--params JSON] [--format json|summary] [--public | --as ID] [--date D]` (the agent tool
`scale_graph_compute`, `scale call graph_compute`; `tools/graphcompute.py`) runs one operation of GRAPH
(`graph-runtime-sci`, contract `graph-runtime/v0.2`) on a document: reachability, typed, regular, shortest, k shortest
and bottleneck paths, patterns, Datalog, support and derivation, components, biconnectivity, dominators, critical
paths, flows and matchings, incidence and flux modes, personalized PageRank and the rest of its operations, with
parameters as GRAPH names them (`sources`, `targets`, `scope` as `[[LINK_TYPE, forward|reverse]]`, `costs`,
`limits`, ...).

```bash
scale graph compute graph.json --op shortest_path --format summary --params \
  '{"sources": ["ex:test/1"], "targets": ["ex:species/meoh"],
    "scope": [["OF_REACTION", "forward"], ["HAS_PARTICIPANT", "forward"]],
    "costs": {"by_relation": {"OF_REACTION": 1, "HAS_PARTICIPANT": 1}}}'
```

- **What it computes on.** Each record is a node typed by its label and the label's ancestors in the schema the
  document pins (a type constraint on `Sample` matches a `CatalystSample`); each link is an edge of its link type,
  and a scope on a link type also follows the link types that specialize it (`EXAMINES` follows `USES_CATALYST`,
  `OF_REACTION` and `CHARACTERIZES`). The schema's whole vocabulary is declared, so a link type no record uses is an
  empty, complete answer. The projection is bound to the document's `graph_sha256`, the schema version and its spec
  digest, its access and the view, so its identity changes with any of them.
- **What it returns.** GRAPH's result as its contract writes it (`graph`: `status` completed, interrupted,
  unsupported, failed or stale_snapshot; the normalized request, the answer, its limitations and a reproducible
  `result_id`), `verified` (what GRAPH's `verify_result` finds wrong with the answer against the records: nothing,
  when it checks out) and `witnesses`: every record the answer names, with its label (or link type), name, a link's
  ends and its evidence items (source, locator, kind, and the quote as the document holds it). An operation GRAPH does
  not provide is its `unsupported` result, with GRAPH's message. The same document, schema, view, operation and
  parameters give the same result.
- **Access.** With `--public` or `--as ID` (the tool's `viewer`, `[]` for the public) the computation runs on the view
  `scale graph filter` makes for that reader: a record the reader may not see is not in the graph, so no witness,
  count or ranking names it or depends on it. Without one it runs on the whole document, and the result goes only
  where the whole document may go (its `access`, as a query's).
- **Plan `hops` or a computation?** A plan's `hops` follows chains of links while it reads values, filters and evidence
  in one answer: use it for a question about what the sources report. A graph computation answers questions about
  the graph's shape that a plan cannot state: the cheapest or k cheapest routes under stated costs, what every route
  passes through (dominators), components and cut points, flows, rankings around a record, Datalog closures. Its
  answer is a connection in the graph, never a finding: cite the witnesses' evidence, as a row's.
- **One graph.** A computation runs on one document; it takes no `--graph` (several graphs) and refuses one.
- **The pin.** SCALE depends on `graph-runtime-sci` at exactly one version (`pyproject.toml`), and refuses to run
  under another: moving to a new version is a change of its own, with its tests.

## Grounding and plan diagnostics

Before a plan is written, `scale graph ground <graph> "<name>"` (`scale_ground`) says what a name stands for: candidate
records, each with the rule that matched it (its id; its formula as printed, case included, so CO is never Co; its name;
an alias, zinc oxide for ZnO; the words of its name; or, with `--element`, every record whose formula holds the element
or whose name names it: chromium in any compound), the most linked first within a rule, with its label, formula and link
types. `ambiguous` says that several records match equally: they are different records (two species named zinc oxide,
CuO and Cu2O for copper oxide), chosen by their links and label or asked about, never merged. It also names the schema
concepts the words name: labels with the labels they include (Instrument includes ProcessUnit and Reactor), edge types
(poisoned: INHIBITED_BY) and vocabulary values (promoter: a role of HAS_COMPONENT), each with how often the document uses
it.

After a plan is written, and always before an empty or small answer is read as an absence, `scale graph explain <graph>
<plan>` (`scale_explain`) diagnoses it on the document: a step whose link the graph never makes from that label (with
the labels it does reach, a parent label covering them, a reversed direction, or a two-step route the graph uses, such as
Catalyst <-HAS_FORMULATION- CatalystSample <-USES_CATALYST- CatalyticTest), a `to` that keeps only some of the links, a
typo in a label, edge or property, a vocabulary value the schema does not hold (and the values it does), a unit no value
is in (the units in use, a near spelling, `convert: true` where it applies), an id the graph does not have, a key the
engine does not read, and the rows each stage kept. Its suggestions are never applied: narrowing or widening a question
is a decision, and a plan is never weakened until rows appear.

Before writing that something is not recorded, `scale graph profile <graph> --label L` (or `--edge E`, or `--plan PLAN
--var x` for the records a plan binds; `scale_profile`) shows what those records hold: every property in use, how many
fill it, the statuses and units of its values, their sub-fields (a basis, a note, the reported text) and a few examples,
the evidence they carry (quoted or withheld, never the quotes) and their links. The notes on comparison links, a basis
on a space velocity or a date in a source's description are found there before an answer says there is none.

## Retracted and corrected sources

A source's publication status is derived from the notices recorded in the graph, never typed by hand
(`tools/lifecycle.py`): a `RETRACTS` link from a notice Source makes it `retracted`
(`partially_retracted` with `scope: partial`), and an `UPDATES` link makes it `withdrawn`, `expression_of_concern`, `corrected` or `updated` by its
`update_type`. Without a notice it is `current_or_unknown`: current, or nobody has looked
(`status_check` says who looked, when and how).

- Every returned evidence item carries `source_status`. For a partial retraction recorded record by
  record (a retracted Dataset that `INCLUDES` the records), an item also carries `retracted_in_dataset`
  when the dataset comes from its source (the Source the dataset is `REPORTED_IN` or cites; failing
  both, the one Source the same notice retracts in part): only that evidence is retracted, and the
  record's evidence from any other source still stands, even one the notice corrects or retracts in part. Each dataset retracts only the evidence from its own sources; a record that a
  retracted dataset includes without citing any of that dataset's sources rests on the dataset itself.
- A row whose evidence rests only on retracted or withdrawn sources (or evidence retracted with a
  dataset) is left out by default: it goes to `excluded` with the reason `rests_on_retracted_source`,
  the `sources` that are themselves retracted and, apart, the retracted `datasets`, and `limitations`
  says how many. `include_retracted: true` in the plan keeps such rows, their evidence labelled.
- A retraction never deletes a record and does not make a finding false; it removes its support.
  The validator flags the same records (`rests_on_retracted_source`,
  `partially_rests_on_retracted_source`), and the kg-bundle export marks them (`source_status`).

A graph that records no notice answers exactly as before, apart from the `source_status` of each
evidence item.

## Result

Every result carries:

- the plan, the queried graph's id, its schema version and the digest of the document;
- `rows`: the records bound, the returned values as reported, a `second_hand` note for rows resting only on second-hand evidence, and (with `evidence`) the evidence
  items with their sources, years, publication status, kind and peer review. A row carries no access of
  its own;
- `access` (`level`, `note`), the same for every result, `schema_gap` included, and failing closed: the
  least open effective stewardship found anywhere in the queried document, its header
  (`graph.stewardship`) and every node and link, whether or not a row shows it (a notice that decides a
  `source_status` or a retraction, a cited source, a dataset, a record no row reaches), read as `scale
  graph filter` reads it (a missing or malformed access is `institution`; an embargo is read on the
  plan's `as_of`, an ISO date `YYYY-MM-DD`, or today, whichever is earlier, which the note then names;
  today is the earlier of the local and the UTC date, the one clock `scale graph filter`, `scale graph
  search` and the exports read embargoes by:
  it counts as lapsed only when it has lapsed on both, so a later `as_of` never opens an embargo still
  in force, and an `as_of` that is not such a date is a plan error). The note says how many records,
  and whether the header, are less open than public. No part of an answer (a row, a value, a record
  named as left out, a count) is read as more open than the whole document: an answer from a document
  that is not all public goes only where the whole document may go, and a limitation says so and how
  to get a public answer: run the query on the document `scale graph filter --public` makes (or `--as
  <id>` for one reader), whose answers have that view's own access. A view whose reader may not see
  the original header declares the reader's audience in its header (each record keeping its own
  access), so a public view answers `public` when its embargoes have lapsed on the day they are read.
  The limitation never sends a public view back to the filter: on one made before the filter declared
  its audience (it kept the original header) it says to make the view again from the original
  document;
- `excluded`: the first 500 records left out, each once per reason (a record that several rows hold, such
  as a test with two catalyst samples, or that several filters leave out for one reason, is one entry,
  the first filter's), with its reason. The reasons are:
  - a value the plan needs is missing or not comparable: `not_reported`, `not_curated`,
    `ambiguous_in_source`, `withheld` (a value the document queried does not share, as `scale graph
    filter` leaves it: not the source being silent), `not_extractable`, `not_measured`, `not_applicable`,
    `unit_unstated`, `incompatible_unit`, `other_basis`, `not_a_number`, `one_sided_bound` or
    `no_matching_entry`;
  - a row cites a source too late for `published_before`: `cites_later_source` or `no_dated_source`;
  - a row rests only on retracted sources: `rests_on_retracted_source`, unless the plan sets
    `include_retracted`;
  - a row rests only on second-hand evidence and the plan sets `own_work_only`: `second_hand_only`.
- `missing_context`: returned fields that are not reported or not curated, each record's field once
  (however many rows hold the record, and whichever variables bind it: a record that two variables bind is
  listed once, under the first path that returns it);
- `coverage`: what the plan considered, counted in full:
  - `candidates`: the records the match bound;
  - `steps`: each stage's rows in and out, in order (match, every step, where, retracted,
    published_before, own_work_only, text, limit). A step also counts the links or records its filters
    could not evaluate (`left_out_by_reason`, each link or record once per reason) and, when optional, the
    rows it left unbound;
  - `link_types`: the link types traversed;
  - `excluded`: `total`, `listed` and `by_reason`, counted before the 500 cap, each record once per reason
    (records, not rows or filters: the counts never exceed the records the plan reached);
  - `compared_in_unit`: the values a numeric filter compared in its unit, each value once (a record's
    property, however many rows or filters read it);
  - the rows left out for retraction, date or second-hand evidence (`retracted`, `published_before`,
    `second_hand_only`) and the rows returned that rest only on second-hand evidence
    (`second_hand_rows`);
  - `missing_context` (`total`, `listed`);
  - `not_evaluated_in_steps` (`total`, `by_reason`, `rows`): the comparisons the steps' filters could not
    make, summed over the steps, and the rows a required step left out because one of them could not be
    made (no link passed; each step's `rows_not_evaluated`); when no row comes back, those rows make the
    status `missing_context`, the comparisons alone never do;
  - `unfiltered`: the plan narrows nothing (no filter, no text, date or own-work rule, no step a row
    must find), so its rows are a listing;
  - `filtered_for`, when the document is a view `scale graph filter` made: a value it withheld reads as
    `withheld`, but a reference it removed (a ref, a ref-list entry, a map entry keyed by a withheld id)
    is simply not there, so a limitation says that the absences read as `not_curated` or
    `no_matching_entry` may be withheld.
- `limitations`, among them that an absence is an absence in this graph, not in the literature, what
  was left out by reason, the values compared by number, unit and stated basis alone, second-hand rows, a listing, a filtered document, an
  `order_by` that sorted values in several units, and an access that is not public;
- `status`: `answered`, `no_matching_record`, `missing_context` or `schema_gap` (the plan names a
  label, edge or property the schema does not declare; `schema_gaps` lists them).

`--format markdown` prints the access (and its note when it is not public), the rows, the second-hand
notes, the evidence with each source's kind, and the coverage.

A numeric filter (`eq`, `ne` and `in` with numbers included) compares only values in the unit it states, spelled
the same, and on the basis it states, unless it asks for conversion: `convert: true` also compares a value in another
unit of the same quantity, converted exactly (temperature: K, °C, °F; absolute pressure: Pa, kPa, MPa, bar, mbar,
atm, Torr, mmHg, psi; time: s, min, h, d), so `temperature lt 250 °C` with `convert: true` finds 500 K too. The row
returns the value as reported, and the coverage counts the conversions made (`converted`, by unit pair). Nothing else
is converted: no gauge pressure (`barg`, `psig`, or a value whose definition, basis, reported text or note says
gauge), no basis, no unit read from a reported text, and no other quantity; an `order_by` sorts the numbers as
reported.

```yaml
where: [{prop: temperature, op: le, value: 250, unit: °C, convert: true}]
```

## Querying across graphs

One plan can run over several documents (a public commons and a project's private graph, say) without merging them,
on disk or in memory (`tools/federation.py`):

```bash
scale graph query --graph public=commons.json --graph private=project.json plan.yaml --identity-map refs.json
scale graph search --graph public=commons.json --graph private=project.json "copper zinc methanol" -k 10
```

From Python or an agent host, `scale_query` and `scale_search` take `graphs: [{alias, path}, ...]` (or `{alias,
document}`; optionally `spec_sha256`) and `identity_map` (an object or a path) instead of `path`. A call with one
document and no `graphs` is unchanged.

- **Each graph on its own.** Every document is read under the schema version it pins (`pgraph.spec_for`). Each graph
  in the result (`graphs`) states its alias, `graph_id`, `schema_version`, the spec digest of that version
  (`spec_sha256`), whether it is the digest this repository records for the version (`spec_verified`, README.md's
  table), its `graph_sha256`, its status, its row count and its own `coverage` and `limitations`. A caller who binds
  a graph to a digest (`--spec-sha256 ALIAS=SHA256`, or `spec_sha256`) gets `spec_mismatch` for another one, never a
  read under it. A version the tools do not hold, or none pinned, is `unsupported_version` (never the head by
  default), a file that cannot be read or a malformed graph `unavailable`,
  and a plan a graph's schema cannot express that graph's `schema_gap`: the other graphs still answer, and the answer
  is `partial` (`partial_graphs`), with an absence in those graphs unknown, not `no_matching_record`. Nothing is
  migrated or read under another version.
- **A tagged union.** Every row carries `graph`, `graph_sha256` and `row_key` (`<alias>/<n>`); so does every record
  left out and every missing field. A record is identified by its graph and its id: two graphs that use one id do not
  share a record by it (CURIE prefixes are not a guarantee of uniqueness).
- **Joins only through an identity map.** Shared reference records (ChemicalSpecies, ProductLump, Reaction, Variable,
  Source, Method) are identified across graphs by an evidenced identity map:

  ```json
  {"identity_map": 1, "mappings": [
    {"id": "species-co",
     "records": [{"graph": "public", "record": "ex:pm/species/co"}, {"graph": "private", "record": "lab:species/co"}],
     "evidence": [{"basis": "the same formula (CO), charge (0) and InChIKey"}]}]}
  ```

  A mapping without evidence, naming a record that is not in its graph, a graph twice, records of different labels, or
  a label that is not a shared reference record (a sample, a test or a catalyst: a catalyst's formula does not
  establish a specimen's identity) is refused, with its reason (`identity.refused`). A mapping whose records disagree on
  what defines them (a species' formula, composition, charge or isotopic label, a charge stated in one graph only; a
  reaction's direction and participants with their roles and coefficients, compared through the mapped species; a
  variable's scale, kind and unit) is an `identity_conflict` and is not used. One id in two graphs whose definitions
  differ is an `identity_conflict` too (`kind: equal_id`), and the rows that bind it carry `identity_conflict`:
  neither definition is ever taken for the other. A plan's `join` steps pair rows across graphs only through the map:

  ```yaml
  join:
    - {var: product, graphs: [private, public], as: same_product}
  ```

  `joins` lists, per mapping, the rows of each graph whose variable binds one of its records (grouped by mapping,
  never a cartesian product) among the rows returned (`over_returned_rows_only` when the limit cut some); equal ids
  that no mapping names are counted (`equal_ids_not_mapped`), never joined. Two mappings that name one record are
  both refused (`mapped_twice`), and a mapping's records are compared pairwise. One reaction id in two graphs with
  other participants or coefficients is an `identity_conflict`.
- **Ranking and limits after federation.** `order_by` ranks the rows of every graph together, by the numbers as
  reported; `limit` applies to the union, and `truncated` and `coverage.limit` say how many rows were cut. With
  `comparison: scientific` each graph compares its own values under its own contracts first; the union then groups
  rows by unit, kind and context, where a record-valued context (the species an efficiency counts) is the mapping of
  the identity map or else the graph's own record, and where the quantity contract of the kind must be the same under
  each graph's schema. A group with rows of several graphs lists them (`comparison.groups[].graphs`); nothing is
  ranked across groups. Each row keeps its graph's own group as `graph_comparison_group`.
- **Access is the intersection of the audiences.** The answer's `access` (`basis: intersection`) has the least open
  `level` of every consulted graph (each read as for one document: the whole document, its header and every record,
  whether or not a row shows it; a graph that could not be read counts as institution), `requires` every audience a
  graph's records require (a project, the contributing institutions), and `disjoint` when the graphs name audiences
  with no reader in common as far as they say (two projects, institutions with none in common). The answer, a count
  or a record named as left out included, goes only to a reader every graph admits; a membership one graph states
  never opens another graph's records, and an answer resting on a private graph is never relabelled public. For a
  wider answer, query the views `scale graph filter` makes for that audience.
- **Search.** `scale graph search --graph ...` searches each graph's evidence with its own index (the one beside it,
  else built in memory); hits say their graph, are interleaved by their rank within their graph (the scores of
  separate indexes are never compared) and `k` applies after federation (`truncated`); the access is the
  intersection.

## The design matrix

`scale data matrix` turns a plan's answer, over one graph or several, into a typed table for experiment-design and
Bayesian-optimization agents, under a contract (`tools/designmatrix.py`):

```bash
scale data matrix --graph public=commons.json --graph private=project.json --plan plan.yaml \
  --contract contract.yaml --identity-map refs.json --out matrix/
```

```yaml
contract: 1
name: co2rr-co
row: {var: fe, interval: assay.name}         # one row per record (or result entry) the variable binds
runs: {include: [completed, failed]}         # run statuses kept (default: completed); failed runs stay
features:
  - {name: potential, path: test.electrode_potential, type: quantity, unit: V,
     context: {potential_reference: rhe}, bounds: {lower: -1.5, upper: 0}}
  - {name: control, path: test.control_mode, type: category}
outcomes:
  - {name: fe_co, path: fe, type: quantity, unit: "%", objective: maximize}
groups:
  - {name: specimen, path: sample}           # keys for leakage-safe train/test splits
```

It writes `matrix.csv` and `matrix.manifest.json` (canonical JSON), the same bytes for the same inputs:

- **Row identity is explicit**: `row_id` is `<alias>::<record>` (with `#<entry path>` for a result entry), with the
  graph, record, entry, run status and, when named, the replicate and interval. Several plan rows of one identity are a
  pivot; a column must then bind one record or entry among them (`select: {product.formula: CO}`), else the matrix is
  **refused as an ambiguous pivot**. Nothing is averaged, nothing multiplied out; results that nothing tells apart are
  two rows, flagged (`ambiguous_repetition` in the manifest).
- **Columns have roles**: each feature and outcome states its path, type (quantity, number, category, boolean, text,
  record), unit, Variable, context, categories, bounds, objective (maximize, minimize, target) and fidelity, and has
  `__status`, `__lower`, `__upper`, `__uncertainty` and `__uncertainty_kind` beside it. Groups are columns
  `group:<name>`: a record's identity across graphs (its identity-map mapping) or `<alias>::<id>`.
- **Incompatible values are refused, never converted**: a value in another unit than the column's, a quantity whose
  context (read under its own graph's contract, as a scientific comparison reads it) is not the contract's, and a
  column whose values span several contexts (CO and H2 efficiencies, or CO of two graphs not identified by the map)
  refuse the matrix. A value whose context is not stated or contradictory is a typed cell (`missing_context:<name>`,
  `incompatible_context:<name>`), never assumed.
- **Typed missingness**: `present`, `range`, `censored_lower`/`censored_upper` (a one-sided bound, its number in
  `__lower` or `__upper`), `below_detection_limit` (the limit in `__upper`), `not_reported:<reason>`, `not_measured`,
  `not_applicable`, `not_bound` (the plan bound nothing), `failed_run` (an absent outcome of a failed or aborted run),
  `prediction_not_observation` (a value of origin predicted) and `unit_unstated`. No cell is imputed or normalized
  (`transformations` is empty).
- **Observations only**: a proposal (origin hypothesized, or experiment_status proposed or planned), a record a newer
  version REVISES and a run whose status the contract does not include are left out, each with its reason
  (`excluded`); a Prediction is never a row.
- **Provenance**: the manifest names each graph (alias, graph digest, schema version, spec digest and whether it is
  verified), the plan's, contract's and identity map's digests, the table's digest, each row's plan rows and each
  cell's evidence (source and locator), what the query left out by reason (`excluded_by_query`), the grouping keys
  (`split`) and the `access`, the intersection of the graphs' audiences: the table goes only where it admits.

## Writing proposals and results back

An agent's proposals and their results go back into the project's graph as kernel records (`tools/campaign.py`), so
that a campaign stays auditable (TRACE-AI):

- `campaign.propose(doc, design=..., iteration=..., agent=..., proposed_at=..., proposals=[...])` adds each proposal as
  an experiment (`experiment_status: proposed`, `origin: hypothesized`, `record_version: 1`) PART_OF_DESIGN the
  Design with its `iteration`, PROPOSED_BY the agent (`proposed_at`, rationale, acquisition value, the person's
  decision when there is one) and AIMS_TO_TEST a Prediction (`proposed_at`, the variable, the expected value with
  `origin: predicted`), itself PROPOSED_BY the agent and, when a hypothesis is named, DERIVED from it. A proposal
  states conditions only (results are refused); its stewardship goes on its prediction and on every link written for
  it, so a restricted proposal never leaves a public prediction.
- `campaign.record_result(doc, proposal=..., result_id=..., recorded_at=..., status=..., ...)` appends the result as a
  new record of the proposal's label (`origin: recorded`, `recorded_at`, `record_version` one more) that REVISES the
  proposal, which stays as it was proposed; PART_OF_DESIGN the same iteration; REPORTED_IN the run log its evidence
  cites; and TESTS every Prediction the proposal aimed to test, with the outcome and the results it rests on. A
  failed or aborted run is recorded with its reason, never dropped (its TESTS is inconclusive, incomplete data). The
  result takes the proposal's conditions, never its results or evidence: a completed run states what was measured. A
  second result for one proposal and a result recorded before its prediction was proposed (instants compared with
  their offsets) are refused.

The design matrix reads results only, so predictions and proposals never train a model as observations. Record the
matrix a proposal was chosen from (its `sha256` in the manifest) with the agent's version, seed and configuration;
a person's approval of a proposal is a separate decision (`PROPOSED_BY.human_decision`).

## The model view

A full result repeats itself: each row carries every evidence item whole, with its source's year, kind, status and
peer review, the same passage once per record and link that cites it, and every id spells the graph's prefix. A
model that reads the result pays for each repetition. `scale_query` and `scale_search` (the toolkit, `scale call`,
HTTP and MCP) take `view: "model"` to return the same answer with each repetition written once
(`tools/modelview.py`). A tool call that names no view (MCP, HTTP, `scale call`) on one graph gets the model view;
`view: "full"` returns the full result, and `ScaleToolkit(...)` in Python keeps `full` as its default unless built with `compact=True`.
A call across graphs has no model view yet and returns the full result.

```json
{"view": {"name": "model", "of": "query", "version": 1, "legend": "…"},
 "id_prefix": "ex:msyn/",
 "status": "answered", "row_count": 58,
 "counts": {"rows_matched": 58, "rows_returned": 58, "distinct_bound": {"test": 58, "sample": 40}, "sources_cited": 12},
 "page": {"offset": 0, "rows": 25, "of": 58, "next": {"offset": 25, "page_size": 100, "page_chars": 40000}, "how": "…"},
 "columns": ["test.name", "sample.name", "test.temperature", "test.pressure"],
 "rows": [{"bound": {"test": "~10.1021-ie50225a025/test/table1-bzc-305", "sample": "~10.1021-ie50225a025/sample/bzc-no4"},
           "links": ["~10.1021-ie50225a025/link/127"],
           "values": ["pressure-time run, …", "basic zinc chromate, …",
                      {"status": "present", "value": 305, "unit": "°C", "as_reported": "305", "note": "Table I, column (2)"},
                      {"status": "present", "lower": 100, "upper": 280, "unit": "atm", "as_reported": "…", "note": "…"}],
           "evidence": [{"var": "test", "items": "0:E4 1:E5 2:E6"},
                        {"var": "sample", "items": "0:E9"},
                        {"var": "USES_CATALYST", "items": "0:E4"}]}],
 "evidence": {"E4": {"source": "~source/10.1021-ie50225a025", "locator": "p. 3, Table I", "kind": "table",
                     "passage": "10.1021-ie50225a025/p3/5", "quote": "305 127.9 119 115.7 97.2 90"}},
 "sources": {"~source/10.1021-ie50225a025": {"year": 1928, "status": "current_or_unknown", "kind": "article",
                                             "peer_reviewed": null, "title": "…", "doi": "10.1021/ie50225a025"}},
 "access": {}, "excluded": [], "missing_context": [], "coverage": {}, "limitations": []}
```

- **Lossless.** Every row's values (as reported: value, bounds, unit, basis, status, `as_reported`, note), its
  bindings and record ids, the coverage, the records left out and why, the missing context, the limitations, the
  access and the graph's identity (id, schema version, digest) are the full result's. `scale.modelview.expand(view)`
  gives back the full result (a page's rows), and `tools/tests/test_modelview.py` checks it on every competency
  question and on the methanol graph.
- **Evidence once, with its owner.** Each distinct evidence item is written once in `evidence` as `E1` … `En`
  (numbered over the whole result: an id means the same item on every page; a quote (or transcription) two items share is
  written once, `quote_of: E3` / `transcription_of: E3` naming the item that holds it in the same field). A row says whose evidence each item is: per record, `var` (the plan variable, or
  the link type) and `items` (`"0:E4 1:E5"`: item 0 of that record's evidence is E4), with `record` (and `entry`)
  only when they are not the row's binding of `var`, in the full result's order. An item two records cite (a test
  and its link) is one entry, owned by both.
- **Sources once.** `sources` holds the fields every item of a source repeats (`year`, `status`, `kind`,
  `peer_reviewed`), and to name it its shortened `title`, `name` and `doi` from the document. A field that differs
  between items of a source (a partial retraction) stays on the items.
- **Ids.** An id starting with `~` is `id_prefix` and the rest; no prefix is used when a string of the result already
  starts with `~`. Each filter records were left out by is written once in `filters` (`excluded[].filter_ref`).
- **Pages, never truncation.** A page holds the rows from `offset`, at most `page_size` (default 100) and, past its
  first row, about `page_chars` (default 40,000) characters of rows and the evidence items they bring.
  `page.next` holds the arguments that fetch the next page (`null` on the last). `counts.rows_matched` counts every
  match, `rows_returned` the rows the plan's `limit` kept (default 200); when they differ, `not_returned_by_limit`
  says how many and how to reach them (a larger `limit`); `distinct_bound` counts what each variable binds (a record,
  or an entry of one). With `format: markdown` the rendering is of the page's rows.
- **Versioned.** `view.version` is the format's version; `expand` refuses a version it does not read.

A search's model view (`view: "model"` on `scale_search`) drops each hit's id where it is `record#evidence/i`,
moves each source's year to `sources`, and names an `also` entry by its label when its name is the label.

To write a plan a model needs only part of the schema and the graph: `scale_describe` with `checklist: false`
leaves out the curation checklist, and `scale_stats` (or `scale graph stats --label … --property …`) with `labels`
and `properties` keeps only those properties' units and those labels' link patterns.

A plan of the wrong shape (`match: "Hypothesis"` for `match: {label: Hypothesis, as: h}`, a filter given as text, a
`limit` given as text) is an error that says what was expected and shows a plan (`plan shape: …`), never a Python
error.

## Competency questions

The catalysis competency questions (`domain/competency/*.yaml`) are plans with the public
example documents they run on and their expected answer (`expect`: status, row counts, values that
must be returned, records excluded by reason code, counted in full from `coverage`, publication
statuses the evidence must carry). A question
may add `variants`: the same plan with some keys changed and what it must answer then (CQ-05 shows the
default exclusion of a retracted source's row and the `include_retracted` opt-in). `scale domains cq`
runs them; `scale check` re-runs them, so a schema change that changes an
answer updates it in the same pull request.

## Feedback into evolution

`scale gap from-query result.json --out-dir gaps/` converts absences into gaps. Every gap carries the
result's `access`: its record ids, fields and question come from the queried document, so a gap whose
access is not public goes only where that document may go. `scale gap issue` says so in the issue body
and on stderr, and `--submit` refuses it; make the gap from a query of the public view instead, or file
it by hand within the document's audience. A gap that states no access, one written by hand or by a
`scale gap from-query` older than this rule, is read as institution, failing closed: it states
`access.level: public` before `--submit` files it.

| absence | gap kind |
|---|---|
| schema_gap | `missing_concept` |
| a value left out or missing, reason `not_reported` | `absent_source_information` |
| a value left out or missing, reason `ambiguous_in_source` | `ambiguous_source_information` (review the source or ask the authors; keep every variant) |
| a value left out or missing, reason `not_curated` | none (curation backlog; in a filtered document, possibly withheld: see `coverage.filtered_for`) |
| a value left out or missing, reason `withheld` or `not_extractable` | none (the source reports it; this view does not share it, or it could not be extracted) |
| a value left out or missing, reason `not_measured` or `not_applicable` | none (the source says it was not measured, or that the property does not apply) |
| a value left out as `one_sided_bound` (a bound, or a value below its detection or quantification limit), or for its unit or basis | none (the source states it; the filter cannot compare it) |
| no_matching_record | `missing_source_coverage` |

## Presenting results

A generated explanation presents the retrieved evidence; it does not replace it. Quote reported
values as reported, attribute interpretations to their authors, keep incompatible bases apart,
say when evidence comes from a retracted, withdrawn or corrected source (its `source_status`), and put
extrapolations in a separately labelled paragraph.

The query-graph skill ([`skills/query-graph/SKILL.md`](../skills/query-graph/SKILL.md)) has
the reading rules, one line each. In short:

- Traverse every link type the question names: a link type not queried is never absent.
- `answered` means only that rows came back; a listing (`coverage.unfiltered`) is not an answer.
- Before reporting "none", give the number of candidates and run at least one other plan (other
  vocabulary, label or direction, a lower `min_score`).
- Name preprints, patents, theses, reports, sources recorded as not peer reviewed, and second-hand
  evidence.
- Count independent works once (SAME_WORK_AS; one primary work cited by several sources).
- Call a conflict only after checking the entity, conditions, unit and basis and interval overlap, and
  say which differs.
- Follow incoming CONTRADICTS and SUPPORTS for returned Claims and values, or say "none recorded".
- Read the units in use before a numeric filter and end with a Limits line from the coverage block.
- A filter reads a value's number, unit and `basis` only: before stating a value, read its
  `as_reported` and `note` for a basis or condition written only there, and say so when there is one.
- Keep Kp and Kc values on different standard states or units apart.
- An answer, and every part of it, goes only where the whole queried document may go (`access`: the
  least open stewardship anywhere in it). For a public answer, query the document `scale graph filter
  --public` makes; for one reader, `--as <id>`.
