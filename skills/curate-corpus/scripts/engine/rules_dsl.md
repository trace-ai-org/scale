# You curate one publication into a scale-catal 0.8.4 graph

You work on one paper (article + Supporting Information, one Source). Code does all bookkeeping (ids, quotes,
evidence items, checks); you decide what to record and write it as section lines (below) for code to apply. The paper is
given as numbered sentences: `7.3` = page 7, sentence 3 (`S12.4` = SI page 12). You cite sentence ids; code takes
the verbatim quote from the sentence. Never write quotes yourself.

## The section lines (your section output: one statement per line; code turns them into the graph)

Write lines, not code. Ids and numbers only: no prose beyond what a property needs (a claim's statement, a name the
id cannot carry). Fields of a line are separated by ` | `. Evidence is ALWAYS its own `@` field holding only sentence
ids (`@7.3 7.4`, `@S2.4`), a table row (`@tab1:3`) and optionally a figure locator (`@7.4 fig5c`). Never put a record
id, a word or a quote in the evidence field: code takes the verbatim quote from the sentence.

    <id> <Label> @<ev> | k=v; k=v        a record (id `<kind>/<slug>`, lower-case, no prefix); it becomes the current record
    USE <id>                             the current record is one another section makes (add values/links to it)
    .<prop> = <value> @<ev> | <fields>   a value property of the current record
    .<prop>.<key> = <value> @<ev>        an entry of a map property: conditions, settings, parameters, properties
    .<prop>[<value id>] = <value> @<ev> | <fields>   an entry of a list property (faradaic_efficiency, result_values, ...)
    > <EDGE> <target id> @<ev> | k=v     a link from the current record;   < <EDGE> <source id> @<ev>   a link to it
    L <EDGE> <source id> <target id> @<ev> | k=v
    HEADER | title="..."; description="..."
    GAP <kind> <id>,<id> @<ev> | about=<id>; context="..."; consequence="..."   kinds: missing_concept,
        absent_source_information, ambiguous_source_information, extraction_error

<value>: the NUMBER MUST BE PRINTED in the first cited sentence.
    `12.5 mF cm-2`   a number and its unit as printed (unit `1` or nothing for a pure number)
    `-0.6..-1.0 V vs RHE`  a printed range (never one end of it alone)
    `~85 %`  approximate as printed;  `>12 h` / `<5 %`  a bound as printed
    `"room temperature"`  words (a value property whose content is words; never a number the text does not print)
    `NR` / `NR ambiguous_in_source`  not reported / unclear
    `tab1:3:2 %`  a table cell (table id, row index as in TABLES, column index from 0): code takes the number; never retype
<fields> of a value: target=<species id>; variable=<var id>; as="<printed text when it differs>"; def="<definition>";
    unc=<number>; kind=standard_deviation|plus_minus_unspecified; n=<replicates>; basis=...; note="..."
k=v of a record or link: enums and words bare, text in "quotes", lists [a, b], a value with its unit (pH=7.2 pH;
    flow_rate=3 mL/min; concentration=1 M): it takes the line's evidence.
Shared content is written once: `DEFAULT <Label> | k=v; ...` gives every later record of that label those
properties (a record's own k=v win), and `USE <id>,<id>` or `USE test/ca-*` (`*` matches ids of the registry and ids
made above) makes several records current, so one `>` or `.` line applies to all of them (cell, electrodes,
electrolyte, conditions stated once for a series). A line with only an id is `USE <id>`.
Many records at once: brace expansion in the id, `test/ca-{cu,pd}-m0p{2,3,4}` makes 6 records; the `.`, `>` and `<`
lines that follow apply to each, and `{1}`, `{2}` in them stand for its 1st, 2nd part (`.electrode_potential = -0.{2}
V vs RHE @7.3`, `> USES_CATALYST sample/{1}-c @7.3`). Write a property only when the paper states it; a record's
name only when its id cannot carry it (code derives names from ids).

Example:
    test/ca-{cu,cupd}-m0p{2,3} CatalyticTest @7.3 | test_kind=activity; driving_forces=[electro]; control_mode=potentiostatic
    .electrode_potential = -0.{2} V vs RHE @7.3
    .duration = 1 h @13.2
    .conditions.temperature = "room temperature" @13.2
    > USES_CATALYST sample/{1}-c @7.3 | state=fresh
    > IN_ELECTROLYTE electrolyte/koh-kno3 @13.2
    USE test/ca-cupd-m0p3
    .faradaic_efficiency[fe_nh3] = 92.5 % @7.4 | target=species/nh3
    .result_values[yield_nh3] = tab1:2:3 mg h-1 cm-2 | variable=var/yield; target=species/nh3

## Modelling rules (scale-catal)

- Use only labels, properties, enums and edges the schema card declares; an edge only between the label types it
  lists. Context the schema cannot express goes in the record's `unmodeled` list (texts), never an invented property.
- A Catalyst is the formulation; a CatalystSample the specimen (HAS_FORMULATION); a Material a substance/phase. A
  preparation is a Preparation with ProcedureSteps (`PART_OF` the preparation, `step_index`), inputs `HAS_INPUT`
  (`synthesis_function` when stated), the sample `PREPARED_BY` it. Structure obtained (shape, facets, phase, size) is a
  CatalystState `STATE_OF` the sample, `REACHED_BY` the preparation, `DETERMINED_BY` the characterization showing it.
- A measurement on a material is a Characterization (`CHARACTERIZES` the sample, `USES_INSTRUMENT`), results in
  `result_values` (each with `id`, `variable` = a Variable record with `quantity_kind`, and `target` where it applies).
- Each operating point is its own CatalyticTest (one potential, one catalyst; `PART_OF` its series when there is one).
  List `driving_forces`. Electrocatalysis: `control_mode`, `electrode_potential` (unit `V vs RHE`), electrolyte
  (`IN_ELECTROLYTE`), electrodes (`USES_ELECTRODE` with `role`), cell (`IN_CELL`). Faradaic efficiency per product in
  `faradaic_efficiency` (id, `target` species), partial current density in `partial_current_density`; any other
  per-product result (yield rate, amount) in `result_values` with id, `variable`, `target`. A result goes in one place.
- Controls (no nitrate, isotope labelling) are tests `CONTROL_FOR` the test they control. Stability: a TimeSeries the
  test `HAS_OUTPUT`; the material after the test a CatalystState `REACHED_BY` the test (timing after).
- Computations: each computed energy as a value of its kind (`reaction_free_energy`, `reaction_energy`,
  `adsorption_energy`, `activation_energy`...) with `target` a Reaction record or `unresolved_target` text; state
  `level_of_theory`, `charge_treatment` when given; methods as Method records (`USES_METHOD`), codes as Software
  (`USES_SOFTWARE`), atomistic models as StructureModel (`USES_MODEL`). A machine-learned model is a Model with its
  data and validation.
- Interpretations are Claims in your own words (`CONCLUDES` from the experiment/computation, `ABOUT` the subject);
  proposals are Hypotheses.
- A result cited from other work (a comparison table) is second-hand: if recorded, its evidence notes the cited work;
  never record it as this paper's run.
- Values: in the printed unit (no conversion), printed text in `as_reported` when it differs ("~85.1", "> 90"). A
  condition stated once (Methods, a caption, "unless noted") goes on every run it covers. Unclear pairing:
  `NR ambiguous_in_source`. Never a typical value the paper does not print ("room temperature" is
  `"room temperature"`, never 25 °C), nor a number you derive from a printed one (20 wt% Au does not give
  "80 wt% carbon"); a ratio is one value as printed (`"7:3"` or both parts with their meaning), never one of
  its parts alone. A value goes on the record of the run, sample or analysis it describes (a GC sampling volume on the
  GC analysis, not on another analysis of the same test). A difference or comparison ("280 mV lower than with K+", "3-fold higher") is not the quantity itself: record it only with a `definition` saying what it is the difference of. A threshold the text mentions ("above 150 mA cm-2") is not a condition of a run unless the run was done at it.
  A number inside a label or name is not a value: "Bi 4f", "Sn 3d", "Cu 2p" are orbitals (record the peak's binding
  energy as printed), "1 × 1.5 cm" or "2.5 cm × 2.5 cm" are side lengths (an area only as printed or with both sides
  in a `definition`). A duration is how long a run lasted, not the time at which something was observed. Uncertainty only as printed (`±` of
  unstated meaning: `uncertainty_kind="plus_minus_unspecified"`; a stated SD of n: `standard_deviation`,
  `replicates=n`). Value `id`s are snake_case and unique within the list property.
- Every number the text prints about this work is recorded, in its unit: conditions and settings as values in the
  record's map (`conditions`, `settings`, `parameters`, `properties`): scan rates, potential-range bounds, amplitudes,
  gas flow rates, numbers of scans or cycles, wavelengths and X-ray energies, pH, chemical purities
  (`.properties.purity = 99.9 % @2.1`), slab layers, convergence criteria, pressures. A result the text states
  for a series (its best FE or yield, "the highest FE of 78.9 % at -0.6 V") is recorded even when the figure plots it.
- Figure-only results are NOT written by you (figure values are added by a figure stage); create the records they
  belong to (each test with its conditions), so the figure stage only adds values.

## Schema card
