# Changelog

## Unreleased

## v0.5.0 — 2026-12-11

- **A person's check of key values against the original, apart from machine validation (tools; no schema change).**
  `scale review values` checks a value only against the quotes of its own record, so a value and quote copied together
  from the wrong table column pass. `--checks FILE` (a reviewer's entries: record, property path, reviewer, date, the
  original's row, column and comparison basis, the value read there), `--key PATTERN` (which values are key) and
  `--template FILE` (a blank checks file) add a separate scientific-review report: a value is `reviewed` only when a
  complete check by a person agrees with the record, `rejected` when it disagrees, `held` otherwise (no check, an
  incomplete one, or a machine flag); a machine `ok` only makes a value eligible. With `--strict`, any key value not
  reviewed exits 1. Without these options nothing changes.
- **The digest lists negative results outside catalytic tests (tools; no schema change).** `scale source digest` listed
  only catalytic tests under negative results, so a failed or aborted computational run and a before/after comparison
  of an analysis were reported as "None recorded". Its new `non_catalytic_results` field lists an Experiment, Analysis
  or Computation that failed or was aborted (with the record's reason) and `_pretrained`/`_finetuned` pairs within one
  such record, as recorded, with the direction "not stated"; section 3 shows them under a sub-heading and its "None
  recorded" names the record types examined. JSON consumers see one new key.
- **Queries and searches over MCP, HTTP and `scale call` answer in the compact model view by default (tools; no
  schema change).** A call on one graph that names no `view` now returns the model view (each evidence item and source
  once, rows in pages) instead of the full result, which repeated them for every row; `view: "full"` still returns the
  full result and expanding the model view restores it exactly. A call across graphs and the Python `ScaleToolkit`
  default (`compact=False`) are unchanged. A test on the methanol example's 58-row query fixture measures characters,
  not tokens.
- **A large document is read with far less memory, and the explorer says plainly when it cannot answer over one (tools
  and site; no schema change).** A document was read as one text beside its bytes and its parsed records, its digest
  computed over a second whole text and its evidence index built as one float matrix, so a document of a few hundred MB
  ran a browser page out of memory on its first question, while the page had already said it was answered over the
  whole bundle and quietly offered no questions. JSON documents are now parsed a piece at a time with their recurring
  keys and short strings kept once (`scale.util.load_json`, used by `load_doc`), the digest is hashed a piece at a time
  and the evidence index built a block at a time: the same document, digest, index and query results, byte for byte. The
  page has SCALE read a document and run a first query on it (`ScaleToolkit.prepare`, the worker's `load`) before it says
  the document is answered; one larger than the measured limit the page holds (docs/kg-bundle-format.md) is not loaded,
  and one SCALE cannot read or hold is said so in the status line and the answer card, with no question offered and the
  command that answers it on the reader's machine.
- **A build API for curating a folder in code (tools; no schema change).** `scale.build.Builder(folder)` writes
  records, links and values as calls (`N`, `L`, `V`, `T`, `NR`, `SET`, `ADD`) with evidence cited by sentence id,
  and reads a table cell from the document map by table, row and column (`C`), applying the power of ten its column
  header prints and keeping the printed cell as `as_reported`. Quotes are made by the same code as the agent tools'
  `upsert`. Short ids are placed in the source's namespace and a value's evidence goes on its record. Every mistake
  (an unknown label, link type or property, a link end the link does not take, a sentence id the page texts lack, a
  cell that is not a number, a property written twice with two values) is listed, and nothing is written until it
  is fixed: the API repairs nothing.
- **Check errors with one right fix are repaired by a script (skills; no schema change).**
  `skills/curate-corpus/scripts/fixgraph.py <folder>` runs `scale source check`, repairs the errors whose fix is a
  matter of the record's shape, and checks again: two values under one id get their own ids, a link from a record to
  itself is dropped, a property a label fixes takes the label's value, an enum given as a value object becomes its
  word when the enum allows it, a number written as text becomes the number, a `missing_reason` off the enum on a
  `not_reported` value becomes `not_stated_in_source` (the text kept in the note), and a bare word in a list of
  values or an undeclared property moves to `unmodeled`. It never reads the source or changes a number, a unit or
  what a value refers to; every repair is printed and kept in `work/fixgraph.json`.
- **The document map places figures on scanned pages (tools; no schema change).** A scanned PDF is one image per
  page, often under an OCR text layer, so no figure was drawn apart from the page and every figure was listed as
  `unmapped`. On such a page, a figure above its caption is now the space between the last body line above it, in
  the caption's column, and the caption (`kind: raster`, `scanned: true`): a place to look on the page image, not an
  exact frame.
- **The document map says when a table column's header prints a power of ten (tools; no schema change).** A cell
  printed `3.2` under `i0 (×10⁻⁵ mA cm⁻²)` is 3.2 × 10⁻⁵ mA cm⁻², and one under `k × 10³ (s⁻¹)` is 3.2 × 10⁻³ s⁻¹;
  read cell by cell, the factor is easy to lose. Each table segment now lists such columns under `column_factors`
  with the factor, and `work/doc_map.md` names them beside the table. The cells stay as printed: the curator records
  the quantity, with the printed cell as reported. A power written only by its digits (`(103 h)`, a superscript lost
  in extraction) is not read, except after a times sign (`σ2×103`).
- **A curation run keeps a passage index by default (skills; no schema change).** `curate_run.py prepare` now
  indexes every folder's page texts into `<run>/passages.db`, so a later re-reading (upgrade-curation) can look up
  passages instead of reading whole papers. `--passage-index <file>` picks another file and `--no-passage-index`
  keeps none. Preparing a run again indexes the folders not in the index yet. The index stays private beside the run.
- **Local SCALE is set up once from the explorer, then connects by itself (site; no schema change).** On a computer
  where SCALE was not running, the Local SCALE menu only said that nothing answered and showed a command to run with a
  file of one's own. The menu now has a **Copy setup line** button (Terminal on macOS and Linux, PowerShell on Windows):
  the line installs uv when it is missing, SCALE as a uv tool, and runs the new `scale serve --install`, which starts
  the server now and with the computer from then on, in the user's own account (`--uninstall` removes it). The page
  waits for the server and connects as soon as it answers, and by itself on later visits. A server started this way has
  no `--graph`: the page gives it the graph it opens through the new `POST /documents/<sha256>` (the document, or the
  bundle's zip), which the server keeps only when its bytes are that sha256 and serves again after a restart without
  being sent it. `scale serve --graph FILE` still works and is shown as the way by hand.
- **`scale source check` warns of every figure and table of the document map that the curation leaves uncovered
  (tools, skills; no schema change).** Before, only the figures an agent named to `check_figures.py` were checked, so
  a figure or table it never opened went unnoticed. Now each figure and table of the folder's map that no value's
  evidence names, no gap explains and the curator's report does not list under `no_values` (a micrograph or a scheme
  holds no values) is a warning, with its page and how it is drawn; the check never fails on it, and a folder without
  a map gets none. The fix and the second reading of a curation run start from these warnings.
- **A curating agent now sees every figure and table of a source before it reads (tools, skills; no schema
  change).** `scale source map <folder>` writes a document map (`work/doc_map.json`, and `work/doc_map.md` for the
  agent): each figure and table of the article PDF and of every supporting-information PDF the page texts hold, found
  by its printed caption, with the page it is drawn on and its caption's page, its region, whether it is drawn as
  vector paths or embedded images (or could not be placed: `unmapped`), and each table's cells as TSV, one file per
  page a table runs over. SI files are found by the sha256 recorded when they were appended, not by their names.
  `scale source start` makes the map when PyMuPDF is installed (and starts without it), `curate_run.py prepare` makes
  it again with the SI, and the curate-corpus skill reads it first.
- **Values of a figure drawn as vector paths are read from the paths (tools and skills; no schema change).** `scale
  pages vector PDF PAGE --region x0,y0,x1,y1` calibrates a panel's axes on its tick labels and marks (linear or log)
  and returns, by series and with the legend label when it matches, the markers, bar ends, error-bar ends and curve
  points in data units, each with a standard uncertainty from the calibration. Curves keep their drawing order (a
  hysteresis loop keeps both branches), Bézier curves are evaluated rather than read at their control points, a
  sample between vertices is interpolated in page coordinates before the axis transform (right on a log axis) and
  marked as interpolated, and small values keep their significant figures. A raster panel, or one that cannot be
  calibrated on two ticks per axis, is refused with the eye-reading path. The tool never decides which series is
  which material and never writes records; the curate-corpus skill now runs it before reading a vector panel by eye.
- **The explorer's Local SCALE shows a command that works, and says why a server could not be used (site; no schema
  change).** The menu told readers to run `uvx scale-catal serve --graph FILE`, which runs the latest release, v0.4.0,
  whose `scale serve` refuses `--graph`; the page then only said the server did not answer. It now shows
  `uvx --from git+https://github.com/trace-ai-org/scale scale-catal serve --graph FILE` (the repository's main branch)
  until a release has `scale serve --graph`; setting `SERVE_RELEASE` in `site/localscale.js` to that release makes it
  `uvx --from "scale-catal>=X" scale-catal serve --graph FILE`. A test checks that the command the page shows, and
  every `uvx … serve --graph` command the docs show, runs a SCALE whose `scale serve` takes `--graph`. When connecting
  fails, the page says whether nothing answered (and that the browser may ask to let the page reach apps on the
  computer), something answered that does not let the page read it (an older SCALE, a server not allowing this page,
  another program) or a server has no `/documents`, each with the command to run; a server that stops answering later
  is reported as stopped. `docs/kg-bundle-format.md` shows the same command. The menu's button reads *Connected*
  (nothing to do) while connected to the address typed, *Connect* for another address and *Try again* after an error,
  instead of *Reconnect*, which read as if the connection had dropped; *Check again* re-reads what the server serves.
  The menu no longer shows the server's version: a checkout of main reports the last release's, and the page reads
  what a server can do from what it answers.
- **`scale review values` flags five more kinds of number slips for a person to check, and never changes a value
  (tools).** A range (`lower`, `upper`) is now checked against the pair its text prints: `range_vs_printed` when its
  bounds or signs differ ("−20 to −10 °C" recorded as −10 to 20), `range_is_composition` when the pair reads as the
  parts of a composition ("Ar/CO2 92–8 % v/v", "H2:N2 = 3:1", "80/20 wt%"; decided by a ratio sign, named species, a
  composition basis or a word, never by order alone, so "25–28 wt%" and "80–20 °C" stay ranges).
  `exponent_vs_printed` flags a number with the mantissa of a printed power of ten but not its whole signed exponent,
  including one recorded without its exponent, which the evidence check let through. Across a document,
  `unit_basis_differs` flags values of one property whose units differ only by a normalization basis (g_cat and
  g_metal, cm⁻²_geo and cm⁻²_ECSA), and `potential_sign_outlier` a catalytic test's electrode potential of the minority
  sign whose magnitude is printed with the other sign elsewhere. Each flag has a one-line reason on the sheet and is
  counted by `scale source check` and `scale check`. Powers of ten printed as `4.95E-5` or `10^(−12)` are now read.
- **A curator using the curation tools of the web service or the explorer can cite a sentence instead of copying a
  quote (tools; no schema change).** `read_pages` with `sentences: true` gives the page texts split into sentences
  with stable ids (`7.3`, `S12.4` on a supplementary page; `scale.sentences`), and an evidence item given to `upsert`
  with `sentence` (one id or consecutive ids of one page) gets its quote filled with that text, within the source's
  per-quote copyright cap, and a locator that starts with its page. For a value, `around` narrows the quote to the
  part of the cited sentence where the number is printed (its sign and power of ten as printed); where it is not
  printed there, the sentence is quoted whole and the result says so. No other sentence is searched, and an unknown
  id is an error returned to the model with nothing written. Sentences differ from the page text only in what the
  verbatim check ignores, so a quote taken from one is always found by `scale source check`. A quote the model
  writes itself works as before.
- **The automated re-reading of an upgraded curation recovers more of what the new schema can hold, and records fewer
  wrong values (skills; no schema change).** `skills/upgrade-curation/scripts/reread.py` now moves values the older
  curation kept under free names onto the added kinds and properties with their evidence, offers the curator every
  number a page prints in a unit an added kind takes that the graph lacks, and copies a condition stated once for a
  group of runs to the records it covers. A printed range stays a range, `cell_operation` goes only on
  electrochemical tests, and the checker judges each value against its kind's definition. One pass is now the
  default. It also fixes an undo that removed every unnamed entry of a list when the checker refused one of them.
- **A curation upgraded to a newer schema can be re-read on a model behind an API (skills; no schema change).**
  `skills/upgrade-curation/scripts/reread.py` does the skill's re-reading step for a source folder: a curator model
  reads only the pages the worklist and the new quantity kinds point to, code writes a value only with a verbatim
  quote, within what the upgrade made recordable, and validated, and a checker model confirms each value against its
  quote. Units that cannot fit are refused, and OCR-noise pages and p-prefixed units are left to a reader of the
  page images. Use it instead of curating the papers again after an upgrade.
- **`@scale-agents` may run the tools and tests on its own pull requests again (workflow; no schema change).** The
  Claude Code action began denying package managers, test runners and interpreters (`uv run`, `python3`) on pull
  requests whose author lacks write access, and the Claude GitHub App's own pull requests count as such, so the agents
  could neither check nor push their work there. The workflow sets `restrict_untrusted_prs: "false"`; forks still never
  run and only a collaborator's event starts a run. The Claude Code version pinned for this, wrongly, is unpinned.
- **`@scale-agents` reads the event from a file the workflow writes before it starts (workflow; no schema change).** A
  newer Claude Code refused the agents' `uv run scale thread <n>` under the bare `Bash` allowance, so every run ended
  blocked before reading the issue or pull request. The workflow now writes the thread to `~/scale-thread.md` before the
  agents start, and their shell is explicitly allowed `uv run` (the tools and the tests); the denied commands are
  unchanged.
- **Local SCALE: the graph explorer answers over a document too large for the browser (site, `scale serve`; no schema
  change).** SCALE in the browser cannot hold a document of a few hundred MB, so such a bundle was drawn and searched but
  never answered. `scale serve --graph FILE` (a scale-catal document, or a kg-bundle zip whose document it extracts and
  checks) now serves the document from the reader's own computer, and the explorer's *Local SCALE* setting connects to
  it: the page keeps drawing windows from the bundle and sends every tool call on the document to that server, with the
  same tools, arguments and results as its worker. The page uses the server only when its document's sha256 is the
  opened one's, and accepts only loopback addresses; the server answers only the published explorer, loopback pages and
  origins named with `--allow-origin`, runs only the explorer's reading tools on the documents it serves, refuses a
  request addressed to a host name that is not loopback, and reports the document's access levels for the page's egress
  gate.
- **A pull request writes its changelog entry to a file of its own under `changelog.d/` (tools, contributor
  instructions; no schema change).** Every pull request added its entry at the top of `## Unreleased` in
  `CHANGELOG.md`, so any two open ones conflicted there, and the push that resolved the conflict dismissed the
  reviewer's approval. An entry is now a fragment, `changelog.d/<branch>.md`, so two pull requests never touch the same
  file. `scale changelog show` prints the unreleased entries; `scale changelog collect`, a step of preparing a release,
  moves the fragments into `CHANGELOG.md` and deletes them. `scale schema check` accepts a fragment as a schema change's
  changelog entry. `AGENTS.md`, the `@scale-agents` systems engineer, the evolve-schema skill, the pull-request template
  and the release process say so.
- **Every kg-bundle ships its scale-catal document; a query reads a link without props (tools; no schema change).**
  A bundle made without `--with-document` carried only the format's display graph (values in one unit, intervals and
  notes left out, ids of its own), which SCALE's query plans do not read soundly, so the graph explorer could not answer
  over it. `scale graph export --to kg-bundle` and `scale source finish --bundle` now always ship the document under
  `scale/` with the rights of the sources it quotes; quotes beyond a source's cap stop the export (cap them first), never
  a bundle without its document, and `--with-document` is kept for scripts and changes nothing. A query plan with
  evidence stopped on a link that leaves out `props`, which validation accepts; it is now read as empty.
- **Pull requests open with what changes for a scientist and how to check it (agent instructions; no schema
  change).** A reviewer asked to learn from a pull request's first paragraph what changes for a scientist using SCALE
  and how to check it. `AGENTS.md` now says how agents write that paragraph (a review sub-agent drafts it from the diff
  and the test results; the bottom line first, one before-and-after example, the change responsible, what the tests
  verified and one way to check), and the systems engineer of `@scale-agents` opens its Summary with it.
- **Questions to try are made from the graph's records, verified by a query plan, and answered by the model (site; no
  schema change).** The made questions were templates gated on a label existing, so graphs got the same ones and a
  thermal question was offered for electrochemical tests; a bundle drawn a window at a time never reached the model,
  since its window was not loaded into SCALE, and a question went to a word search a sentence never matches. Each made
  question now names records of the graph (its most tested reaction, the driving force of those tests, the condition and
  outcome properties they carry values for, a catalyst, an electrolyte, a poison, a component) and carries a query plan
  that the page runs before offering it, offering it only when the plan returns rows; the plan only verifies it. Asked,
  an offered question goes the way a typed one goes: the reader's model writes its own plan, runs it and answers from
  the rows. A bundle that ships its scale-catal document (`--with-document`) is answered over that document, which is
  loaded into the page's SCALE worker a few MB at a time with its digest checked; one without it is searched, and the
  card says why no model was asked and how to export it with its document.
- **Two more reviewers join (governance; no schema change).** Cong Liu (`@lcfromnowon`) and Sutanay Choudhury
  (`@sutanay`) join as reviewers and as maintainers of the core and the catalysis domain; CODEOWNERS names them on
  every line, so GitHub asks them to review every pull request with the others, and any one approval is enough.
- **Five questions to try on every graph (site; no schema change).** The list under the empty question box offered
  only a graph's own `questions.yaml`, so catal-commons and private graphs offered none. It now shows five at most: the
  graph's own first, then questions made from its records (`site/questions.js`: its most tested reaction, the species
  it names as poisons, its catalysts' commonest components, its preparations, comparisons, hypotheses and
  characterizations), each only when the graph holds what answers it, with no model call.
- **Every graph's details have the same lines (site; no schema change).** A graph made with Add a source no longer
  shows a Saved row or a contribution link on its Visibility line: its row keeps the Unsaved dot until it is
  downloaded and the Catal-Commons link to its pull request once contributed.
- **The commons tests start from an empty commons, whatever it holds (tests; no schema change).** The tests that fold a
  source into catal-commons emptied a copy of it of its sources but kept its shared records, whose evidence cites those
  sources; they now drop the shared records of contributed sources too, so they pass once the commons holds sources.
- **The answer lies over the graphs panel (site; no schema change).** The answer card no longer covers the graph: it is
  laid over the left panel at the panel's width, its right edge drags it wider (remembered in the browser), a
  double-click on that edge gives back the panel's width, and Maximize widens it over part of the graph.
- **`scale ask`: a short answer loop on SCALE's own executor (tools, docs, skills; no schema change).** Answering through
  the query-graph skill's tool loop takes many model turns, each reading a tool's output. `scale ask GRAPH "QUESTION"`
  (`scale_ask`, `scale call ask`, the MCP tool) answers in a fixed loop instead: code builds the context (evidence hits
  for the question, a digest of what the graph uses of its schema, the closest worked plans), the model writes one
  plan, the executor runs it, a plan that fails or finds nothing is revised with `scale graph explain`'s diagnostics
  (at most `--max-revisions`), and the answer is written from the rows as typed claims, rendered and checked by code,
  with one repair; an empty result is an absence written by code with what was searched. A question costs at most
  2 + max-revisions + 1 model calls; a graph that is not public reaches the model only with the egress policy's
  approval. The query-graph skill points to it as a fast path and keeps its full procedure for discovery, exhaustive
  lists, absences across routes and proposals. A query whose plan searches the text now says which search ran
  (`search: hybrid` or `keyword-only`), since the keyword index used without numpy ranks quotes differently. The loop
  is also a set of model-free steps on a JSON state (`scale.ask.prepare`, `run_plan`, `finish`, `step`; the agent tool
  `scale_ask_step`), which `ask` itself runs, and the graph explorer now answers a question with a reader's own key by
  them: the steps run in its worker, the reader's provider gets plain requests (a plan, then an answer; no tools)
  between them, the egress gate runs before each, and the card shows each plan's attempt, the cited answer with what
  was searched and the number of calls. How much the loop tries is one setting, its depth (`scale.ask.DEPTHS`, kept
  in the step state; `scale ask --depth`, `depth` on `scale_ask` and `scale_ask_step`): `fast` (the default: 8
  evidence passages, 3 worked plans, 2 revisions; at most 5 calls) or `thorough` (16, 5, 4, and before an absence a
  second retrieval route in code, a keyword search over the whole graph for the question's distinctive words, given
  to the reviser and reported in what was searched; at most 7 calls). The explorer sets it with an answer-depth slider
  beside the question box, Fast by default and remembered on the device: Fast, Thorough, and Deep, the skill's tool
  loop for discovery, exhaustive lists and proposals, which also offers the toolkit's graph computation tool once the
  toolkit holds one. The card says which depth answered, and an absence or a failed check offers the next depth in
  one click. Every answer of the loop is written in one cited form, by one renderer (`render_answer(...,
  style="cited")`): a prose lead and one bullet per claim, each ending with citation numbers that code gives (one per
  distinct source and locator, in order of first use), a Limits line whose counts (status, rows returned, candidates
  excluded, fields missing) code reads from the result, followed by the writer's limits and the reminder that an
  absence is an absence in this graph, not in the literature, the numbered sources (title, year, locator, a link to the
  source's url or DOI), and the rows and how it was answered folded; the result carries the same form as data
  (`cited`), which the explorer's card draws (numbers that light and scroll to their source, a source that selects its
  record). `scale graph render-answer` keeps its table form by default and takes `--style cited`. Neither the toolkit
  nor the explorer needs a model package; only the command line's default client does, imported when called.
- **Graph computations with GRAPH (tools, docs, skills; no schema change).** SCALE depends on `graph-runtime-sci` pinned to exactly 0.2.0 (a regular dependency; a new version is a deliberate change of its own, and the tools refuse another installed version), and runs its operations on a document's links: `scale graph compute G --op OP --params JSON` and the agent tool `scale_graph_compute` (`scale call graph_compute`, MCP). Records are typed by their labels and their schema ancestors and links by their link types, with the schema's `is_a` and `specializes` as GRAPH's hierarchies; the result is GRAPH's, checked by its `verify_result`, with every record the answer names mapped back to its label, name and evidence. With `--public` or `--as` it computes only on the view `scale graph filter` makes, so no witness names a record the reader may not see. It answers questions about the graph's shape a plan cannot state (cheapest and k cheapest routes, dominators, components, flows, rankings) without changing the query plans (docs/querying.md, Graph computations).
- **catal-commons can be seeded from a kg-bundle through the graph explorer (tools, site, service, docs; no schema
  change).** A bundle can ship the scale-catal document it was made of (`scale graph export --to kg-bundle
  --with-document`: `scale/graph.json`, filtered for the bundle's audience, with `scale/rights.yaml`, within the caps,
  named and digested in `bundle.json`'s `scale_document`), because the format's own graph is a display form that loses
  values and ids and could never be merged. *Add a source* merges that document into a private graph
  (`pagelab.bundle`, its sha256 checked) and says plainly that a bundle without one is not merged. `scale add-source
  --merge` (and so every merge into a private graph) moves a graph of an older schema version up to the destination's
  first instead of refusing it, and still refuses a newer one (`pgraph_migrate.up_to`, shared with `scale graph
  contribute`). *Contribute* commits one file per source in one commit of the reader's fork (git trees of a few
  megabytes each) instead of one request per file, which a graph of many sources would take past GitHub's limit on
  writing requests, and names only the first files in the pull request's description. The commons intake reads a
  contribution's files page after page and folds every source of it into ONE fold pull request, one source after
  another in one working copy of the commons, so that shared records found in an earlier source are matched by the
  later ones (the one-pull-request-per-source fold made every pull request after the first conflict on `shared.json`,
  `rights.yaml` and `contributors.yaml`); it reports each source as added, held already (on main or earlier in the
  same pull request) or not folded and why, and never merges. Contribution files carry, on a shared record, only the
  evidence of their own source and also the shared records their values name (a yield's target); a source whose slug is
  no file name (a DOI's parentheses) gets one; and the project and institutions a record's own stewardship names on the
  way through a private graph are left out of the commons, whose header is theirs. Contributed sources stay taken as in
  copyright, so no quote is kept; a person who records a public-domain source's rights restores its quotes with `scale
  evidence rehydrate`.
- **The methanol graph pins the current schema (graphs; no schema change).** `graphs/methanol-synthesis-pre1966` is
  moved from 0.8.2 to 0.8.4 by `scale graph upgrade --write`: only its version changes, since neither step concerns its
  records; every record and link is unchanged and it validates with 0 errors. Both graphs in `graphs/` now pin the
  current version.
- **The contributors card is a table (site; no schema change).** Each contributor is a row with the user, the nodes,
  rels and props they added in columns of their own, and the score last; a row opens their sources. The card's button
  is **Add a source**, the same dialog as the toolbar's, and the dialog that sends a paper to the service reads **Add a
  source** with an **Add** button, as does the service's publication page.
- **Every graph in graphs/ has one layout (graphs, docs; no schema change).** Each folder holds its parts directly
  (`header.json`, `shared.json`, `sources/`), `README.md`, `rights.yaml`, `stewardship.yaml`, `contributors.yaml`,
  `questions.yaml` and `literature/`, with `queries/` and `use-cases/` where it has them; only catal-commons takes
  contributions (`incoming/`). The methanol graph moves its parts out of `parts/` (its built graph unchanged), its
  frozen corpus into `literature/sources.json`, and its schema upgrade report into `docs/upgrades/`, and gains an
  empty `contributors.yaml`. `tools/tests/test_graphs.py` checks the layout of every graph.
- **catal-commons starts again from its steward and project (graphs, site; no schema change).** Its one source, that
  source's rights entry and its contribution are removed, so that contributions are tested from an empty commons, one
  source at a time. Its literature folder keeps the topic vocabulary only: the saved CO2 reduction filter and the
  catalysis index's query tool and guide are removed. The explorer offers catal-commons from its start, without a
  source, so that its first source can be contributed.
- **One methanol graph: the public-domain example leaves the repository (examples, graphs, tools, service, docs,
  governance; no schema change).** `examples/methanol-synthesis-public/`, the public-domain part of the methanol graph
  with its PDFs and page texts, is removed, so the repository and the graph explorer hold one methanol graph,
  `graphs/methanol-synthesis-pre1966/`, which keeps every public-domain quote and every locator. No source PDF or page
  text is in the repository any more. The example's questions and use cases move to the graph's `queries/` and
  `use-cases/`, with their answers on the whole graph pinned; the tests that read the example read the graph, and the
  undecidable "has this been done?" case is checked on the graph's public-domain sources cut out by `graphparts.subset`.
  The package no longer bundles the example (`examples/` leaves `layout.BUNDLE`), so `scale source digest` outside a
  checkout looks a paper up only in graphs named with `--against`; the web service's `/example` serves the methanol
  graph. The `LicenseRef-PublicDomain-US` licence, its REUSE.toml entry, its NOTICE paragraph and the reviewed PDF
  pattern go with the files they covered.
- **A graph kept as parts holds them in its own folder (tools, graphs, service; no schema change).** The parts
  (`header.json`, `shared.json`, `sources/<slug>.json`) sit beside the folder's README, rights and stewardship instead
  of one redundant level down in `parts/`; catal-commons is moved (history kept, its built graph unchanged). One rule
  (`graphparts.parts_root`) says where a folder's parts are: a folder still kept in `parts/` (the methanol graph, the
  examples, data repositories) is read and written in that layout, a new folder is flat, and a folder holding both
  headers is refused. `scale graph contribute`, the web service and the intake name the files in the folder's layout.
- **The contributors' leaderboard ranks by what was added (site, service; no schema change).** Each contributor's row
  shows the nodes, rels and props their sources added and one score from 0 to 1, a fixed and equal weighting of the
  three, each divided by the board's largest total of it (`commons.WEIGHTS`, the formula shown on the card), with ties
  ranked by login. The score stays between 0 and 1 however large the commons grows, and no one count outweighs the
  others by its size alone. Levels and titles (Curator and the others) are gone, since everyone
  who contributes curates, and so are the number of sources, the use weight and completeness, which measured the
  contributor less well. `contributors.yaml` now records each contribution's props; older rows have them counted from
  the source's part.
- **Add a source uploads 5 files at a time; a contributed file up to GitHub's limit (site, tools, service; no schema
  change).** Add a source and `scale add-source` take up to 5 files or DOIs in one batch (were 10); a .zip counts as
  one file. This limits an upload, not what is contributed: a contribution to catal-commons may hold any number of
  sources, and each contributed file may be as large as GitHub keeps one, 100 MiB (was 8 MB).
- **A graph's origin and its visibility are two facts (site; no schema change).** The badge beside a graph's title says
  where it comes from (Commons, Example, Local); its details' Visibility says who may read it (Public, Consortium, Team,
  Private, with an icon), read from the strictest access of its header and records whatever its origin, Private
  (unverified) when the page cannot read it. Contribute shows on a Local graph whose visibility is Public. The Add a
  source picker names both, and its access choices use the same words.
- **catal-commons pins the current schema (graphs; no schema change).** The commons was moved by `scale graph upgrade
  --write` from the version it was started under to the current one, every record id kept; no step rewrites a record or
  asks the checklist for more. The intake takes a contribution at or below the commons' version, so graphs made in the
  explorer at the current version can be contributed.
- **Contribute a private graph made with Add a source (explorer, tools; no schema change).** A graph made in the
  explorer whose access is public shows Contribute on its row; it signs the reader in with GitHub and opens a pull
  request under their login with one file per source in `graphs/catal-commons/incoming/` (`commons.contribution_files`:
  each source's records and the shared records of its namespace, every quote withheld), for the commons intake and a
  person's review. Records that belong to no source (a data file added on its own, the project and lab) are left out
  and said; a graph that is not public is never contributed.
- **The explorer shows a graph's schema as the version defines it (site; no schema change).** The site build publishes
  each pinned schema version whole (`data/schemas/<version>.json`: every label and link type); a graph's Schema line
  says how much of it the graph uses ("24 of 57 labels · 20 of 102 link types in use"), and the schema view can show
  every label of the version, those the graph does not use greyed with the link types they can take.
- **The short path is the default (tools, explorer, service, skill; no schema change).** `scale graph query` on one
  graph prints the summary unless a format is named (`--format json` for the whole result, which scripts and `scale
  gap from-query` read; `--format model` with `--offset` and `--page-size` for pages with evidence). A claim's `cite:
  auto` cites its record's own evidence, and `scale graph render-answer` (`scale_render_answer`) checks the answer it
  writes (the claims, and the numbers, records and absences in the lead and limits that no claim backs), writes it with
  `--out` and exits 1 until it passes; the skill makes it the way the final answer is written. A rendered value keeps its
  sentence (`says`) and shows a bound or a status as such; a Source's own fields (its date, kind) cite its bibliographic
  record when it carries no evidence.
- **Fewer tokens per answer (tools, explorer, service, skill; no schema change).** A query's `view: summary` (`--format
  summary`) gives a short read of a result (sizes, distinct records, stages, what was left out, the first rows, no
  evidence) before reading it in full; `scale graph render-answer` (`scale_render_answer`) writes the answer from its
  typed claims, each fact once, ids shortened; `docs/plan-cheatsheet.md` is a one-page reference the skill starts from.
- **Dates on the methanol graph's sources; finding before claiming (data, skill, explorer; no schema change).** Every
  source of `graphs/methanol-synthesis-pre1966` states its date in `published_on` at the precision its record gave (36
  patents' printed grant dates, the other sources' years) with `date_basis` (granted or published), read from its own
  description, and the public example (`examples/methanol-synthesis-public`) follows; nothing else changed. The answering procedure says to finish finding (every route, what one route alone
  found, the records profiled) before writing an answer or its claims.
- **What a set of records holds, and an answer's statements of absence (tools, explorer, service, skill; no schema
  change).** `scale graph profile` (`scale_profile`, the explorer's and the service's profile) shows every property in use on a
  label's records, an edge type's links or a plan's variable, with how many fill it, statuses, units, sub-fields and
  examples, the evidence (never its quotes) and links. `check-answer --answer` also lists every sentence saying the graph or
  its records do not hold something that no claim backs (a claim's `says` quotes the sentence it backs).
- **An answer's text covered by its claims (tools, explorer, service, skill; no schema change).** `check-answer
  --answer` (`answer` in `scale_check_answer`) lists every number and cited record of the answer's text that no claim backs
  (years, pages, tables, figures, examples and patent numbers aside); an `own` claim labels the writer's own computation
  (a conversion, a sum), shown and never checked.
- **Answer checks made stricter (tools, explorer; no schema change).** A claim states the fields its kind needs (a
  citation its locator; an interpretation its status and source); a value named by a path to one result entry cites only
  that entry's evidence, and a result's kind, product and producer are checked when stated; a count names a variable its
  plan binds (or a group key) and is read only from a decided answer; an absence keeps its checks whatever intent it
  carries; quotes keep a formula's case. `limit_ties` reads an extremum by its number. A text plan run on keywords only
  says so. The explorer counts the records a group's aggregates return as support.
- **One answering contract across hosts; search without numpy (tools, explorer, service; no schema change).** The
  agent tools, the explorer, the hosted service's question loop and the query-graph skill offer the same answering tools
  (ground, explain, retrieve, pattern, check-answer beside describe, stats, search and query), kept so by a test. Without
  numpy, evidence search runs on a pure-Python keyword index with the same words and BM25, and says so.
- **Alternatives of whole patterns, unordered pairs, top k with its ties (tools; no schema change).** `exists` and
  `absent` take `{any: [[steps], [steps]]}`: a match in any alternative is a match, none matching with one undecided is
  undecided; `{var, op: before, other}` lists each unordered pair once; `limit_ties: true` keeps the groups tied at a
  grouped plan's limit, and a limit that cuts through a tie is named.
- **Typed answer claims, checked (tools, explorer, skill; no schema change).** `scale graph check-answer`
  (`scale_check_answer`, the explorer's check_answer) checks an answer's claims against the graph: a value as reported (of a
  record or one result entry), a relation, a count recomputed from its plan or retrieval, an absence worded as its
  retrieval's completeness allows, an authors' interpretation with its status; each citation must be that record's or that
  entry's evidence, a quoted phrase in it (a withheld quote is unverifiable). The explorer counts as support only the
  records a result returned (rows, groups, hits, retrieved records), never one named only in a plan or an exclusion.
- **Retrieval, grounding and patterns made stricter (tools; no schema change).** A pattern's match is judged on the
  evidence it adds, only the result entries it binds included, as a row would be; too many matches leave it undecided. A
  plan key the engine does not read is named wherever it is. `scale_retrieve` reads one snapshot (never a document and a
  path together), takes the least open access of the document and its routes, treats a result entry as a record, says
  a route is complete only when nothing was cut, undecidable, left out for its value or stopped at its k, measures a
  checking route's disagreements before any set operation, pages its records and keeps each record's own locator;
  `all_of` components are held by one catalyst. `explain` reads unread keys at any depth, never crashes on a malformed
  filter, takes text plans, and reads an absent pattern finding nothing as what it asks; grounding reads subscript
  formulas (Cu₂O).
- **Intent-guided retrieval (tools, explorer, skill; no schema change).** `scale graph retrieve` (`scale_retrieve`) runs
  several routes (plans keyed on a variable, evidence searches keyed on a label) on one document and reconciles their
  records by code, with the routes that found each, the records only one route found and whether the answer may be read
  as complete (else an absence is written "not found by these routes"); `scale graph pattern` compiles reusable plan
  patterns. docs/answering.md gains the retrieval loop.
- **Grounding names and diagnosing plans (tools, explorer, skill; no schema change).** `scale graph ground` (`scale_ground`)
  turns a name into candidate records, each with the rule that matched it (a formula keeps its case), an ambiguous name
  said, never resolved, and the schema concepts its words name; `scale graph explain` (`scale_explain`) diagnoses a
  plan on the document with suggested repairs, never applied (a link a label never has, a two-step route, a typo, a
  vocabulary value, a unit not in use, a missing id) and the rows each stage kept. The query-graph skill grounds every
  name and explains a plan before reading an empty answer as an absence.
- **Query plans that reason across records (tools, skill; no schema change, no migration).** One plan now answers what
  took several plans read side by side: a step whose `as` names a bound variable is a join; `{var, op: same | differs,
  other}` compares two records; `edge` may list alternatives and `direction` be `both`; `hops` follows a chain of links
  of any length (loops included, its walk cited); `exists` and `absent` keep rows by a sub-pattern, an absence that
  cannot be decided left out as `absence_undecided`, never asserted; `group_by` with `aggregate` (count,
  count_distinct, collect, min, max) and `having` returns groups. Docs: docs/querying.md (Joins, paths, patterns and
  groups); the query-graph skill and the `scale_query` tool describe them. A plan key the engine does not read is
  named in the limitations (`coverage.unread_plan_keys`), never silently read as nothing.
- **What a query result holds, and what its patterns count (tools; no schema change).** Every result says whether it
  gives rows or groups and how many it matched and returned (`result_kind`, `returned`); a limit that kept fewer is
  named; the model view pages groups. A match of an exists or absent pattern follows the rules a row follows
  (retractions, `published_before`, `own_work_only`; an undated match under a date leaves the pattern undecided). A
  min or max never reads a value below its detection limit as its number. The docs no longer say that no unit is ever
  converted (a filter's `convert: true` converts temperature, absolute pressure and time exactly).
- **Add a source in the graph explorer (explorer, tools; no schema change, no migration).** One dialog, **Add a
  source**, replaces *Upload, curate, and explore*: a file (dropped or chosen) or a DOI, whose kind the Python router
  says (`scale.addsource.detect`, run in the page by the new `tools/pagelab.py`), so the page and `scale add-source`
  agree. A table (CSV, .xlsx, read in Pyodide by `scale.datainput`) is matched to the built-in mappings and shown for
  the reader to confirm: the template and its score, each role's column (a dropdown that re-binds it, pinning the sheet)
  and unit, the wide columns melted, the sheet and header row, the questions (a date-time input for when the data were
  recorded, each assumption ticked, a unit the header does not write, a publication table's rights) and what is not
  read; it is added by `scale add-source` into a private graph made by `scale data new` (access project unless the
  reader chooses) only after a dry run says Ready, then validated and verified cell by cell, with the records, results,
  cells verified and checklist gaps and Explore, Analyze and Download. A publication goes to the in-browser curation
  (its attestation kept) and can then be merged into a private graph, so that a table links to it (`--from-source`); a
  DOI is answered with the command that fetches it; a graph file opens or merges. A private graph shows **Unsaved**
  until downloaded, the tab asks before it closes, every addition prompts for Download, and a working copy in
  IndexedDB comes back on reload (the page says the browser can clear it); the download is one zip (the graph, its
  rights, sources and mappings, and a manifest of the tool and schema versions, the spec digest, each source's sha256
  and how it was read, and the commands that rebuild the graph byte for byte). Optional model help for columns not
  read goes through the egress gate with the reader's key. Nothing is uploaded and a private graph is never
  contributed. `scale add-source`'s result for a table now carries each role's column and unit, the wide columns, the
  header and sheets read and the other templates that fit; without processes (Pyodide) the framework repository is
  found by its `.git` (docs/data.md, "In the graph explorer"). **Add a source takes a batch**: up to 10 sources of any
  mix into one private graph (graphs merge first, each table confirmed or skipped in turn, each paper curated with the
  reader's key, one file's failure that file's, one summary, a reload mid-batch naming what was not added); the Curate
  dialog hands several files, or a data or graph file, to it; `scale add-source` takes up to 10 sources into one
  document (`addsource.add_many`). **Analyze** moves to the toolbar, the twin of Add a source, and says why when there
  is nothing to plot. **One level per graph** in the explorer, from one table (Catal-Commons, Example, Personal, Team,
  Private), each with its colour and definition wherever it shows; a graph made or opened here takes its level from
  the strictest access its document states, as the egress gate reads it; "curated" is no badge; Unsaved stays a state
  beside the level; a new private graph is Private (access institution) unless the reader widens it.
- **Two fixes to adding a source to a graph kept as parts (tools; no schema change, no migration).**
  `scale graph contribute` no longer takes the same title and year for the same source when both sources state an
  identifier of one kind that differs (sibling patents share a title and a year), so such a source is added instead
  of refused as held already. Two links of the same ends and type that state different things (two comparisons with
  different notes, a participant with and without its phase) are both kept, instead of the second dropped as a
  repeat with only its evidence moved; a link stated twice with the same content is still one link.

- **Any source into a graph of one's own, by one entry point (tools and a skill; no schema change, no migration).**
  `scale add-source FILE_OR_DOI --into DOC` (and the agent tool `scale_add_source`, gated by the destination's access)
  reads what the source is and routes it: a table (CSV, .xlsx) is matched to the built-in mappings and, when nothing
  is uncertain, imported, validated and verified cell by cell, else nothing is written and the uncertain items come
  back as questions, each with the option that settles it (`--bind`, `--confirm unit:COLUMN`, `--recorded-at`,
  `--sheet`, `--data-rights`); a publication (a PDF, a DOI, its text) starts a curation folder in the data
  repository's `work/sources/` with the document's stewardship, and `--finish FOLDER` folds the checked graph in (ids
  kept, the Source's rights entry added to `rights.yaml`); a graph file is validated and merged with `--merge`,
  refusing an id conflict, another schema version and records the repository's readers may not read;
  `--from-source` makes a table's Dataset REPORTED_IN its publication. A table from outside the data repository is
  copied into its `raw/`, and the rights entries of the Datasets whose cells a document quotes are written, so the
  guard admits the commit. `scale data new DOC` (`scale_data_new`) writes an empty, valid research_data document;
  `scale data init` writes one, `graphs/lab.json`, and its policy's `defaults.stewardship` names the project and the
  contributor (`--contributor`); `scale call template` and `scale source start` now take that stewardship inside a
  data repository (`scale source start` there puts its folder in `work/sources/`). Nothing of a person's is written
  into the framework repository. An existing Dataset's evidence added later is no conflict for `scale data add`. The
  skill `add-source` is the procedure an agent follows when a person says "turn this file into a graph"; docs/data.md
  ("Your own data, from any source"), docs/private-data.md, README.

- **Plot data and the explorer's Analyze view (tools, explorer; no schema change, no migration).** `tools/plotdata.py`
  turns a plot spec (a label with condition filters or a query plan; x and y a property path, a linked record's value or
  result entries through named links or a path of edges, a result entry or a count; series, by condition too, facet,
  mark) into typed chart points over one or several graphs, each with its measurement context (conditions, sample,
  feed, electrolyte, source, assay, product): each value as reported (a value with its uncertainty, a one-sided bound, a range), read under its
  graph's quantity contracts as a scientific comparison reads it (`Comparison.compared_as`), values of two units,
  contexts or contracts in separate panels, never converted or averaged, two result entries paired only through one
  assay, proposals and predictions left out by default, everything left out counted by reason, counts, histogram bins
  and box statistics computed once; suggested charts; a linked data file read with its sha256 checked against its
  Dataset record and the rows records cite marked. `scale graph plot-data`, `scale data plot-table` and the
  `scale_plot_data` tool (behind the egress gate) give it; the graph explorer's Analyze panel draws it (Vega-Lite,
  pinned and checked), selects a point's record on click, downloads SVG, PNG, CSV and JSON, reads a local file attached
  to a Dataset in the browser only, and gives a reader's own model a plot tool. The query-graph skill points agents to
  it (docs/analyze.md).
- **Built-in data mappings: a laboratory's file into a document without writing a mapping (tools; no schema change, no
  migration).** `scale data match FILE` (and the agent tool `scale_data_match`) scores the reviewed mapping templates
  of the new library `domain/data-mappings/` (CO2RR Faradaic efficiency and partial current density vs potential,
  thermal catalytic tests, kinetics with a TOF's site basis, DFT adsorption energies, characterization summaries)
  against the file's header and sample values, binds each role to a column, melts wide columns into one result per
  column, reads units from headers, reports every uncertain binding with its candidates (a role two columns fit is
  left unbound, never guessed) and writes a complete mapping for `scale data add`, reusable for files of the same
  layout. `scale data add` reads .xlsx sheets and CSV dialects (delimiter, encoding, header row and preamble, decimal
  comma) by a reader in pure Python: the table is written as `scale_csv_v1`, recorded as a derived Dataset whose
  `table.ingest` holds the recipe, beside the original file's own Dataset, and `scale data verify` extracts it again
  from the file. Mappings gain `mapping_version: 2` (version 1 files are read as before): an `input` block, `melt`,
  `unit_from_header` checked by the quantity contracts, `lookups` that find records by formula or name or create them
  (a ChemicalSpecies from its formula), `references` reused by kind, several records per pass with `target_record`
  links, `basis_column` and `unresolved_target_column`. A synthetic example per template
  (`domain/examples/scale-catal/data-mapping-examples/`, listed in `governance/public-fixtures.yaml`), docs/data.md.

- **Querying across knowledge graphs, a design matrix and a write-back convention (tools; no schema change, no
  migration).** `scale graph query` and `scale graph search` take several graphs (`--graph ALIAS=FILE`, repeated), as do
  the agent tools (`graphs`): each graph is queried on its own under the schema version it pins, with its spec digest
  checked, and nothing is merged; every row says its graph; a graph that cannot be read, pins a version the tools do
  not hold or cannot express the plan makes the answer partial; rows of different graphs join only through an
  evidenced identity map of shared reference records (`--identity-map`), and one id or one mapping with two
  definitions is an `identity_conflict`; ranking and limits apply after federation; a scientific comparison groups
  rows of several graphs only on one unit, kind, context and quantity contract; the answer's access is the
  intersection of the graphs' audiences. `scale data matrix` writes a typed table and its canonical manifest for
  experiment-design agents under a contract (explicit row identity, feature and outcome roles, typed missingness,
  digests and evidence, the access), refusing ambiguous pivots and incompatible outcomes. `tools/campaign.py` writes
  an agent's proposals (proposed experiments, predictions) and their results (recorded records that REVISE the
  proposal and TEST the prediction) back into a graph. Single-graph calls are unchanged (docs/querying.md).

- **A value's link to its data cell, and tabular data into documents (schema 0.8.4, additive, provisional; no
  migration).** The kernel's evidence item gains `dataset_cell` (a column, and the row by its key, every primary-key
  column once, or by an opted-in zero-based position) and Dataset gains `table` (profile `scale_csv_v1`, primary key,
  typed columns with the Variable, unit and basis of a quantity, the row count and what compiled it), as the kernel
  structures `dataset_cell`, `dataset_key`, `dataset_table` and `dataset_column`. One route from a value to its data,
  for literature, experimental and computational values alike: `value.evidence_ids` -> `evidence.dataset_cell` ->
  `evidence.source`, a Dataset named by version or uri and the sha256 of its bytes. The validator checks a cell's
  evidence kind, its Dataset (a table, a version or uri, a 64-hex sha256), its row selector and column, and that a
  numeric value is in its column's unit, variable and basis, a result's column naming a quantitative Variable whose
  kind the column's unit fits; the schema diff now compares the kernel structures. `scale data add FILE.csv --map
  MAP.yaml --into DOC [--dry-run]` compiles a table by a declarative mapping (`mapping_version: 1`, unknown keys
  refused, no code) into a Dataset, records with stable ids, result entries each citing its cells, REPORTED_IN and the
  links named; it refuses duplicate keys, conflicting run-level properties, unresolved references, malformed numbers,
  unnamed blanks and tokens and any new validation error, maps tokens only to missingness or bounds (never zero),
  records the mapping, tool and schema digests and is idempotent. `scale data verify` checks the bytes and each cited
  cell against a local copy (unverified without one; nothing fetched); the agent tools `scale_data_add` and
  `scale_data_verify` do the same. Worked example `data-ingest-examples/` (a CO2RR Faradaic-efficiency table and a
  DFT adsorption-energy table, synthetic), counterexamples `dataset-cell-without-its-whole-key.json` and
  `dataset-cell-in-another-unit.json`, docs/data.md. Documents pinning 0.8.3 stay valid.

- **Private-data protection (tools, service, explorer; no schema change, no migration).** `scale data init DIR`
  scaffolds a data repository of one's own (a policy file, `scale-data.yaml`, naming its readers, remotes, raw-data
  patterns and approved model endpoints; `rights.yaml`; ignored raw/index/exports/cache/work folders; mode 0700; no
  remote). `scale guard install` writes a pre-commit hook that checks the staged snapshot (git index blobs, graphs
  kept as parts rebuilt from them) and a pre-push hook that checks every outgoing commit and the destination: they
  refuse documents some reader of the repository may not read (here, anything not explicitly public; in a data
  repository, records narrower than its readers), malformed documents, quotes beyond the copyright cap and undeclared
  raw data (by name, first bytes, table layout or size; reviewed fixtures in `governance/public-fixtures.yaml`).
  `scale check` runs the guard over every tracked file. An egress gate, deny by default, keeps records that are not
  public from model endpoints a policy does not approve: in `scale mcp`, `scale serve` and `scale call`
  (`SCALE_EGRESS_POLICY`, `SCALE_EGRESS_ENDPOINT`), the service's `/ask` (`SCALE_WEB_EGRESS_POLICY`) and the graph
  explorer's questions (approval in the page only). A graph that is not public is never contributed to the commons.
  Hooks prevent accidents and can be bypassed; [docs/private-data.md](docs/private-data.md) says what is not caught.

- **Answers from the graph: principles, a leaner prompt, citations a reader can check (site, docs; no schema
  change).** A design review (three advocates for the reader, rigor and cost, a researcher's critique, Codex as
  arbiter) settled twelve principles (`docs/answering.md`): support first; find by two routes and say how; result
  identity; compatible comparisons; relevance before counting; observations, authors' reading and inference apart;
  typed absences; answer first; inspectable citations; proportionate investigation; reversible compression; checks
  labelled for what they are. In the explorer:
  - the prompt is the query-graph skill without its proposal procedure (about half the length); a question that asks
    what to do fetches the procedure (`proposal_procedure`, `data/query-graph-propose.md`);
  - the answering rules ask for two routes, a table where records share columns, typed absences, a Found by line and
    `[record id, locator]` citations;
  - each citation becomes a short link (source, year, kind, locator) showing the quote, and the page runs reference
    checks: the id is a record of the graph, a tool returned it while answering, the locator is one its evidence
    gives, a quoted phrase is in its evidence;
  - the page asks for the model view of results (each quote once, pages, narrower stats and describe);
  - tested blind on six questions against the current prompt (`docs/answering.md`, "How it was tested").
- **A model view of query and search results, narrower schema tools and plan errors a model can repair (tools,
  service, site; no schema change, no migration).** A result sent to a model repeated each evidence item in every row
  that cites it, with its source's details each time. `scale_query` and `scale_search` take `view: "model"`: the same
  answer with each distinct evidence item written once (`E1` … `En`, the same id on every page) and, in each row,
  whose evidence each item is (the record, the item's index, the variable or link type); each source once with the
  year, status, kind and peer review its items repeat, and its title and DOI; ids with the graph prefix written `~`;
  each filter records were left out by once. Nothing an answer uses is removed: `scale.modelview.expand` gives back the
  full result, checked on every competency question and the methanol graph. The view is versioned (`view.version`)
  and its rows come in pages (`offset`, `page_size`, `page_chars`; `page.next`), with rows matched, rows the plan's
  limit returned and distinct bindings per variable stated, never truncated. The default stays the full result. A new
  agent tool `scale_stats` (and `scale graph stats --label --property`) keeps only the units and link patterns of the
  labels and properties named; `scale_describe` takes `checklist: false` to leave out the curation checklist. A plan of
  the wrong shape (`match` given as text, a filter given as text, a `limit` as text, a step without `as`) is an error
  that says what was expected and shows a plan, never a Python error; a plan sent as JSON text is read. The service's
  question loop reads the model view, the narrowed describe and stats; the browser worker runs stats through the
  toolkit like every other tool.
- **An optional passage index for re-reading after a schema upgrade (skills; no schema change, no migration).**
  `skills/curate-corpus/scripts/passage_index.py` indexes a source folder's page texts into SQLite (FTS5), passages of
  whole paragraphs that keep their page and character span, so each is a verbatim substring of the page the graph's
  locators name; `search` merges word queries, regular expressions for printed forms words miss (1:1 w/w, 73/27,
  5 wt%) and, when the index has vectors, a semantic ranking, and reports a source with no hit as "none found in the
  passages", never as not stated. `curate_run.py prepare --passage-index <db>` indexes every folder it starts; without
  it nothing changes. upgrade-curation's re-reading looks items up there when an index exists, with rules for what is
  written (one value per sample, as printed, a ratio on its numerator's edge). The index holds the full page texts:
  it stays private beside the run. Measured on 25 papers of a 0.7.9 synthesis graph upgraded to 0.8.2
  (`HAS_COMPONENT.ratio`, same model and prompt): input tokens 909k → 353k (−61%), cost −63%, the same time, and the
  same 8 values, all correct by hand review.

- **curate-corpus reads figures panel by panel (skills; no schema change, no migration).** A new recipe, "Reading a
  figure panel by panel": find a figure by its own caption, crop each panel, list the panels, record every quantity a
  panel reports (printed numbers, histogram bars, peaks, plotted points), judge readability per panel and record an
  unreadable one as an `extraction_error` gap with its reason, state a caption condition once per series, and save
  each panel as it is read. `scripts/check_figures.py` reports a caption value copied onto several records, a named
  figure that no value or gap cites, and figure evidence without a transcription. On held-out open-access papers
  curated with an open-weight model, every value in 101 figures (86 with data) was checked by hand against the image: 1,595 of 1,609 were right (99.1%),
  and 59 of 60 hand-audited figure values were recorded (98.3%; 53 of 60 before the recipe).
- **The agent team's roles say what the team does (governance; no schema change, no migration).** The evidence
  verifier is given the sources a patch cites but not the proposer's reasoning, reads the sources before the
  proposer's explanation, lists every source it could not read as not checked against the source, and names the commit
  it verified; the systems engineer packages (version, migration assessment, checks) before verification and opens the
  pull request only on the head the verifier passed (work in progress on an open pull request goes to `agent/…-wip`);
  the data scientist saves the evidence record in `docs/changes/`, which the verifier reads after the sources and the
  thread; the protocol compiler hands back a procedure per requirement with
  its expected and observed outcomes; the change set and the pull-request template add the verification and say how a
  reviewer accepts, requests revision or rejects (closes unmerged). A test checks the five roles and these
  instructions; the implementation status records that the workflow runs.

- **Explorer feedback: CO is not Co, one hit per quote, opt-in unit conversion, example questions (tools, site; no
  schema change, no migration).** From a reader's first questions:
  - Search keeps chemical formulas and element symbols in their case: the new default embedder, `scale-hash-v2`,
    reads CO (carbon monoxide) and Co (cobalt) as two words, each with its alias; an index built with `scale-hash-v1`
    is still read with its own words. A text filter (`eq`, `contains`) on a formula compares its case too.
    A lower-case query finds the formulas it may mean (`cu` finds Cu; `co` finds both CO and Co); words in capitals
    that only read as symbols (IS, OF) stay words; another embedder keeps the words it was built with. A text filter
    compares a formula inside a phrase in its case ("CO hydrogenation" is not "Co hydrogenation").
  - A search (`scale graph search`, the toolkit, the explorer) lists each quote of a source once: every other record
    citing the same text, at that locator or another, is in the hit's `also` ("and 14 more citing it" in the
    explorer), and `k` counts distinct quotes.
  - A numeric filter may ask for `convert: true`: a value in another unit of the same quantity is compared after an
    exact conversion (temperature K, °C, °F; absolute pressure Pa to GPa, bar, mbar, atm, Torr, mmHg, psi; time s,
    min, h, d), never rounded, and returned as reported; the coverage counts the conversions (`converted`) and the
    limitations say so. Nothing else is converted (no gauge pressure, no basis); without it, nothing is converted, as
    before.
  - Example questions per graph (`graphs/<id>/questions.yaml`), offered under the empty question box (mouse or
    keyboard) with a note on what the graph answers well; a test checks that each finds evidence.

- **An approved pull request merges by itself (governance; no schema change).** The reviewers workflow's new `merge`
  job runs on a reviewer's approval, waits for the required checks, merges the head the approval was given on and
  publishes the site from `main` (a merge by the workflow token starts no push workflow). A failing check stops it
  with a comment; a push dismisses the approval, and the next approval merges. The main ruleset still decides: one
  approval, the required checks, no request for changes. It is the only workflow job that writes the repository.
  Review policy 5; the governance text, AGENTS.md and the skills say "approves; it merges once the checks pass".
## v0.4.0 — 2026-11-24

- **The review step after a first curation (tools, curate-corpus; no schema change, no migration).** From the first
  paper contributed to catal-commons:
  - `scale review values` backs a value only with the evidence its `evidence_ids` name (else its own, else its
    record's), never counts a `kind: figure` transcription as printed text (such a value goes to a person as read
    from a figure, whatever its `as_reported` says), keeps signs (a minus at the start or after a space, `=`, `(`
    and the like; an em dash only at the start or after a space; never inside a range or a name), and shows the
    locator and quote of the item that prints the value.
  - `scale source digest` lists list-valued results (`faradaic_efficiency`, `result_values`) by kind and product
    ("FE CO 18.9 %"), and their upper bounds and zeros as negative results.
  - `scale pages render` renders without Tesseract, with a warning and the text layer's words alone (`--no-ocr`
    chooses it); a later render with OCR adds its words. The install hint names each platform.
  - `scale source check` counts the gaps (the files under `work/gaps/`, the records' `unmodeled` entries and
    `gaps`) and warns where the page texts encode symbols as control characters (−, °, ~), naming the records
    whose quotes carry them.
  - `scale source start` records the PDF's copy (`pdfs/<slug>.pdf`) as `retrieved_from` and keeps the title whole.
  - Conformance lists a should item a record declares `not_reported` under `declared_not_reported`, not
    `missing_recommended` (neither counts as filled).
  - `scale check` runs the tests on every core (pytest-xdist, in the dev extra), and so does the test that runs the
    whole suite again on a copy of the repository after a version bump, which took most of its time.
  - The ambiguous-repetition messages name the `definition` among what tells two values apart: a reflection or a
    peak a value is read from goes there (no schema change).
- **A halogen source as a synthesis function (schema 0.8.3, additive, provisional; no migration).**
  `HAS_INPUT.synthesis_function` gains `halogen_source`, beside `carbon_source`, `nitrogen_source`, `sulfur_source` and
  `phosphorus_source`: an input that supplies a halogen (F, Cl, Br or I) incorporated into the material (HCl leaving
  chloride in a Cu catalyst, NH4F, KBr). A halide that only serves another function, such as a precursor's counter-ion,
  is not one. Asked by a gap recorded while curating the first catal-commons source. Example
  `synthesis-examples/halogen-source.json` and counterexample `halogen-source-not-in-vocabulary.json`; no ontology
  term fits, so none is mapped. Documents pinning 0.8.2 stay valid.

- **catal-commons holds its first source (graphs only; no schema change).** Cl-promoted Cu catalysts for CO2
  electroreduction (10.1016/j.xcrp.2023.101294), curated under scale-catal 0.8.2 and added with
  `scale graph contribute`. The tests that took catal-commons to be empty (`test_commons.py`'s folder fixture, the
  site's list of graphs) now start from the commons as it began, or list every graph folder with a source.

- **An API reader samples as its endpoint does, not greedily (curate-corpus, no schema change, no migration).**
  `review-api` asked for `temperature: 0`. A reasoning reader decoded greedily falls into loops: on a CO2RR run
  (DeepSeek-V4.1-Flash on vLLM, high reasoning), 897 of 1,257 readings ended with no verdict, each after about 150,000
  tokens of thinking in which 88% of the lines repeated others ("Now, check the document's links for species/el-mg…
  Good."). Now a reading carries no sampling of its own, so the endpoint's default applies (for a served model, the
  one in its generation config), and `prepare --api-temperature/--api-top-p` or `review-api --temperature/--top-p`
  give another. Four of those sources read again with temperature 1.0 and top_p 0.95 (the run now gives both):
  all four reached a verdict (one pass, three needs_fix), each of their six requests ending on its own
  (`finish_reason: stop`) after 31,000-54,000 tokens, with 0-8% of lines repeated.
- **Contribute without a server: a pull request under the reader's own GitHub login, folded in by the repository
  (site, service, catal-commons; no schema change, no migration of documents).** With no web service running, the
  explorer's *Contribute* downloads the graph with every quote withheld and opens GitHub's upload page for
  `graphs/catal-commons/incoming/`: the reader drops the file and proposes it, and GitHub opens the pull request under
  their login, their credit. The commons intake (`.github/workflows/commons-intake.yml`, on `pull_request_target`,
  running the base branch's code and reading the contribution through the API, as data; `service/scaleweb/intake.py`)
  folds it into catal-commons with `scale graph contribute`, the source taken as in copyright (no quote kept), opens
  the fold pull request with the bot's token (`SCALE_COMMONS_TOKEN`, so the checks run on it) crediting the
  contributor, and closes theirs; without the token it comments what folding would add. catal-commons, which held no
  source yet, now pins schema 0.8.2 (its two records unchanged), so graphs curated under the current schema fold in.
  With the GitHub sign-in (`service/github-login`: a small worker that trades GitHub's sign-in code for a token, the
  one step that needs the OAuth app's secret, and keeps nothing; `window.SCALE_GITHUB_LOGIN`), *Contribute* is one
  click: a GitHub sign-in window opens, the page forks the repository and adds the graph under `incoming/` on a new
  branch of the fork, and the same window shows GitHub's *Open a pull request* page, the graph attached and the title
  and description filled in, for the reader to review and create under their login; the page then marks the graph once
  that pull request exists. The token lives in the page's memory for that click and is never saved. Without the
  sign-in set up, the graph downloads and GitHub's upload page opens.
- **Curate a paper with your own API key, in the browser, with any of the three providers (site and package, no schema
  change, no migration).** Curating needed the web service. Now, with a key set under *Your API key* (Anthropic's,
  OpenAI's or OpenRouter's), *Curate* runs in the page: pdf.js reads the PDF's text, `scale source start` runs in
  Pyodide, and the model fills the graph by the curate-corpus skill with the new `scale.curation_tools`, the same
  tools the service's curation loop now uses, until `check` passes and it calls `done`; *Finish now* asks it to check,
  fix and finish. The graph opens on the canvas, private to the reader. Questions and curation share one tool-use loop
  for every provider. The Curate dialog names no provider or model; with a key it says only what stays private. The
  dialog takes a PDF only (no DOI field), and its statement of lawful access says the source is curated to share the
  knowledge derived from it with the research community. *Curate* stays grey until a PDF is given and the statement
  ticked. A graph curated in the browser can be contributed to catal-commons through the web service, signed in with
  GitHub, whose login is the credit: the service accepts it without a receipt (`curated_in_browser`), takes its source
  as in copyright (no quote kept) and says in the pull request how it was made; a person reviews it as every
  contribution. While it runs, the dialog shows where the curation is (read the PDF, prepare SCALE, curate page by
  page, check and fix), a progress bar, the time elapsed and about how long is left. `scale site build` stamps every
  script, stylesheet and the package a page loads with the build's digest (`?v=`), so a browser never runs a page of
  one build with a worker it kept from another. When it is done, the dialog gives way to what was curated (records,
  links, records with evidence, pages read, the kinds of records) and what to do next: explore the graph, contribute
  it, or curate another. Contributing is one click, on the graph's title line or in the dialog: a reader signed out
  signs in with GitHub and the pull request opens when they come back, with no second click. A personal graph's card
  shows the rows every graph's shows; its title line carries the Contribute button before its label, *personal*, in
  the site's green; its title is concise (the model names the graph when it calls `done`).
- **The repository's address is `github.com/trace-ai-org/scale` (no schema change, no migration).** The repository
  moved from `hlxin/scale`. Install commands, clone commands, issue forms, the package metadata, the citation, the
  update check (`scale status`), the release manifest's source, the service's default repository and the site's links
  now name the new address. GitHub redirects the old one while no new repository takes its name. Releases v0.1.0-v0.3.0
  keep the address they were built with.
- **The README leads with what SCALE answers (documentation only).** It opens with the three questions the graphs
  answer and with measurements, interpretations and hypotheses kept apart, then a *Start here* table, how to use the
  graph explorer, how to contribute a first paper (what is available now and what needs the web service) and how a
  contribution is checked (by tools, by the contributor and by a reviewer). The table of spec digests folds away; `scale
  schema bump` still edits its rows.

- **A question asked with a reader's own key runs until the model has answered, and reads its conversation from the
  cache (site and service, no schema change, no migration).** The explorer's question loop stopped at a token budget,
  a turn limit and a tool result cut at 40,000 characters, so an answer could rest on part of the rows its plans
  returned, or a question could stop with no answer at all. Now the explorer has none of the three: every tool result
  goes to the model whole and the loop runs until the model answers, and the reader may press *Answer now* to have it
  answer from the rows returned so far. Each turn moves the cache breakpoints to the newest results, so the
  conversation so far is read from the cache (the service's loop too, whose budget now counts tokens as billed, a
  cache read a tenth and a cache write a quarter more); the answer states how many input tokens came from the cache.
  The *Your API key* menu is shorter: the selected key is the status, the form to add a key opens on request, the
  workspace ID sits under *Advanced*, and one line says where the keys go.
- **A new base branch asks the reviewers again, as a push does (governance, no schema change, no migration).** A
  stacked pull request is retargeted to `main` once the one below it merges; the change of base dismisses its
  approvals (the ruleset), but it is an `edited` event, not a push, so the reviewers workflow did not ask anyone again
  and the pull request waited with no approval and no request (#127). The workflow now also runs on `edited` when the
  base branch changed (an edit of the title or the description asks nobody), and asks again every reviewer whose
  approval was dismissed or who asked for changes. The last pusher still cannot give the approval.
- **The graph explorer answers questions in words with a reader's own API key (site, no schema change, no
  migration).** Until the web service runs, a question in the explorer only listed the matching evidence. Now a reader
  may give their own key (the toolbar's *Your API key*): Anthropic's, with Claude Opus 5.5, Sonnet 5.5 or Haiku 5.5, or
  OpenAI's or OpenRouter's, with a model the reader names. The page runs the service's question loop itself, calling
  the provider's API from the browser (Anthropic's Messages API, or the chat completions format) and running the model's
  `describe`, `stats`, `search` and `query` calls with SCALE's own code in Pyodide, by the query-graph skill the site
  already carries. The key is kept in the tab (or on the device when the reader asks), sent only to the chosen
  provider's API (`api.anthropic.com`, `api.openai.com` or `openrouter.ai`), never carried over to another provider,
  and forgotten on request. The reader may save several keys and switch between them; the toolbar shows whether a key
  is set and which model answers. An Anthropic key not scoped to a workspace takes the workspace's ID. The query-graph skill was written and checked with Claude, so other models may plan less
  well; the answer card lists the plans and the tokens spent on the reader's
  account. A signed-in reader is still answered by the service, which never receives a reader's key. The page's CDN
  scripts now carry integrity digests, so none can change unseen. Curating still needs the service.
- **The graph explorer is at `https://trace-ai-org.github.io/scale/` (documentation, no schema change, no
  migration).** The repository moved to `trace-ai-org/scale`, and GitHub Pages does not redirect a moved repository's
  site: `https://hlxin.github.io/scale/` answers 404. The README, `CONTRIBUTE.md`, `agents/README.md`, the
  `first-paper` skill, the digest's review sheet, the Pages workflow and the service's README and tests name the new
  address. A deployed web service must list `https://trace-ai-org.github.io` in `SCALE_WEB_SITE_ORIGINS`.

- **curate-corpus `review-api`: a reasoning reader keeps room to answer (tooling, no schema change, no migration).** A
  reader that reasons before it answers could end a reading without a verdict: the fitted requests left it too few
  tokens to think and answer, because compact JSON runs under 3 characters a token and a curator's report could hold
  its records where the report's `records` holds two counts. Now: 2.5 characters a token; `--answer-tokens` (64,000,
  at most half the window) kept for the answer; a reading whose answer ran out of room (`finish_reason: length`) is
  read once more with twice the room (smaller parts); the report goes with records written there replaced by their
  number (the template's counts unchanged), within 20,000 characters, and the curate template says `records` holds two
  numbers; the reasoning is kept under vLLM's name `reasoning` too, with the `finish_reason` and `usage` of a failed
  reading.

- **curate-corpus second readings: a large document is read in parts, issues carry a severity, a re-reading checks the
  previous issues first, and every reading knows today's date (tooling, no schema change, no migration).** Answers
  #109 (point 2): a document larger than the reader's context window was never read (HTTP 400), and a source could end
  `failed` after three fixes, each re-reading finding new issues while the previous ones were fixed. Each reading is
  fitted to the reader's context window (`prepare --api-context-tokens`, `review-api --context-tokens`; a non-ASCII
  character counts as a token): a document that fits goes whole (a 1M-token reader rarely needs parts), a larger one
  is cut into parts of whole records with the links they start, each listing the other parts' records, and the issues
  are merged; without a window, parts of `--max-doc-chars` (150,000). Every issue is `major` or `minor`; the verdict
  settles on them (`needs_fix` only for a major issue; an issue without a severity counts as major, so earlier
  readings keep their verdict), for a subagent's reading too. The previous reading's issues and today's date go with
  each reading (a reader without the date can take a recent retrieval date for a future one).

- **The skills' `allowed-tools` are Claude Code permission rules, and every description says when to use the skill
  (tooling, no schema change, no migration).** Each command a skill lists is a rule such as `Bash(scale graph query:*)`,
  so Claude Code runs it without asking while the skill is in use; what each is for and what a skill may write stay as
  comments. Commands that file or publish (`scale gap issue --submit`, `scale graph contribute --write`) are left out,
  so a person sees each one. The seven descriptions without one gain a "Use when ..." sentence, and index-sources'
  description is shortened to the 1,024-character limit of skill descriptions.
- **Quantity kind `chain_growth_probability` (the Anderson-Schulz-Flory alpha) (additive, schema 0.8.1 -> 0.8.2).**
  Requested in #108: alpha was recorded as `fraction`, `ratio` or an undeclared kind. The kernel declares it
  (provisional, dimensionless), compared by two new contexts, `chain_growth_method` (distribution_fit,
  lumped_selectivities) and `chain_growth_basis` (weight_fraction, mole_fraction), read from a value's basis or
  definition; a value that states neither is compared only with such values. Added a fixture, a counterexample (a unit
  of temperature) and CQ-42. Migration: documents pinning 0.8.1 stay valid; no automatic rewrite, because the kind
  alone does not tell an alpha from another `fraction` or `ratio`; set `quantity_kind` by hand (docs/changes/108).
  Limits: the carbon range of a fit stays in the definition; 0..1 is not enforced.
- **`scale graph validate` warns about a feed whose gas ratio is not on a HAS_COMPONENT edge (no schema change).**
  Requested by @haod810 (#107, a follow-up of #90): a feed that holds H2:CO only in `Feed.ratios`, or only as the
  fractions of H2 and CO, is missed by a plan that reads the comparable edge ratio. Two warnings, never errors: a Feed
  whose `ratios` holds a gas ratio (a key such as `h2_co` or `ph2_pco_ratio`, or a value naming two gases) and a Feed
  with the fractions (mole or volume) of two reactant gases, each when no HAS_COMPONENT edge of the feed carries a
  `ratio`. A diluent or inert gas is not a reactant. Nothing is stored or converted. The feed recipe
  (`skills/curate-corpus`) now says to always write the edge form and keep the printed form in `ratios` only beside
  it.
- **`review-api`: a stream cut before `finish_reason` or `[DONE]` is a failure and is retried like an HTTP error; when
  no verdict is found, the raw `content` and `reasoning_content` are kept in `work/review-raw-<n>.json` (tooling, no
  schema change, no migration).** Answers #109 (point 1 only; reading a large document in parts stays open).

- **A source that makes or characterizes a material itself is curated, whatever the material is for; `no_data` is for
  a source with nothing of its own (no schema change).** Requested by @diazr04. The rule was already `no_data` "only
  when the source reports nothing the catalysis checklist covers", and the checklist covers Preparations (any
  synthesis of a catalyst, a support, a precursor solid or a colloid), Characterizations and their steps. A curator
  could read it as "not a catalysis source" and leave `no_data` a paper that makes a material for another use (a
  sensor, a drug carrier). `templates/curate.md` now says so outright:
  such a source is curated (what it made, how, what it measured; its stated use in a Claim), and a review, an
  editorial or a commentary is `no_data`. The second reading (`templates/review.md` and the API reader's prompt in
  `curate_run.py`) sends back a `no_data` document whose source reports its own preparation or characterization.

- **An API curator's sandbox is binding: no command may run outside it, and no session runs without it (no schema
  change).** Requested by @diazr04. `api_host.py` passes `--allowedTools Bash`, which approves every Bash call,
  including one in which the model asks Claude Code to run the command outside the sandbox
  (`dangerouslyDisableSandbox`): a session could then reach the network, so material from outside the source's own
  texts could enter its document. And where the sandbox cannot start (a scratch path that makes its socket path too
  long), a session would run unsandboxed without saying so. `api_host.py` now sets `sandbox.allowUnsandboxedCommands:
  false`, so a command that asks to leave the sandbox runs inside it (where it reaches no network), and
  `sandbox.failIfUnavailable: true`, so a session whose sandbox cannot start fails instead of running without it. A
  source whose scratch folder (`work/tmp`) is longer than 70 characters is refused before its session starts: there
  the sandbox's bridge sockets cannot be created, every command fails, and the session would still end as a success.

- **A selectivity's basis text that says the count or whole is not stated, or names alternatives, states none (no
  schema change).** Requested by @haod810 (#91), a follow-up to #86. `statements_in_text` read a term in a clause such
  as "carbon or mole basis not stated" or "CO2 counted in the denominator, unlike the 'CO2 free' value beside it" as
  that term, so unstated values formed a `mole` group. For `selectivity_count` and `selectivity_whole`, a clause that
  holds an absence or uncertainty ("not stated", "unknown", "whether"), alternatives ("or", "/") or a contrast
  ("unlike", "beside", "vs") now reads nothing, and the value stays `not stated`. The curate-corpus recipes say which
  phrases are read. The phrases #86 left out ("including CO2", "ex CO2") are not added.

- **`scale` writes UTF-8 to stdout and stderr on every platform (no schema change).** Requested by @haod810 (#96). On
  Windows a pipe or a file gets the locale's code page (cp1252, gbk), and `scale graph query` stopped with
  `UnicodeEncodeError` on "−" or "γ" in a curated value. `main()` now reconfigures both streams to UTF-8 when they are
  not; a test runs the query under cp1252 and gbk.
- **index-sources 4.2.1 and fetch-corpus 1.2.1: one odd server reply no longer ends a download run (no schema
  change).** Requested by @diazr04. A redirect whose Location header is not UTF-8 makes requests raise
  UnicodeDecodeError even with `allow_redirects=False`; uncaught, it ends `download_open.py`, and a new run meets the
  same source first. The shared session now follows such a redirect as a browser does (the raw bytes percent-encoded;
  UTF-8 is read as before), `fetch()` answers a URL or header no client can use as a network error, and
  `download_open.py` logs a route that raises, tries the next one and notes the error on a source no route reached
  (`--retry-failed` tries it again); a full disk or a database error still stops the run. Tests: fetch-corpus
  `test_open_redirects.py`.

- **query-graph 0.3.1 weighs what a record measured and what it obtained over its labels, and lays out each step of a
  proposal so a reader sees what comes from a record, what was changed and why (no schema change).** Requested by
  @diazr04. A record can be labelled with the composition aimed at while its own characterization measured another,
  and a reader could not tell, in a proposal's steps, a record's words from the proposer's reasoning.
  `scripts/check_quotes.py` now lists, for each record a proposal names, what a characterization of its samples
  measured (composition, loading, sizes, with the technique), what it obtained (shape, architecture, phases, and what
  shows them, or that they are a label) and the authors' outcome claims about it. The host treats a record whose
  measurement or outcome shows it missed a requirement as evidence against its route for that requirement, takes from
  a record only what its own product supports (a step carried across another shape, architecture or secondary phase is
  a hypothesis with its mechanism said), accepts a composition, phase or shape only by a check that can tell it from
  its alternatives, and says what must be assessed before a step with a hazard is run. Each step is tagged retrieved,
  adapted or hypothesis, with its instruction (Do), its record's step and quote (Record), each change as "record's
  value → this value" (Changed), the reasoning (Why), the typical values no record gives (Typical) and any hazard, on
  separate lines.

- **Schema 0.8.1 (additive): feed component ratio, acid type, reactor kinds and operation mode, space time, pore
  volumes and areas (#90, #92, #93, #94, #95).** `HAS_COMPONENT.ratio` states a feed ratio with numerator, denominator and
  kind (`fraction_basis` gains `partial_pressure`); `ActiveSite.acid_type` (Bronsted, Lewis, not stated, other);
  `reactor_kind` gains `slurry`, `microchannel`, `monolith` and `Reactor.operation_mode` is new; kernel kind
  `space_time` (W/F, g h mol-1) with `CatalyticTest.space_time`; kernel kinds `specific_surface_area` and
  `specific_pore_volume` with shared recipe names for micropore and mesopore values. New concepts are provisional;
  nothing is converted. Documents that declare a `specific_surface_area` Variable are now unit-checked.

- **curate-corpus runs can be curated by a model behind an API, and a main result printed only in a figure must be
  digitized (no schema change).** Requested by @diazr04, to curate with open models served by an endpoint or a model
  host. `curate_run.py prepare --curator api:<model> --api-base-url <url>` records the model as such, and `next` hands
  its lines the endpoint; `scripts/api_host.py` runs each hand-out on Claude Code pointed at the endpoint's
  Anthropic-compatible route as that model, the key passed through apiKeyHelper from the key file, the sandbox on, the
  scratch files in the source's folder, and reading denied for every other run and their saved sessions (a curator
  could otherwise find and read another run's document of the same source). `review-api` asks for a streamed answer
  (an endpoint may cap unstreamed answers, which leaves a reasoning reader without a verdict) and sends the document
  as compact JSON (fewer tokens). The figure rule (SKILL.md, the curate and review templates, review-api's checklist):
  the curator digitizes a figure that holds a main result the text does not print, by the recipe, and the second
  reading returns a document that leaves one undigitized, naming the figure; SI and secondary figures may stay
  declared not curated.

- **query-graph 0.3.0 chooses a proposal's route and reagents from what the closest records do, and checks the
  chemistry in the target's context (no schema change).** Requested by @diazr04: a step carried from a record can fail
  in the context of a new target. `scripts/precedents.py --consensus N` reads the N best-ranked preparations whole and
  counts, each count with records to cite, their routes, the precursors of each metal with the routes each is used in,
  their inputs by function, the temperature and time of each action and their commonest sequences (`--within` counts
  within one route); the plan's answer is cached per graph. The host chooses among these options as a chemist would,
  weighing them against the standard, well-controlled route for the kind of target. Before the check, it reads the
  procedure again in the target's context (reductant against precursor, medium and pH, precipitates, temperature and
  atmosphere against support and solvent, equipment, stabilizer, ratio); a step that would fail is changed and
  labelled *adapted*, with what its record does, so the proposal stays one procedure that runs as written, and a
  parameter the records do not state gets a typical value labelled as such. A recommendation is only optional advice
  that leaves its step valid; nothing outside the steps may change one, and the review treats that as a finding.

- **query-graph 0.2.0 answers a question that asks what to do with a proposal built from the graph (no schema
  change).** Requested by @diazr04. A question with several requirements (a composition, a phase, a size) takes one
  plan for them all and one per requirement, so the record that reaches one with other elements is found too. When the
  question asks how to make or run something, `scripts/precedents.py` runs one plan
  (`references/precedents-plan.json`: every preparation with its catalyst, composition, class, shape, size, phases and
  components) and ranks the preparations by the requirements they meet, hardest first, with the closest records for
  each requirement. A base gives the skeleton (solvent, temperatures, atmosphere, work-up) and each aspect it misses
  comes from the closest record that controls it (precursors, a capping agent, an ordering treatment), compatible with
  the skeleton and cited; only those records and the base's own variants are read whole (`scale graph recipe`). Each
  step cites a record's step and quote or is a labelled hypothesis; a composition is read on its stated basis before
  any computation; `scripts/check_quotes.py` looks every quotation up in the records named and lists their
  compositions with unit and basis; one light review by a second agent (at most five findings) looks for what the
  check cannot see, and what stays open goes in the Limits. The proposal fits in two pages, with the candidates
  considered, for a person to review before anything is run.

- **`scale_recipe` reads the document a toolkit keeps loaded (no schema change).** Requested by @diazr04: each call
  read the file again and ran the checklists of the whole document. It now reuses the loaded document, as
  `scale_query` and `scale_search` do, with its recipes' index and checklist findings made once per schema; the answer
  is the same and shares nothing with it.

- **index-sources 4.2.0 and fetch-corpus 1.2.0: Elsevier's article API, a pause through EZproxy outages, and one
  vector-store update at a time (no schema change).** Requested by @diazr04. download_open.py fetches Elsevier's open
  articles (ScienceDirect blocks scripted clients, and Elsevier is never fetched through EZproxy) from Elsevier's
  article API when a developer key is in keys.txt (`scopus:`): the key goes in a header to `api.elsevier.com` alone,
  never to a host a redirect leads to, and is never logged; requests stay at most 2.5 a second (Elsevier allows 10 a
  second and 50,000 a week); a one-page reply is no full text and is not kept; a 429 (the rate or the week's quota),
  401 or 403 ends the route for the run and leaves its sources as they were. `api.elsevier.com` is exempt from the
  blocked Elsevier hosts. download_paywalled.py reads three network or proxy errors in a row as an outage: no source
  loses a try, in the run or in the outcomes log, and the runner waits 15 min, then 30, then an hour each time instead
  of spending the day's visits on it. The vector store is updated by one process at a time (a step that finds another
  one at it leaves the update to that one), and a sentence-transformers model on an Apple GPU gives its memory back
  after each batch: two downloads updating the store at once could each outgrow the computer's memory.

- **A selectivity says what it counts and what it is a share of (breaking, schema 0.7.8 -> 0.8.0).** Answers #82.
  Selectivities of one product on different wholes (a share of converted CO with CO2 inside, of the hydrocarbons
  alone, of one pool such as the olefins) or counted differently (carbon atoms, moles, mass) are no longer put in one
  group by a scientific comparison. New contexts `selectivity_count` and `selectivity_whole`, both in the selectivity
  kind's `compare_by`, and the provisional value field `relative_to` naming the pool; `wt%` and `mass%` state mass. A
  value that states neither is compared only with such values (`not stated`); `mol%` is left unread, never guessed.
  No document needs rewriting (the migration step changes nothing); as-reported comparison is unchanged. Example,
  counterexample and competency question CQ-41 added.

- **index-sources 4.1.0 and fetch-corpus 1.1.0: a language gate, removal on request, gate rescue rules and download
  fixes (no schema change).** Requested by @diazr04. The topic gate's `english_only`
  turns away records in another language (`_lang.py`: only on clear evidence, never on Greek letters, formulas or
  element symbols) and `remove_sources.py` takes sources out on request (`--non-english`, `--ids`), each logged in full,
  its files kept under `.scripts/removed/`. Gate rescue rules (`title_any`, `journal_any`, `journal_not`) let in sources
  of the topic that never write its anchor word, and keyword screening keeps them in scope. search.py stops a secondary
  OpenAlex query early only after 25 pages in a row with nothing new (one such page used to stop it at its first
  results), asks OpenAlex for pages of 200, and takes `--queries` and `--label` for a run of its own; raw hits may be
  kept as `.jsonl.gz`, and build_list.py cuts a raw file larger than a batch at line breaks. The same-source check of a
  PDF reads it a second time with poppler's `pdftotext`, accepts the source's own DOI printed in a PDF of 3+ pages and
  names pages that are only images; fetch-corpus's `accept_pdf.py` files a rejected PDF someone has checked, and
  `import_pdfs.py` copies in the PDFs another project downloaded (one made before the rename is read as it is, never
  upgraded). download_open.py takes `--ids`, and a narrowed `--access` leaves a source with a status of its own as it
  is (an open-access-only run no longer takes sources out of the EZproxy queue); download_paywalled.py takes `--access`
  and `--dry-run` (the queue per publisher, nothing contacted); run_paywalled.sh stops on bad arguments; a run that adds
  a host to `.scripts/blocked_hosts.json` keeps the ones listed meanwhile, and listing Elsevier's SI CDN there keeps
  find_si.py and fetch_si.py off it.

- **Schema 0.7.9 (additive): an anneal, three functions of an input, how an input went in, a dispersion, six method
  families, the structure obtained and sizes as quantity kinds.** Requested by @diazr04: scale-catal 0.7.8 kept these
  parts of a synthesis as text, notes or `unmodeled`, and recorded a salt matrix as a support. All new terms are
  provisional.
  - **An anneal.** A heat treatment the source calls an anneal, held to change the solid's structure (an alloy ordered
    into an intermetallic, alloyed or crystallized), is `action: anneal`; the checklist asks it what a calcination is
    asked (temperature, time, gas, ramp and gas flow). A sample annealed apart from its preparation is a Treatment with
    `treatment_kind: annealing`.
  - **Three functions of an input.** `isolating_medium` (a salt or an oxide the particles are dispersed in so that they
    do not sinter while they are heated, washed out afterwards; it is not the support), `phase_transfer_agent` (what
    carries particles or a precursor into another liquid phase) and `antisolvent` (a liquid added to precipitate
    particles from their dispersion).
  - **How an input went in.** `HAS_INPUT.addition_mode`: `all_at_once`, `portionwise`, `dropwise` or `continuous` (its
    rate then the input's `flow_rate`).
  - **A dispersion.** `sample_kind: dispersion`, for a colloid kept as a liquid.
  - **Six method families.** `impregnation` (the source does not say pore volume or excess, which SCALE
    forbids guessing into one of the two), `chemical_vapor_impregnation`, `photochemical_reduction` and
    `radiolytic_reduction` (in solution; `photodeposition` is on a photoexcited semiconductor), `spark_ablation` and
    `arc_melting`.
  - **The structure obtained.** `architecture: bulk` (an ingot, a foil, a single crystal), and `HAS_PHASE.layer`, the
    layer a phase forms in a particle of several layers, counted from the core outward (a core,
    shells or an alloy shell per element). A single-atom alloy is recorded too (`single_atoms`, the
    isolated metal `bound_to` the host).
  - **Sizes are quantity kinds.** The kernel declares `particle_size`, `crystallite_size`, `microscopy_particle_size`
    and its spread, `hydrodynamic_size`, `dispersion_equivalent_size`, `particle_edge_length`, `shell_thickness`,
    `wire_diameter` and `film_thickness` (lengths) and `aspect_ratio`, which #64 left for when curated records used
    them, each mapped to QUDT; their units are now checked.
  - **Two fixes.** A loading is described on the link to the component it measures, as the examples
    record it (the description put it on the support link). The checklist counts the sample a preparation treats (an
    anneal of particles made in an earlier stage) as what it was made from, instead of asking it for precursors it
    does not have.
  - An example (salt-matrix-anneal: invented PtFe nanoparticles made in one stage and annealed in NaCl in another), a
    counterexample (an addition mode in other words), tests, the recipes. Existing documents keep their version; the
    migration step rewrites nothing.

- **Queries about four times faster, with the same answers (no schema change).** Requested by @hlxin. A query
  re-hashed the schema's quantity contracts twice, rebuilt a table of every link, labelled the same evidence again in
  every row, and copied its answer with `copy.deepcopy`. Now the contracts are compiled once per loaded schema, the
  links table and each evidence item's source labels are kept with the document's query `Graph`, and the answer is
  copied as plain data (`pgraph_query.detached`), still sharing no object with the document. The competency questions
  on their documents (62 runs) take 18 ms instead of 73 ms, and three broad plans on the public methanol graph (1,494
  rows) 19 ms instead of 31 ms; every answer is identical.

- **A large knowledge-graph bundle opens in the explorer a window at a time, and is searched whole (no schema
  change).** Requested by @diazr04: a bundle whose graph is larger than a browser holds as one text fails with
  "Failed to fetch", and laying out a large graph freezes the page.
  - The page reads the zip from the file a slice at a time and the graph a record at a time as it is decompressed
    (`site/bundle.js`), so it is never one text.
  - A graph of more than 60,000 records is kept whole, each record as compact text, and drawn a window at a time: its
    sources in an order (by year, the oldest first; or around a source, the sources most like it first, by what their
    records share, a thing nearly every source shares not counting) and as many records as the reader sets (the width,
    5,000 to 80,000; 30,000 to begin with). The graph's card says where the window lies ("records 30,000–60,000 of
    500,000 · 2016–2017"), and its arrows step from one window to the next, so that the windows cover the whole graph;
    a slider places the window anywhere, and a year jumps to where its sources begin. A double-click on a record draws
    around its source. Search covers every record of the bundle, drawn or not, in about a second; a match not drawn is
    drawn around its source when chosen.
  - A graph of more than 10,000 records is drawn on a canvas instead of as SVG elements, and laid out off the page's
    thread with cheaper forces (`site/layout.js`: a repulsion felt within 300 px, no collision, fewer steps), its
    records starting beside the others of their source, and the
    page stays responsive meanwhile. While the view moves, the last picture moves with it, and the graph is drawn anew
    when it stops. A click shows a record, a double-click expands it; such a graph exports as PNG. Smaller graphs are
    drawn as before.
- **The explorer names no service again (no schema change).** Requested by @diazr04: curating a source and answering
  questions in words through the service wait for new requirements (a way in without GitHub's authorization page).
  `site/config.js` names no service again: the page opens, draws and searches graphs in the browser and says the
  service is not configured, and it shows no Sign in button while there is no service. The service's code stays (the
  inbox, `SCALE_WEB_INBOX`; questions answered by Claude Code, `SCALE_WEB_ASK`), off unless set.

## v0.3.0 — 2026-10-29

Schema 0.7.8 (from 0.2.0, with breaking changes on the way: a document at an earlier version stays valid under it
and moves with `scale graph migrate`), the `scale-catal` tools 0.3.0 and nine skills (index-sources, fetch-corpus and
curate-corpus replace curate-source and curate-dataset). Since v0.2.0: quantity contracts and a scientific comparison
mode in queries; each result recorded on its own; computed energies compared under explicit definitions; syntheses,
calculation methods and many catalysis subdomains; mappings to ontology terms and to QUDT; `graphs/` with
catal-commons and contributions to it; one source into a graph (`scale source`), the web service and the graph
explorer site.

- **The explorer opens a knowledge-graph bundle (no schema change).** Requested by @hlxin: "Open a graph or bundle" in
  the explorer takes the zip `scale graph export --to kg-bundle` makes (docs/kg-bundle-format.md) as well as a graph
  file, and shows its graph like any other: its sources (the bundle's Publications), values as reported, typed
  absences, and evidence with its source and page; search works on it in the browser. The page reads the zip itself
  (`site/bundle.js`); it does not validate the bundle or check its digests. A value map (a test's conditions) now reads
  as "name: value" in a record's details instead of JSON.
- **Three fixes to the site (no schema change).** Requested by @hlxin: a contribution receipt no
  longer signs anyone in (each token the service signs names its use, and each check takes only its own); the
  reader's own graph (curated just now, or opened from a file) and a job under way are kept in the tab, and the address
  names the graph, so signing in again or reloading loses neither; a finished job's result is kept until the page says
  it has it (or an hour after the job ends), and the pages ask again when a reply is lost.
- **"Source", not "paper", on the one-source page and in the service (no schema change).** Requested by @hlxin after
  #75: the page `site/publication.html` (its title, heading and prompts), the service's messages and help (the
  inbox's and its runner's included), its README, the leaderboard's "how scoring works" and the code's descriptions
  say "source" (a paper, patent or report) where they said "paper" or "publication". The page keeps its address, a
  kept source's folder keeps its file names, and the runner's instructions to Claude Code are unchanged.
- **The inbox: Claude Code curates on the service's own computer (no schema change).** Requested by @diazr04: the
  service's computer receives the papers the page uploads and Claude Code curates each one under the schema, keeping
  every promise of the Curate dialog: the graph comes back to its owner only, contributing is a separate click, and a
  paper is kept only as the page says.
  - **The inbox** (`SCALE_WEB_INBOX`, `service/scaleweb/inbox.py`): `POST /jobs` queues the publication on the
    service's computer and answers at once; the job stays readable (`GET /jobs/{id}`, its graph signed for its owner
    each time it is read) and the page lists the reader's publications (`GET /inbox`). A PDF dropped into the queue by
    hand is curated for `SCALE_WEB_INBOX_LOGIN`.
  - **The runner** (`python -m scaleweb.runner`, started by launchd whenever the queue holds something:
    `service/launchd/`): `scale source start`, then Claude Code (`claude -p`, the curate-corpus skill appended to its
    system prompt) fills the graph until `scale source check --derive-links` passes, its problems handed back twice at
    most, then `scale source finish --public`. Claude Code runs restricted to the publication's folder, with only
    `scale source check` and `scale graph describe`, in its sandbox (which runs no other command on its own) and with no
    token in its environment. A run that records nothing fails.
  - **As the page says.** The graph is its owner's, and Contribute, a separate click, opens the bot's pull request. The
    paper is kept in the archive (`SCALE_WEB_ARCHIVE`) always under an open licence and otherwise only when its owner
    ticks the box, and leaves the inbox when the job ends; `python -m scaleweb.runner --recurate` sends the kept papers
    curated under another schema version through the inbox again.
  - **Several at once, and repeats.** Uploads sent together wait in turn; `SCALE_WEB_INBOX_WORKERS` of them are
    curated at once, each with its own Claude Code (one by default), asking Crossref for DOIs one at a time and
    waiting out its 429. Before Claude Code starts, the runner looks for
    the publication by its DOI or PDF digest in catal-commons, in the open contributions and among the same reader's
    curated jobs, and a repeat points to it. A Source record for a cited work goes back to Claude Code, since
    catal-commons takes one Source per contribution.
  - **Questions here too.** With `SCALE_WEB_ASK=claude-code`, a question in words is answered on the service's
    computer by Claude Code, by the query-graph skill, in a folder that holds the graph alone and with only the query
    commands; the plans it wrote run again through `scale query` for the page, and the records they return credit the
    commons sources, as the dialog says. Two questions are answered at a time.
- **Sign-in hardened (no schema change).** Requested by @hlxin after #72:
  each sign-in is one transaction of the tab that starts it (a random nonce the service returns, checked by the page),
  so a link carrying another person's token or their unfinished sign-in no longer signs a reader in; the OAuth state is
  used once; a return address with control characters is refused and the redirect is rebuilt from its parts, so it
  cannot add a header. The service now carries the page's address, its open graph (`#g=…`) included, through GitHub
  and back, which keeps the graph from every sign-in link, with storage blocked in part, and across tabs. Where a
  sign-in started (Curate) stays in its own tab.
- **The open graph's arrow folds its card (explorer, no schema change).** Requested by @hlxin: the arrow beside the
  open graph in the Graphs panel folds and unfolds the graph's card (its type, size, source and schema); clicking the
  row does too, or, in the schema view, goes back to the graph as before. Opening another graph shows its card unfolded.
- **The Curate dialog, short and plain, and about a source (no schema change).** Requested by @hlxin: the dialog read
  as too much to agree to. It now says in two lines what curating does, then four short points (free, private, read by
  Claude, deleted after the job unless kept); the rest folds under "More details". A source is a paper, patent or
  report, so the explorer says "source" where it said "paper" or "publication" (the dialog, the leaderboard, kept
  copies).
- **The toolbar's Curate button reads "Upload, curate, and explore" and looks like the Sign in button (no schema
  change).** Requested by @hlxin: it is an outlined button like the toolbar's others, no longer filled in the link
  colour, and its name says what it does: upload a publication, curate it into a graph, explore it.
- **Signing in keeps the graph that was open (no schema change).** Requested by @hlxin: GitHub sign-in returned the
  reader to the explorer's first graph, since the service's answer replaced the part of the address that names the
  graph open. The page now keeps it while the reader is at GitHub and opens it again; every sign-in link (the toolbar,
  Curate, a search's prompt) returns to the page as it was. The service's README says that an empty allowlist turns
  away every sign-in.
- **GitHub sign-in in the explorer's toolbar (no schema change).** Requested by @hlxin: a **Sign in** button beside
  the search bar signs a reader in with GitHub through the web service, then shows their avatar and login, with a menu
  (what the service allows today, their GitHub profile, the contributors' board, sign out). Viewing, filtering and
  searching the graphs need no account; curating a paper, contributing it and questions answered in words need the
  sign-in. Signing in from the Curate dialog returns to it; from the toolbar, to the page as it was. Without a service
  the button says sign-in opens once the service runs.
- **The explorer's toolbar: Curate stands out, the Visualization is gone (no schema change).** Requested by @hlxin:
  the Visualization (the graph's data in charts, and the Plotly script it loaded) is removed from the explorer, and
  Curate, the toolbar's one button, is filled in the link colour.
- **The graph's type opens the graph (explorer, no schema change).** Requested by @hlxin: in a graph's card, "Knowledge
  graph" is a link like the schema's, which shows the graph on the canvas, coming back from the schema view, or fitting
  the graph to the view when it is already shown; whichever of the two is shown is marked "(shown)".
- **The graph explorer on GitHub Pages, with curating, asking and contributing through the web service (no schema
  change).** Requested by @hlxin: browse and query the repository's graphs from the GitHub repository, and let anyone
  curate a paper and contribute it to catal-commons without an API key of their own.
  - **The explorer** (`site/index.html`, `scale site build`, `.github/workflows/pages.yml`): pick a curated graph or a
    graph file and see it whole (circle area by connectivity, colour by label, arrowheads in their link's colour),
    filter by label or relationship type, open a node with its verbatim evidence and neighbours and search the evidence.
    SCALE's own code runs in the browser (Pyodide). The page that curates one publication moves to
    `site/publication.html`.
  - **Curate, ask, contribute.** Signed in with GitHub, a reader drops a PDF or gives a DOI; the service curates it
    under its own budget, a DOI already in catal-commons (or in an open contribution) is answered without curating,
    and the graph opens private to the reader. A question in plain language goes to the service. One click opens the
    contribution's pull request, which a person reviews and merges. The dialog says what is shared and with whom.
  - **Rights.** An uploaded PDF needs the reader's statement that they have lawful access to it and that, as far as
    they know, its licence allows text mining with an AI tool. A paper is kept on the service (its PDF and text, in a
    private archive) only to curate it again after a schema change: always under an open licence, otherwise only when
    the reader ticks the box (unticked by default); they can withdraw it. `python -m scaleweb --recurate` curates the
    kept papers again. A rights holder is given a contact for removal.
  - **Repeats discarded on merge.** `scale graph contribute` (and the service) no longer adds a shared record the
    commons holds under another id (the same identifier, else the same name with no other formula), a value it holds
    or a link it holds; the contribution points to the held record, which gains its evidence, and a different value is
    left out for the reviewer. Repeats are reported and never counted.
  - **The leaderboard.** Each contribution is credited in `graphs/catal-commons/contributors.yaml` with its
    evidence-backed triples and checklist completeness. Score = triples x (1 + log2(1 + reach)), reach being the
    distinct (person, day) pairs whose questions it answered, counted by the service for signed-in people other than
    its contributor (only a keyed digest of the login is kept). Levels (Contributor, Curator, Senior curator, Fellow),
    all-time and 90-day boards, each contributor's papers, and how scoring works, published with the board.
  - **Fixed:** the evidence index could not be built where numpy's integers are 32 bits (WebAssembly): `bincount` is
    given the platform's integers. Nothing changes on a 64-bit machine.

- **Schema 0.7.8 (additive): the conditions of a synthesis step, the quantities of its inputs, preparations varied
  from others, and a preparation read as a recipe.** Requested by @hlxin after the synthesis vocabulary of 0.7.6 and
  0.7.7: a step's pH, stirring and fill fraction were free keys of `conditions`, a concentration was written into an
  amount, a gas was a phrase, and nothing said that one preparation was another with one thing changed. All new terms
  are provisional.
  - **A step's conditions** are its own properties: `ph`, `agitation` (stirred, tumbled, shaken, static),
    `stirring_rate`, `fill_fraction` (of a closed vessel), `gas_flow_mode` (flowing, static, vacuum, sealed; also on a
    Treatment) and `cooling_mode` (natural, controlled, quenched).
  - **An input's quantities** are on its `HAS_INPUT`: `concentration` (in the step's mixture), `stock_concentration`
    (of the solution it was added as), `fraction` (its share of a mixture or a gas, with its basis), `ratio` (to another
    input, its target) and `flow_rate`. A gas is an input of its step with its function; `protective_gas` is new for an
    inert blanket.
  - **The kernel** adds the quantity kinds `ph`, `ratio` and `rotational_frequency`, the unit `rpm`, and `VARIANT_OF`
    (a procedure carried out as another with something changed: `varied` names the properties, `changed` says it in
    the source's words; acyclic).
  - **The whole and its steps.** A Preparation's own `temperature`, `duration`, `pressure` and `atmosphere` hold only
    what the source gives for the whole; a summary of the steps is read from them, never recorded.
  - **The checklist** asks for the pH of an adsorption, a precipitation or an ion exchange, the fill fraction of a
    hydrothermal or solvothermal synthesis, whether the gas of a calcination or reduction flowed, and how a cool step
    cooled (documents pinning 0.7.8 or later).
  - **`scale graph recipe`** (and the agent tool `scale_recipe`) reads each preparation as a recipe: its stages and
    steps in order with their conditions and inputs, what the checklist does not find, its variants, and a summary
    (the highest temperature and the time, grouped by unit and never converted; the steps that state no time; the
    inputs by function; the gases; the pH).
  - An example (synthesis-conditions: Pt/SiO2 by SEA at pH 11 and pH 9; CeO2 nanorods and, from another paper, cubes at
    a higher temperature), three counterexamples, CQ-40, tests, the recipes. Existing documents keep their version; the
    migration step rewrites nothing.

- **Schema 0.7.7 (additive): ligand removal, a hold, stages in the checklist, and fits.** Four things 0.7.6 could not
  say or checked wrongly in a colloidal synthesis. All new terms are provisional.
  - **Ligand removal.** A step that takes capping ligands or surfactants off the particles is `action: remove_ligands`
    (it is not a wash, an etch or a ligand exchange), and what removes them is `synthesis_function:
    ligand_removal_agent`.
  - **A hold.** A step that keeps a temperature already reached is `action: hold`; the checklist asks it its
    temperature and duration, not a ramp, which a heated step is asked.
  - **Stages in the checklist.** A preparation whose stages are preparations of their own lists their families; what
    controls a colloid's growth, and an ALD's co-reactant, are now found on a stage of that family, which is asked on
    its own (0.7.6 asked the whole and found nothing).
  - **Fits.** A spectral fit and a numerical transport check are asked their `result_values`, the result entries the
    recipes record, instead of the older `results` map, which 0.7.6 asked for and so counted recorded results as
    missing.
  - An example (staged-colloid), a counterexample (the ligand-removal action given as an input's function), tests, the
    recipes.
    Existing documents keep 0.7.6; the migration step rewrites nothing.

- **Schema 0.7.6 (additive): syntheses of heterogeneous catalysts by any method, chemistry and strategy.** Requested
  by @hlxin: the schema recorded a preparation's steps with their conditions but not what kind of synthesis it was,
  what each chemical did in it, what it was designed to achieve or the structure it gave, so a question about capping
  agents, structure-directing agents, shapes, facets or single-atom syntheses came back as a schema gap. All new
  terms are provisional.
  - **The method and the strategy.** A Preparation lists its method families (`preparation_methods`, 59 values from
    impregnation, ion exchange, strong electrostatic adsorption and deposition-precipitation through sol-gel,
    hydrothermal, colloidal, polyol, seeded growth and hot injection, solid-state, mechanochemical, pyrolysis, thermal
    shock and exsolution, flame spray pyrolysis, CVD, ALD, PVD and cluster deposition, electrodeposition, dealloying and
    templating), what the source says it is designed to control (`design_aims`) and how (`strategy`), how much one run
    made (`batch_scale`) and what it gave (`outcomes`). A stage made by a method of its own is a Preparation `PART_OF`
    the whole.
  - **What each input does.** `HAS_INPUT.synthesis_function` (reducing agent, capping agent, shape- and
    structure-directing agent, template, mineralizer, linker, modulator, fuel, carbon or nitrogen source, etchant,
    co-reactant and 21 more), several per input where the source says so; the kernel's role stays. A domain file can
    now add properties to a kernel edge type it sees (`adds_properties`), as it could to a label.
  - **What drives a step.** `ProcedureStep.energy_input` (thermal, microwave, ultrasound, mechanical,
    electrochemical, light, laser, plasma, flame, Joule heating, electron or ion beam), `repetitions` for a step
    repeated as one block with its sub-steps `PART_OF` it (an ALD cycle), and 28 more actions (inject, reflux,
    crystallize, centrifuge, sonicate, exchange, deposit, pyrolyze, leach, etch, replace, mill, spray, dose, purge,
    carburize, nitridize, …).
  - **The structure obtained.** A CatalystState states its `particle_shape`, `architecture` (single atoms, clusters,
    core-shell, yolk-shell, intermetallic, encapsulated, egg-shell, …), `exposed_facets` and `dimensionality`; it is
    `REACHED_BY` the preparation and `DETERMINED_BY` what shows it. That an aim was reached, or how the structure
    formed, stays the authors' Claim.
  - **The checklist** asks a Preparation for its method, families, output, steps and precursors; a colloidal synthesis
    for what controls its growth; an ALD for its co-reactant; a synthesis with a structural aim for the structure
    observed; a heated step for its temperature, time, gas and ramp (should items, provisional).
  - 31 mappings of the method families and step actions to CHMO terms (one to OBI's centrifugation); the recipes (Syntheses by any method, with a table by
    family) and section G of the preparation reporting checklist; an example of six syntheses (synthesis-examples),
    CQ-37 to CQ-39, four counterexamples, tests. Existing documents keep 0.7.5; the migration step rewrites nothing.

- **Schema 0.7.5 (additive): the methods calculations apply, benchmarks of a method, and failed calculations.**
  Requested by @hlxin (computational records for corpora that mix in silico and physical experiments). A calculation
  named its functional only in text (`level_of_theory`), so a benchmark of a functional or a limitation a source states
  about it could not be found from the calculations that use it, and nothing said why a calculation failed. All new
  terms are provisional.
  - **Methods as records.** A Method (kernel) is a named method or approximation: an exchange-correlation functional
    (with its rung, `functional_class`), a dispersion correction (its variant, such as D3's damping, in `version`), a
    basis set, a pseudopotential set, a solvation model, a family of interatomic potentials or a statistical method,
    with its `aliases` and defining `reference`. An experiment `USES_METHOD` it; `level_of_theory` keeps the name the
    source gives, and the validator warns when it is none of the names of the electronic-structure method the
    calculation uses. A benchmark `EVALUATES` the Method (`evaluation_kind: benchmark`), and a limitation a source states
    is a Claim `ABOUT` it.
  - **Failures.** An experiment that failed or was aborted states why (`status_reason`, kernel); a Computation states
    what stopped it (`failure_kind`: electronic_not_converged, geometry_not_converged, saddle_point_not_found,
    unintended_state, numerical_error, resource_limit, input_error, software_error). The checklist asks a failed
    calculation for both; the rerun that succeeded `REPLICATES` it.
  - **Identifiers.** Schemes for a functional's libxc names (`GGA_X_RPBE+GGA_C_PBE`, which tells RPBE from revPBE), a
    Catalysis-Hub.org publication and a NOMAD entry.
  - **Why these first.** Papers that combine DFT or microkinetics with experiments cite their functional, often
    benchmark it against reference values and state its limitations, and may name D3 without its damping.
  - An example (method-examples), CQ-35 and CQ-36, three counterexamples, tests. Existing documents keep 0.7.4; the
    migration step rewrites nothing.

- **Fewer skills, named for what they act on.** `curate-source` and `curate-dataset` are merged into **`curate-corpus`**
  (version 0.3.0): one skill curates one publication, one data file (its section *A data file*) or a frozen corpus of
  many sources (a run through subagents with a second reading, `references/runs.md` and `scripts/curate_run.py`).
  `scale call skills` and the MCP prompts still find it by the old names (`renamed_from`). The literature skill
  `paper-acquisition` becomes **`index-sources`** (version 4.0.0), listed in `scale-release.yaml`; `curate-topic` is
  replaced by the request table in `skills/README.md`. What is catalysis's, not the skills' (the topic vocabulary,
  the CO2 reduction paper index's filter and query tool) moves to `graphs/catal-commons/literature/`; index-sources
  reads its vocabulary from a path, `$INDEX_SOURCES_VOCAB`, the project's `.scripts/vocab.json` or that file.
- **Sources, not papers; fetching is its own skill.** The literature skills follow SCALE's names: a *source* is a
  paper, preprint, patent, thesis or report (SCALE's `Source`; a dataset found with them becomes a `Dataset` when
  curated), the services that find them are *databases*, and `sources/index.db` is *the index* (it was
  `publications/papers.db`): tables `sources`, `source_*`, `databases`, `source_databases`, `topics` and
  `source_topics` (were `collections`), columns `source_id`, `licence*` (SCALE's spelling) and `retrieved_from`,
  `retrieved_url`, `retrieved_on` (as SCALE's `Source` names them). A topic's PDFs are in `sources/<topic>/files/`,
  the machine-wide keys in `~/.scale/sources/`; `database.md` maps the index's document types to `Source.kind`. A project made before is upgraded in place the first time a script opens it (`upgrade.py
  --db` for a database that came alone, such as a shared catalog). index-sources' download mode becomes
  **`fetch-corpus`** (version 1.0.0): it fetches the files of a frozen corpus (`--corpus`), paywalled ones only
  through the library's EZproxy, and `settle_corpus.py` records in the manifest which files it got and why the others
  are missing. `freeze_corpus.py` now selects a corpus by its rule before anything is fetched, so a part of a large
  catalog is fetched without making a subtopic.

- **Schema 0.7.4 (additive): one analysis kind for how much of a rate is heating, for any driving force.** Requested by
  @hlxin (ThermalContributionAnalysis was the one analysis that was a record type of its own, it covered light only,
  and its results were fields of its own). An Analysis may now be of kind thermal_contribution: it separates the
  heating a driving force causes from its other effects on a rate (light, a plasma, a field, a current), HAS_INPUT the
  driven test and the controls it compares, states its partition_method (now the analysis's, with the general
  control_at_matched_temperature beside dark_control_at_matched_temperature) and gives the shares as result entries.
  ThermalContributionAnalysis is deprecated, the first record type to be: it stays valid, inherits partition_method
  from Analysis, and a document of 0.7.4 or later that uses it is told what replaces it (a warning; `scale graph
  describe` says it too). The light checklist accepts either form; a new case asks a thermal_contribution analysis for
  its method, partition, results, limitations and the test it separates (one driven by something besides heat). A
  synthetic example (`thermal-examples/thermal-contribution.json`, light and a plasma), CQ-34, a counterexample and
  tests.

- **Schema 0.7.3 (additive): tests driven by a program, the analyses of their responses, and fitted kinetic
  constants.** Requested by @hlxin (grow toward transient kinetics). SCALE could say that a test was operated
  dynamically (an Operation's pattern, period and segments), but not the levels it switched between, a pulse, a
  pseudo-random sequence, what t = 0 was or whether the program could be rebuilt; nor what an isotope switch or a
  modulation measured, nor how a fit treated its reactor. All new terms are provisional.
  - **The program.** An Operation states its waveform (square, sinusoidal, triangular, pulse_train,
    pseudo_random_binary), its levels (numbers, or text values such as 12CO and 13CO), amplitude, a pulse's amount and
    width, a sequence's length and bit duration, a segment's label (the half-cycles of a chemical loop), what t = 0 is
    (time_origin) and how much of it the source gives (program_detail: exact, parametric, descriptive). A time series
    states its time resolution, its delay and whether it was corrected for it; a DURING link how the observation and the
    kinetics were synchronized.
  - **What the responses give.** An Analysis may be an isotopic_transient, pulse_response, modulation_excitation,
    step_response or frequency_response, with new kinds of result: surface_residence_time and
    surface_intermediate_amount (an isotope switch at steady state; Shannon and Goodwin, Chem. Rev. 1995), phase_delay
    (phase-sensitive detection; Urakawa, Burgi and Baiker, Chem. Eng. Sci. 2008) and response_time_constant, each
    compared by the species it is of. A modulation analysis states what its delays are measured against
    (phase_reference: the stimulus or another species' response, phase_reference_species), the modulation_period and
    the demodulation_harmonic, and a phase delay is compared only within one reference, period (its exact number) and
    harmonic; a delay without a reference or a period, or recorded on a test with no analysis, is left out (a context
    may read a producer whose label lacks its property as stating none: without_property). That a species is an
    intermediate or a spectator stays a Claim the analysis supports.
  - **Fitted constants.** A kinetic fit states its reactor_model (differential, stirred_tank, plug_flow,
    axial_dispersion, batch, knudsen_pulse), rate_basis, concentration_measure (and standard_pressure) and
    thermodynamic_consistency (Mhadeshwar, Wang and Vlachos, J. Phys. Chem. B 2003); a value states how its interval was
    obtained (interval_method: curvature, profile_likelihood, bootstrap, bayesian_posterior, …) and, when fitted,
    whether the data determine it (identifiability; Raue et al., Bioinformatics 2009). A comparison of a step's
    activation energy shows each value's reactor treatment and names a group that mixes treatments.
  - **Fixed (the tools, every schema version with the contract, 0.7.0 on):** a value whose producer states no charge
    treatment was left out of a scientific comparison as missing_context; it is now compared with the others that
    state none ("not stated"), as the contract has said since 0.7.0.
  - An example (transient-examples), CQ-31 to CQ-33, six counterexamples, the checklist's cases for pseudo-random,
    periodic and pulsed programs, transient analyses (a modulation analysis's reference, period and harmonic) and
    kinetic fits. Existing documents keep 0.7.2; the migration
    step rewrites nothing.

- **Schema 0.7.2 (additive): what TRACE-AI asks of agentic catalysis, and who checked the records an agent
  extracted.** Requested by @hlxin. TRACE-AI (Xin et al., Chem Catal. 2026, doi:10.1016/j.checat.2026.101755) is the
  reporting checklist for catalysis enabled by AI: data, models, workflow and executable artifacts (items A1-D3). SCALE
  could record a model and its validations, but not most of what TRACE-AI asks, and it said nothing of how its own
  records were curated. All new terms are provisional.
  - **Agentic campaigns.** A Design states its autonomy_level as the source declares it (TRACE-AI's A0-A5), its
    human_oversight, interventions and intervention_count, the agent_policy and objectives, safety_bounds and
    safety_measures, why it stopped (stop_reason, beside stopping_criterion), what it did with failed or excluded runs
    (negative_results_policy, excluded_count) and what changed unplanned (post_hoc_changes). A proposal's PROPOSED_BY
    says what a person decided about it (human_decision). The catalysis checklist asks an adaptive design for them.
  - **Models and their validations.** A Model states its architecture, hyperparameters, training_objective, pretraining
    and uncertainty_method, with the uncertainty it reports (uncertainty_components), how that was checked
    (uncertainty_calibration) and used (uncertainty_use). A validation's EVALUATES states how it split the data
    (split_strategy: random, grouped, time_based, out_of_distribution, prospective, external; grouped_by, folds,
    split_seed, preprocessing_within_split) and what its results reflect (generalization). A validation that states
    it split one table (random, grouped, time-based, out of distribution) is no longer flagged for sharing that dataset
    with the fit (the folds of a cross-validation), nor for what both reach only through it; an observation both take
    directly, or a record reached through another dataset, is still flagged, and so is a validation called external or
    prospective on the training data. A Dataset may be a notebook.
  - **How the records were curated, and who checked them.** A stewardship's autonomy_level says how much of the
    curation an agent did (TRACE-AI's scale read for extraction). graph.checks records each check a person made of
    records against their source (record_check): who, when, which records, what against what, the fields checked,
    wrong and missed (the extraction's precision and recall), the outcome, and warnings acknowledged with a reason,
    which validation lists apart from the open ones (an acknowledgement matches exactly one warning). A filtered view,
    a bundle or a graph of some sources keeps the checks of the records it holds, leaves no id of a record it leaves
    out, and drops the counts of a check it keeps only in part (a record left out, or one with a value or an evidence
    item cut). `scale review sample` returns the check to fill in.
  - **`scale trace-ai G [--source ID]`** (agent tool `scale_trace_ai`) reads the checklist on a graph's records
    (domain/reporting/trace-ai.yaml: query plans per item): what they support, partly or not at all, what does not
    apply and why, and what a person checks in the source; it flags a random split and a metric stated without its
    uncertainty, and says how the records were curated. Items about a model, a dataset or a campaign are read record
    by record. A plan that asks for a value an older vocabulary lacks is reported as not assessed
    (`schema_gaps(..., values=True)`); a query's own answers are unchanged. It decides nothing about a source. See
    docs/trace-ai.md.
  - An example (agentic-examples), CQ-29 and CQ-30, five counterexamples. Existing documents keep 0.7.1; the migration
    step rewrites nothing.

- **Identifiers on records checked by their scheme (no schema change).** Requested by @hlxin (stronger connections to
  outside resources). A record's `identifiers` (a DOI, an InChIKey, a CAS number, an EC number, …) and a technique's
  `technique_id` were free text that nothing checked, so a misspelt identifier or a technique written as "XRD"
  pointed nowhere. Now core/mappings/identifiers.yaml lists 17 schemes with their patterns and resolvers, and the
  validator warns, never rejects, about an identifier that does not match its scheme or fails its check digit (CAS,
  ORCID), and about a `technique_id` or `method_id` that is no ontology term. The curation recipes list the Chemical
  Methods Ontology terms of 32 common characterization techniques (XRD is CHMO:0000156). The real graphs gain no
  warning. See docs/mappings.md.

- **Schema 0.7.1 (additive): terms for the subdomains of catalysis research SCALE lacked.** Requested by @hlxin (use
  what the ontologies for catalysis know to develop the catalysis schema). Mapping SCALE onto the fourteen subdomains of
  Ontologies4Cat (Behr, Borgelt and Kockmann 2024, doi:10.1186/s13321-024-00807-2) showed four that SCALE did not
  cover; the survey found no ontology that contains two of them (homogeneous catalysis; heat, transport and kinetic
  data) and one each for the other two. All new terms are provisional.
  - **Biocatalysis.** A catalyst of family enzyme or whole_cell; the enzyme a macromolecule, named with its EC number;
    the roles cofactor and solvent; the kinds enzyme_activity (per time in the enzyme unit, U, or the katal, with their
    prefixes; per mass, U/mg; per volume, U/mL; what it is divided by named or stated) and michaelis_constant. Basis:
    the Systems Biology Ontology's enzyme activity, specific activity and Michaelis constant.
  - **Homogeneous catalysis.** The roles ligand and cocatalyst (the photoelectrode's description already named a
    cocatalyst role that did not exist); the kind turnover_number (dimensionless, the amount of catalyst or the count of
    sites it is divided by named or stated), never compared with a turnover frequency.
  - **Heat, transport and kinetic data.** The kinds transport_criterion, compared by the criterion its definition
    names (Weisz-Prater, Mears, Carberry, Anderson) and, for a Mears criterion, by the transport it judges (mass or
    heat transfer, to, in or across the particles), since Mears gave several; effectiveness_factor, internal or
    overall; thiele_modulus, by its length (the particle radius, or its volume over its external surface) and its
    form (first order or generalized). A value that does not say is left out of a comparison, never guessed. A
    transport check kept its criterion values as untyped results before. Basis: Fogler's chapter on diffusion and
    reaction; Mears (1971); Aris (1957); Bischoff (1965).
  - **Energy.** The kind energy_consumption (energy per amount or per mass of product; a new dimension, specific
    energy), compared by the energy it counts (electrical, heat, every input) and its boundary (the device, or the
    process with its separation).
  - **How the source describes the catalysis.** A test's catalysis_mode (heterogeneous, homogeneous, biocatalytic),
    as the source says it, never inferred.
  - Mapped where an ontology defines them (REX's homogeneous and heterogeneous catalysis, SBO's enzyme, ChEBI's ligand,
    solvent and cofactor, QUDT's enzyme unit and katal; QUDT's catalytic activity and specific energy as related). An
    example (area-examples), CQ-27 and CQ-28, three counterexamples. The examples move to 0.7.1 (their version line only); the migration step rewrites nothing.

- **Units and quantity kinds mapped to QUDT (no schema change).** Requested by @hlxin (stronger connections to
  ontologies). SCALE's units and kinds of quantity named no external term, so a unit could not be matched with another
  system's or converted by a units service. Now 106 units are mapped to QUDT 3.5.3 (°C is unit:DEG_C, mL/min is
  unit:MilliL-PER-MIN, mostly exact) and 28 quantity kinds to QUDT quantity kinds (temperature, pressure, current
  density, …). Where SCALE leaves a unit open, the mapping says so: a gallon, a ton, a calorie or a Btu maps to each of
  QUDT's definitions as narrower, a normal or standard volume as close (QUDT counts it as an amount of substance, so
  its conversion factors do not apply). A kind is broader only where QUDT's kind holds in every unit SCALE reads it
  in; a reaction energy (eV or kJ/mol), a current density (QUDT's is a local vector) and a product amount are
  related. An enzyme's turnover frequency at saturation is SBO's catalytic rate constant (kcat). Every term was looked up in the QUDT release files and EBI OLS; none is
  deprecated. See docs/mappings.md.

- **SCALE's terms mapped to ontology terms (no schema change).** Requested by @hlxin: use what the ontologies for
  catalysis know, and make SCALE's connection to them stronger, without SCALE taking its meaning from an ontology.
  Before, the kernel named related vocabulary terms in words only (`maps_to: OBI planned process`), and no catalysis
  term was mapped. Now 135 mappings give each term's identifier and say how close it is (exact, close, broader,
  narrower or related): the kernel's labels and edge types to OBI, IAO, COB, SIO, STATO, SEPIO, BFO, RO, PROV, DCAT,
  Dublin Core, FOAF, Schema.org and SOSA; the catalysis labels and values to ChEBI, the Chemical Methods Ontology, REX,
  MOP, the Allotrope Foundation Ontology, OBI, CHEMINF, EDAM and ENVO (calcination is CHMO:0001467; a reference
  electrode is exactly CHMO:0002345). They sit beside the schema (core/mappings/, domain/mappings/), with a registry of
  the ontologies they cite, so a mapping is corrected without a new schema version. `scale domains check` keeps every
  mapping on a term of the schema and of a registered ontology; `describe` shows them; `scale schema mappings` lists
  them and exports a layer's set as SSSOM. Every term was looked up in the ontology's current release: two that the
  kernel names in words are obsolete in OBI (planned process, device), and their mappings name COB terms instead (an
  experiment or a procedure is COB's planned process; only a completed one is its completely executed planned
  process, since SCALE also records proposed, running and failed ones). The catalysis set also records the fourteen subdomains of catalysis research by which Ontologies4Cat
  classifies ontologies (Behr, Borgelt and Kockmann, J. Cheminform. 2024, 16, 16, doi:10.1186/s13321-024-00807-2),
  with the SCALE terms that record each and what SCALE lacks (biocatalysis; a ligand role and a turnover number; transport
  criteria; energy use beyond plasma and cost). See docs/mappings.md.

- **Schema 0.7.0 (breaking): computed energies and kinetic parameters are compared under explicit definitions.**
  Requested by @hlxin ("Define computational energy and mechanism comparison requirements"). Before, a computed
  adsorption energy was a number in eV like any other: a scientific comparison could rank an electronic adsorption
  energy with an adsorption free energy, energies relative to different reference molecules, constant-charge and
  constant-potential results, or values whose method was never stated.
  - **Kinds of energy.** The kernel names eight kinds (provisional): total electronic energy, reaction energy (an
    adsorption energy is one), reaction enthalpy, reaction free energy, an elementary step's activation energy and
    activation free energy, the apparent activation energy of an overall rate, and the degree of rate control. An
    energy is in eV, kJ/mol, Ha or Ry; an activation energy also in K (Ea/R, as Cantera allows). A comparison never
    puts two kinds in one group, even in one unit (this also keeps a fraction and an efficiency apart).
  - **What makes two energies comparable.** A reaction, adsorption or activation energy names the reaction or step it
    is the energy change of; that reaction's reactants and products, with their coefficients, are its reference states
    (O relative to H2O and H2 is another energy than O relative to O2). The computation that produced it states its
    level of theory (the functional) and whether it held the charge or the potential constant. A value that states no
    reaction, or whose computation states no level of theory, is left out of a comparison with that reason; one whose
    charge treatment is not stated is compared only with others that do not state it. A constant-charge result that an
    analysis converted to constant potential is compared with constant-potential ones. Basis: Catalysis-Hub (Winther et
    al. 2019, doi:10.1038/s41597-019-0081-y: energies from different codes and functionals are not necessarily directly
    comparable); constant inner potential DFT (Melander et al. 2024, doi:10.1038/s41524-023-01184-4).
  - **Shown, not grouped.** The dispersion correction, +U, spin treatment, solvation, temperature, pressure and
    electrode potential of the computation are shown with each compared value, and a group that mixes them is named; the
    validator warns when a free energy or an enthalpy states no temperature. Basis: AQCat25 (Allam et al. 2026,
    doi:10.1038/s41524-026-02099-6: spin treatment can change an adsorption energy by about 1 eV on magnetic surfaces).
  - **Computations.** A Computation states its kind (electronic structure, machine-learned, microkinetic, …), its level
    of theory, dispersion, +U, spin, solvation, charge treatment and numerical settings; input files, environment and
    structures stay in versioned, checksummed Datasets (a model's new `stored_in`). A state computed on a structure model
    has no specimen of its own; the model says which specimen or state it stands for, and what that assumes
    (`REPRESENTS` with `aspect` and `assumptions`). A machine-learned prediction names its model, checkpoint, training
    data and validations; the validator reports a validation made on the data the model was fitted to.
  - **Kinetic parameters.** An elementary step's activation and reaction energies, and a degree of rate control, are bound
    to their kinds (the breaking part: their units are now checked). An apparent activation energy from an Arrhenius fit
    is its own kind, never returned as a step's barrier; a degree of rate control is shown with the temperature and
    pressure of the run that found it.
  - **Balances.** The validator reports whether a reaction's or a step's recorded participants balance in atoms and in
    charge, each check on its own, naming what it lacks (a species whose charge is not stated is never taken as
    neutral). An imbalance is a warning; the source's `balance_status` is kept as it is. Basis: Cantera's element
    balance check.
  - **Examples and questions:** a synthetic computation example (domain/examples/scale-catal/computation-examples/) and
    CQ-23 to CQ-26; three counterexamples; recipes in skills/curate-corpus/references/recipes.md (Computational details).
  - **Migration:** the 0.6.0 -> 0.7.0 rule rewrites nothing; it stops on a value it cannot map (an activation energy in
    volts, an adsorption energy whose target is the adsorbate). Every example document moved to 0.7.0 unchanged.
  - **Also:** an `order_by` can rank a property of a link bound with `edge_as` (it returned nothing before).

- **Recording recipes for preparations and characterizations, with examples and competency questions (no schema
  change; scale-catal 0.6.0).** Requested by @hlxin ("Add reproducible synthesis and characterization recipes").
  - **Recipes** (skills/curate-corpus/references/recipes.md): the batch, its purchased lots and its steps; supported-
    metal impregnation; precipitation and coprecipitation; activation, storage, transfer and reaction history; what
    every characterization keeps (specimen and state, settings, standards and calibration, raw data, processing and
    fitting); XAS; electron-microscopy size distributions; chemisorption and site titration; physisorption; sizes from
    different techniques; nominal, bulk and surface composition. Each uses fields the schema has, and a test checks
    that every label, link and property the recipes name is declared.
  - **Examples** (domain/examples/scale-catal/preparation-examples/, synthetic): two impregnated batches of one
    nominal formula with their lots, histories and characterizations, and two purchased lots of a commercial catalyst;
    two coprecipitations in opposite orders of addition, with what the paper leaves unstated; a high-entropy alloy's
    nominal, bulk, surface and working-state compositions and three sizes.
  - **Questions:** CQ-18 to CQ-22 (how batches of one nominal catalyst differ; nominal and measured compositions, with
    a supported comparison and a missing-context one; sizes by technique; what a fitted coordination number rests on;
    what a source leaves unstated).
  - **Reporting:** a companion checklist, domain/docs/reporting/catalyst-preparation-reporting.md (draft 0.1).
  - **Conventions, not schema:** characterization measurands are named in their Variable's `quantity_kind`
    (`microscopy_particle_size`, `crystallite_size`, `hydrodynamic_size`, `count`, …), recorded as stated and not unit-checked
    until the kernel declares them; a distribution's statistics are separate results.

- **Schema 0.6.0 (breaking): site populations belong to a catalyst state, a turnover frequency says how it was
  calculated, and operando means characterized while the kinetics are measured.** Requested by @hlxin ("Scope site
  populations and activity assignments to catalyst states"). Before, a site could be attached only to a catalyst or a sample, so a population counted
  after reduction read as the population under reaction too, and the schema had no place for the count a turnover
  frequency was divided by.
  - **Sites in a state.** `HAS_SITE` can start from a `CatalystState` and holds for that state only, so nothing is
    carried to another state or from a sample to its states. It takes four values (provisional): `population_fraction`
    (a share of a stated whole), `site_density`, `exposed_metal_count` (the exposed atoms counted) and `site_inventory`
    (the sites a rate is divided by). Each keeps its origin (measured, derived, computed, assumed), its uncertainty or
    bound, what produced it and its evidence. What a count assumes goes in the counting Model's `assumptions`. A
    computed population sits on a state of the model, and a count for the formulation on a state of the Catalyst, with
    no specimen added. The kernel gains the kinds `site_fraction`, `site_density` and `site_count` and the count-per-area
    and count-per-mass dimensions.
  - **Turnover frequencies (the breaking part).** A turnover frequency is used as reported and says how it was
    calculated: the count it is divided by (`normalized_by`) and, in its `basis` or `definition`, what was counted as
    sites and how. One that says none of it is a warning, never an error (the denominator's `unstated: warning`).
    Rates of one product on different counts (per exposed atom, per site of a kind, per atom) are compared as
    reported, each row showing its basis and count; a rate is compared only with rates of the same product, as
    selectivities and yields are, so one that names no product is left out of a scientific comparison as missing
    context. Its denominator must be a site count or a site density, and may be per gram. A value divided by a
    one-sided bound that does not state its own bound is a warning; it stays in comparisons, its row showing the
    bound.
  - **Assignments.** Which phase, site or species is active, a spectator, a precursor or an inhibitor is a `Claim`
    with named `ABOUT` roles, supported or contradicted by the records it rests on (`premise_refs`). Co-active is left
    out, an open point of the reporting draft. This
    replaces the `ACTIVE_FOR` link the reporting draft had planned. No new label: the example shows the existing
    records express and query it.
  - **Operando.** Operando now means characterized while the kinetics are measured (before: "under reaction
    conditions while activity is measured or runs"). `observation_mode` stays the source's label, kept as reported.
    `DURING` states which specimen was observed, whether the kinetics were measured while the observation was made
    (`timing`: simultaneous or sequential) and what of them (`kinetics`: measured, matched to a conventional reactor or
    cell with its test as `benchmark`, products only detected, not measured); all provisional. A new checklist case
    asks an observation the source calls operando for the kinetics measured on the same specimen at the same time
    (`kinetics_while_characterizing`, a should item): a missing one lowers completeness, never validity.
  - **Spectra and fits.** `Analysis.analysis_kind: spectral_fit` and `Analysis.limitations` keep a fit, its
    alternatives and what it cannot tell apart, separate from the spectrum and from the claim drawn from it. The
    description of ensemble sampling no longer says categorically that an ensemble signal cannot tell phases apart:
    that depends on the technique, the data, the references and the model.
  - **Queries.** A `field` step can follow `normalized_by` into a link (`link`, `end`, `edge_as`), so a rate reaches
    the state and the site of its denominator.
  - **Examples and questions.** A new public example (`domain/examples/scale-catal/state-site-examples/`) and CQ-14 to
    CQ-17 (CQ-12 and CQ-13 are left to open pull requests). Six invalid examples cover the new rules. The 0.5.0
    examples and invalid examples are re-pinned to 0.6.0. The reporting draft (0.2) and the roadmap say what is done.
  - **Migration.** `scale graph migrate` rewrites nothing. It stops on a turnover frequency whose product is not a
    chemical species, or whose denominator is not a site count or density. A turnover frequency that names no product
    stays valid, but is no longer compared scientifically, and one that does not say how it was calculated is warned
    about. The kernel's meta-analysis example has four such rates: it pins 0.2.0 and is left as it is.
  - **Sources.** Wrasman et al. 2024 (doi:10.1016/j.jcat.2024.115451) on site counting, Meyer et al. 2024
    (doi:10.1016/j.jcat.2024.115369) on XAS, and Tackett et al. 2026 (doi:10.1021/acscatal.6c01946) on operando
    studies; the checklist cases cite them.

- **Schema 0.5.2 (additive): a product reported as a lump.** Answers #39. `ProductLump` (provisional) records a
  product the source reports as a fraction, a class or a carbon-number window rather than a species (C5-C11, gasoline
  range, "C2+"), with `SUBSET_OF` for a lump inside a wider one; `HAS_OUTPUT.to` and `PRODUCES.to` accept it (17 targets
  loosened). Existing records move unchanged (no migration rule). The selectivity sum check warns when selectivities of
  one record to a lump and to a lump or species it overlaps exceed 100 %; it drops containers (a lump that contains
  others) from the sum, reads no `result_values`, and cannot declare a species inside a lump. Fixtures, five
  counterexamples and competency question CQ-13 are added.
- **Query fix (#38): a value below its detection or quantification limit is read as an upper bound at its limit.** A
  numeric filter (`graph query`) left such a value out with the reason `below_detection_limit`; it now passes `le`/`lt`
  and fails `ge`/`gt` when every number below the limit decides, is left out as `one_sided_bound` when the limit
  straddles the filter, and never holds for `eq`/`in`. No schema change.
- **Schema 0.5.1 (additive): bifunctional (tandem) catalysts.** Requested by @hlxin (#40). A catalyst of two or more
  components that perform different steps (an oxide that activates CO, a zeolite that couples or isomerizes) can now
  say what each component does and how they are combined. `HAS_COMPONENT.function` lists the Reaction records a
  component performs; a Catalyst has `integration_mode` (granule mixture, core-shell, supported-on, dual bed),
  `integration_scale` and `site_proximity` (the authors' description). All are provisional. Competency question CQ-12
  and a fixture with five counterexamples cover them; CQ-01 to CQ-11 are unchanged. Records of earlier versions need
  no change.
- **Bundle schema: an endpoint declared `ANY` is exported unconstrained (tooling; no schema version raised).** Requested
  in #44. `REVISES` (both ends) and the targets of `HAS_INPUT`, `HAS_OUTPUT`, `ABOUT` and `INCLUDES`, which the
  kernel declares `ANY`, were written as all 55 kinds in the bundle's `edge_types`; they are now `[]`, which the
  conformance check reads as unconstrained, and so is `REPORTED_IN`'s source (any entity reports; its target stays
  `Publication`). The declared kind pairs drop from 6,014 to 1,395, the pairs the schema types; the pairs that occur
  are left to consumers to draw from the data. The other typed lists (`HAS_PART` 14 x 14, `PART_OF`, `PRECEDES` and
  the like) stay as the schema declares them; narrowing them is a separate schema change. The spec, its digest and the
  frozen versions are untouched.
- **Schema 0.5.0 (breaking): the checklist says when a test's reporting cannot be judged, and checks the evidence a
  reading needs.** Requested by @hlxin ("Check reporting applicability and connected kinetic evidence"). Before, a test
  that listed no driving force matched none of the checklist's driving-force cases, so a test stripped of every
  electrochemical item looked complete. The checklist could also read only a test's own fields and outgoing links, never
  a transport check or a control pointing at it.
  - **Applicability.** The catalysis checklist applies a test's cases by its `driving_forces` (`applies_by`). A test that
    lists none has unknown applicability: its driving-force items are neither checked nor met, and the report is never
    complete. An equilibrium estimate stays exempt. Documents pinned to an earlier version keep that version's reading.
  - **Connected evidence.** A checklist item can look for records linked to a test, up to two links away, in either
    direction. A test records what the source reads it as showing (`CatalyticTest.interpretations`, provisional), and
    each reading asks for its own evidence, as should items:
    - intrinsic kinetics: a transport check (an Analysis with `analysis_kind: transport_check`) whose new
      `evaluation_basis` says it was asserted, computed or tested; one that is more than asserted;
    - system performance: its reactor or cell, and no transport check;
    - light and heat separated: a dark control matched at a stated place and time, or a `ThermalContributionAnalysis`.
      A non-thermal effect needs the match at the illuminated surface, since a bulk match alone does not show it;
    - plasma-catalyst synergy: the plasma alone and the catalyst alone at the same temperature;
    - performance stability: a time series. Material stability needs the catalyst characterized during or after the
      test, because a constant performance trace alone does not show it.

    No conversion level, criterion value or control is required of every test. These follow the catalyst-testing
    chapter of the community report on rigor and reproducibility (Schweitzer, Gounder and Rioux 2023,
    doi:10.5281/zenodo.8029159) and Van Turnhout et al. 2025 (doi:10.1039/D5EY00027K), and the cases cite their
    sources.
  - **Controls and power.** `DARK_CONTROL_FOR` now states `control_kind` and `differs_in`, as `CONTROL_FOR` does (#41),
    and where and over which time the temperature was matched. `power_supply_input` keeps what the plasma supply draws
    apart from the plasma power (`discharge_power`).
  - **Queries.** A step on an edge type also follows the edge types that specialize it: a `CONTROL_FOR` step finds dark
    controls.
  - **Examples and questions.** New public examples (`domain/examples/scale-catal/evidence-examples/`) show transport
    checks by basis, dark controls, plasma controls, a heating ramp and the stability of replicate electrodes. CQ-09,
    CQ-10 and CQ-11 are new. The reporting guidance no longer calls transport checks unmodeled.
  - **Migration.** `scale graph migrate` changes no values and stops on nothing. Only what the checklist reports changes.
- **Schema 0.4.0 (breaking): each result recorded on its own, and queries that keep one result together.** Requested
  by @hlxin ("Make product measurements and their analytical context queryable"). Before, a query checked each
  condition on a test's results separately. Two analyses that reported a methanol yield of 40 % and of 80 % together
  passed "yield ≥ 70 % and ≤ 50 %", and a condition on a yield could pass on a selectivity.
  - **A list of results** (`Experiment.result_values`, provisional). Each result says what was measured (a Variable),
    for which product, by which analysis (`produced_by`) and calibration, in which phase and stream, on which basis,
    and which evidence states it. Its time comes from the analysis or the test. Each result has an `id`, and a
    reference names it by that id, never by its place in the list. These fields follow the Open Reaction Database's
    product measurements (Kearnes et al. 2021, doi:10.1021/jacs.1c09820). Single values, `results` maps and
    per-product lists stay as they are.
  - **Separate kinds** for conversion, yield, selectivity, production rate, product amount and balance, so a yield
    never stands in for a selectivity. A balance above 100 % is kept as reported. A warning says whether 100 % lies
    within its uncertainty.
  - **A product is a chemical species** in catalysis, so a source can never be a product. A product the source does
    not identify is kept in the source's words (`unresolved_target`). A product below the detection limit keeps its
    limit.
  - **Queries** (`scale graph query`). An `entries` step takes one result per row, and a `field` step follows its
    product or analysis. Two conditions on one list must be met by the same result, and the answer cites only that
    result's evidence. Two results that nothing tells apart are flagged, never averaged.
  - **Exports.** The kg-bundle and Neo4j exports now say that they carry results as plain text.
  - **Examples and questions.** CQ-01 now asks for ammonia by name, and a hydrogen-only blank in the pulsed
    electrochemistry example checks it. CQ-07 and CQ-08 are new, on a new public example
    (`domain/examples/scale-catal/product-measurement-examples/`). Eight invalid examples cover the new rules.
  - **Migration.** Documents pinned to 0.3.0 stay valid. `scale graph migrate` changes no values, and it stops only
    on a product that is not a chemical species.
- **Schema 0.3.0 (breaking): quantity contracts, and a scientific comparison mode in queries.** The kernel's new
  `quantities:` block says, for the quantities most often compared (temperature, pressure, electrode potential, current
  and current density, fractions, concentrations, flow and space velocity, product yields and efficiencies), the
  dimensions a value may be in, what a normalized quantity is divided by and the context without which two values are
  not comparable (a potential's reference scale, a current density's normalization, a pressure's convention, a volumetric
  flow's reference conditions, a space velocity's basis, a share's species); 47 catalysis properties bind one
  (`quantity:`, and `context:` for the sibling that states a context, such as `reference_scale` or
  `current_normalization`), and a Variable's `quantity_kind` brings its kind's to its values. The validator now rejects a
  unit of another dimension (a temperature in kg; mol/L under `HAS_COMPONENT.fraction`), reports a unit it cannot read,
  a basis that contradicts its record (except an evidenced conversion: derived or computed, with `produced_by`) and a
  reported percentage of a share above 100 %. `HAS_COMPONENT.concentration` is new, and the electrolyte examples record
  their salts' concentrations there instead of as fractions. The value field `normalized_by` (a record_ref) names the
  record and value a quantity is divided by (an electrode's ECSA); it is validated (record, path, dimension), and the
  viewer filter and the kg-bundle export withhold a value with what it names. `scale graph query` with `comparison:
  scientific` compares and ranks a value only within one unit and one context (stated with `context` to check it, or
  grouped), leaving out a value whose context is not stated (`missing_context`) or contradictory
  (`incompatible_context`); an ordinary plan is unchanged and names the contexts it compared across. Competency question
  CQ-06 asks which current densities have compatible area bases and potential references, on a new public example
  (`domain/examples/scale-catal/comparison-examples/`). Nothing is converted. Migration: documents pinning 0.2.x stay
  valid under their frozen version; `scale graph migrate` (and `scale kg update`) moves a `HAS_COMPONENT` fraction in an
  amount unit (g, mol) to `amount` and one in a concentration unit (mol/L, g/m3) to `concentration`, and stops on a value
  of another dimension it cannot map. The schema diff now classifies a change to a contract (a kind's dimensions, a
  context it is compared by, what a unit or a term reads as, a property's binding).
- **The agents' commits are credited to `claude[bot]`.** `anthropics/claude-code-action` writes the commit email
  with its default bot id, 41898282, which is `github-actions[bot]`'s, so GitHub credited the agents' commits (#20,
  #35) to `github-actions[bot]`. The workflow now sets `bot_id: "209825114"` (`claude[bot]`, the Claude GitHub App
  that opens their pull requests).
- **Schema 0.2.1 (no change in meaning): `Preparation.steps` wording.** The description says steps link `PART_OF` with `order`; `HAS_PROCEDURE_STEP` is declared nowhere. Synthetic fixtures and a counterexample (`tools/tests/fixtures/procedure-steps`) cover it. Frozen v0.1.0 text is left unchanged. Answers #34.
- **`scale schema bump` carries the whole version change.** Besides freezing the base, raising the version and
  registering the step, it now records the new version's spec digest in README.md's table (the base marked frozen),
  pins the fixture and example documents the branch adds to the new version, and writes a step note that reads as the
  kind of change; it checks the table before writing anything. `scale schema check` asks for the digest row and for
  no added document pinning the base, and a test keeps README.md recording every version held.
- **One publication into a graph, in the browser: `service/` and `site/`.** A page (linked from the README) takes a
  PDF, a DOI or a link. A small service curates it with a model through the scale-catal tools: the curate-source
  skill, `scale source start`, and `scale source check` until it passes. The graph comes back with every quote capped
  by the source's rights, and the service keeps nothing. The page shows the graph with each record's values and
  evidence, and answers questions by the query-graph skill over the same `query` and `search` code as the CLI.
  Curating and asking need GitHub sign-in with an allowlisted account and are limited by daily budgets. Viewing,
  querying and searching a graph do not. Deploying it (the host, the OAuth app, the API key, GitHub Pages) is a
  person's to do (service/README.md).
- **Contribute a graph to catal-commons: `scale graph contribute`, and a button on the page.** The command adds a
  one-source graph to a graph kept as parts. It refuses a source already there: the same DOI, identifier, text
  digest, or title and year. Otherwise it moves the ids into the folder's namespace, adds the source's rights entry,
  caps the quotes under the folder's limits (none of a source in copyright in graphs/) and merges the evidence into
  the shared records it reaches. It writes only when the folder builds and validates. On the page, **Contribute to
  the commons** checks catal-commons on main and the open contributions, then has the service's bot open a pull
  request that credits the contributor. Only the graph the service curated and signed for that user can be
  contributed, and a person approves and merges.
- **One publication into a graph: `scale source start | check | finish`.** For a subgraph that studies one paper, patent or
  report. `start` takes a DOI, a PDF or both (or the text): it resolves the DOI's metadata (Crossref), and with a contact
  address (`--email` or `SCALE_CONTACT_EMAIL`, never assumed) downloads an open-access PDF (Unpaywall) only when it
  carries an open licence; reads the PDF's page texts (OCR where a page has none); and writes a working folder, by
  default in the SCALE working directory: the graph to fill, pinned to the chosen schema version (`--version`,
  `--domain`) with its Source, steward and project, the source's rights (`rights.yaml`), the page texts and `BRIEF.md`.
  The agent fills the graph following the curate-source skill; `check` validates it with every quote checked against
  the page texts (`--derive-links` writes the REPORTED_IN links the evidence implies), and `finish` builds the evidence
  index, a copy with quoted text capped (`--public`) and a kg-bundle with a short title (`--bundle`). The same three
  steps are agent tools (`scale_source_start | check | finish`).
- **`graphs/`: the graphs SCALE curates and shares.** A new top-level folder for graphs that grow, apart
  from the worked examples. Every graph is kept as parts with its `rights.yaml`, `stewardship.yaml` and corpus, and
  quotes each source only as far as its rights allow: `limits: {quote_chars: 0, source_chars: 0}` withholds every
  quote of a source in copyright (sha256 and length kept, `scale evidence rehydrate` restores it), and no source text
  is committed. `graphs/catal-commons/` is SCALE's evolving catalysis graph (empty: its steward and project);
  `graphs/methanol-synthesis-pre1966/` is the full methanol graph back in the repository (105 sources: the 55
  public-domain ones quoted in full, the 50 in copyright with no quoted text); the public example is checked again to
  be exactly its public-domain part. A rights file's `limits`, and a source's own
  `quote_chars` and `source_chars`, lower the copyright cap (0: no verbatim text). The skills for finding,
  downloading and curating sources for the commons, and merging graphs into bundles, come later.
- **The full methanol example leaves the repository; the public one stays.** `examples/methanol-synthesis-pre1966/`
  (105 sources, most in copyright: the graph with capped quotes, its corpus list, rights and the bundle zip) is removed
  and kept outside the repository, until a legal way to curate community graphs is settled. The public-domain example,
  `examples/methanol-synthesis-public/` (55 sources with their PDFs and page texts), stays and now carries the
  example's seven query plans (`queries/`), and its tests check their answers. The test that it is exactly the
  public-domain part of the full graph runs where a restricted copy holds that graph (docs/commands.md); the
  parts round-trip test uses the public example.
- **The package carries the public example.** `examples/` is bundled into the wheel (`scale/_data/examples/`): the
  public-domain methanol example whole, its parts, PDFs, page texts and query plans, shared directly as they are. The
  wheel grows from about 0.8 MB to about 27 MB; an installed package validates and queries the example on its own.
- **Only a collaborator's event starts @scale-agents**, now that the repository is public: a run spends the owner's
  Claude usage. Anyone's issue or comment is welcome; a collaborator's comment on it starts the team, which reads the
  whole thread as data.
- **scale-catal is on PyPI** from v0.2.0 (`uvx scale-catal …`); the documents no longer say it is not.
- **An approval with no text no longer starts @scale-agents.** It asked nothing, and the run failed for want of an
  `OUTCOME:` line (reported by a reviewer on #23). The instructions say a run that does nothing still ends with
  `OUTCOME: nothing`.
- **@scale-agents loads its instructions on every event.** On an event about a pull request the action restores
  `.claude/` from `main` (the head is untrusted), which removed the copied `.claude/CLAUDE.md` and roles: the agents
  ran without their rules and ended without an `OUTCOME:` line (#24). The workflow installs the instructions and
  roles, as on `main`, in `~/.claude/` (user memory and subagents), and the prompt says how to read the event
  (`scale thread`) and how to end.
## v0.2.0 — 2026-10-11

Schema 0.2.0, renamed `scale-catal` (breaking: the name only; documents at 0.1.0 migrate with `scale graph migrate`),
the `scale-catal` tools 0.2.0 and the skills; graphs kept as one part per source, and a fully open methanol example
with its public-domain sources, PDFs and page texts.

- **A graph kept as one part per source; a fully open methanol example.** `scale graph split` writes a graph as
  `parts/` (the header, the shared records, one file per source) and `scale graph build` builds it back, sorted by id;
  every command reads such a folder as one graph. The methanol graph splits and builds back to the identical file.
  `examples/methanol-synthesis-public/` holds its 55 public-domain sources (16 articles of 1923-1930, 39 patents)
  as parts, with their PDFs and page texts (`LicenseRef-PublicDomain-US`, NOTICE) and every quote in full; a test
  finds every quote in its source's page texts. The publication and copyright checks read a parts folder as one
  graph.
- **No bypass of the `main` ruleset.** The repository admin's bypass is removed: every change to `main`, the owner's
  included, is a pull request approved by a reviewer other than its author.
- **@scale-agents fixes.** `scale thread N` gives the agents the whole thread of an
  issue or pull request, the line comments of reviews included (`gh pr view` leaves them out). A manual run names its
  issue and waits its turn with the other runs on it. The evidence verifier reads every line a rename changed, and a
  test keeps history under the names things had. The agents may change `governance/` and `.github/` (not workflows)
  when a change needs it, listed under Governance changes in the pull request. A run fails when the agents end
  blocked or do not say how they ended. `scale schema check` lists the committed bundles a schema change leaves at an
  older version, as a follow-up for a separate issue. The package and the schema keep their own versions: a release
  always raises the package version; the schema version moves only when the schema changes.
- **Two reviewers join; every reviewer is asked, one approval is enough.** Tianyou Mou (`@mutianyou2013`) and Raul
  Diaz (`@diazr04`) join as reviewers; the list stays open, with no fixed number, and more are added as they join. CODEOWNERS names every reviewer on every line, so GitHub asks all of them, and `scale domains check`
  fails when one is missing. A new `reviewers` workflow withdraws the open review requests when one reviewer approves
  (and comments who approved and merges) and, after a push, asks again every reviewer whose approval the push
  dismissed or who asked for changes. A request for changes still blocks the merge until its reviewer approves. The
  documents no longer speak of reviewer seats or of a bootstrap rule pending a second reviewer.
- **Package 0.2.0, with the schema renamed.** The package version is raised to 0.2.0 for the next release, v0.2.0
  (the package and the schema keep their own versions; here both move). The methanol example's bundle is re-exported at schema scale-catal 0.2.0 (`methanol-synthesis-pre1966_v3.0.0.zip`,
  following 2.0.0; 17,563 edges, unchanged), and the governance documents name the schema `scale-catal`.
- **Breaking: the schema `scale-graph` is renamed `scale-catal` (0.1.0 -> 0.2.0, issue #16).** The kernel
  `scale-graph-kernel` is `scale-kernel`; the manifest is `domain/graph/scale-catal.yaml`, the examples are in
  `domain/examples/scale-catal/`, and documents pin `"schema": "scale-catal"`. No label, edge type or property changes.
  Version 0.1.0 is frozen as it was (`domain/graph/frozen/scale-catal-0.1.0.yaml` and `core/graph/frozen/`, which still
  say `scale-graph`; digest unchanged), so a document pinning `scale-graph` 0.1.0 still validates against it. Migration
  step 0.1.0 -> 0.2.0 rewrites the pin (`scale graph migrate`, `scale kg update`); a document at 0.2.0 that still
  names `scale-graph` is rejected with a message pointing to it. `scale schema diff` reads a renamed schema or kernel
  as a breaking change. The kg-bundle schema and its `extends` entry are both `scale-catal` (`extends` names the graph
  schema's own name, `scale-graph` at 0.1.0); the version and the spec digest identify them, and the descriptions say
  which is which. The methanol graph is migrated to 0.2.0 (only the pin changed); its bundle is still the sealed
  release exported from 0.1.0. Spec digest of scale-catal 0.2.0: `166bfc5539df7f44de075a4fb504c54170af32d6b3a01a916d6171bfcecec714`.
  The v0.1.0 release and the 0.1.0 entries below keep the old name as history.
- **Fixes (profiles and bundle export).** Profile files are retired by design: a manifest listing `profiles:` is refused,
  and conformance reads `follows_domains` only. Bundle export: a released Publication keeps its id in later releases;
  two records never share a bundle id; every destination is checked before the first write (no link, nothing inside
  `--previous`), so a refused export changes nothing; a text may not be named like the manifest in any case. Evidence
  index: vectors not saved with their items, and a `.terms` file whose words changed, are rebuilt. Queries: a plan's
  text search ranks only the evidence of the rows it keeps (the methanol evidence-search plans now find q2 86, q3 92
  and q5 108 rows); a description shares no object with the kept schema. Schema change: a nested change that can
  invalidate documents is breaking. Validation: NaN and infinity are not values; a long chain is checked for cycles
  without recursion. REPORTED_IN ids of sources ending alike are distinct. Page reading compares every record of a
  PDF with its digest. The MCP server answers a line it cannot parse.
- **Fixes (bundle export).** Bundle export: a parallel link with other values is listed, never merged under
  another's values (six in the methanol graph); distinct sources never share a Publication id; an export is never
  written over the release it follows; a shipped text is a plain file in `text/`, and one named by its source id is
  that publication's (quoted, never withheld); a typed absence goes where its unit and basis put it. Queries and the
  agent toolkit: a result shares no object with the document; a kept schema, document or index is read again when its
  files change (identity and change time included). Evidence search: an index is used only when it holds the
  document's quotes, whatever digest it names; a `.terms` file whose arrays changed is rebuilt; `k` is at least 1; `rrf`
  with a filter ranks only the items it keeps. The MCP server answers a malformed message and keeps serving. Stale
  counts and statements in the docs and the methanol example are corrected.
- **Simpler layout:** the skills are in `skills/` at the root, and the package's modules sit directly in
  `tools/` (the folder is the package `scale`; there is no `tools/scale/`).

## v0.1.0 — 2026-10-10

The first official release: schema 0.1.0 (the science kernel and the catalysis domain), the `scale-catal` tools
and the skills, with the methanol-synthesis example.

- **The Python package is `scale-catal`** (was `scale-schema`): SCALE is more than a schema. The commands are
  `scale` and `scale-catal`; the README installs it with one line.
- **One pull request for every change; proposals retired.** Anyone, a person or an agent, suggests a change (an
  issue, a comment) or opens a pull request; agents do the work; one person approves and merges, any reviewer, the
  person who suggested the change included. A schema change is a pull request like any other: it edits
  `core/graph/kernel.yaml` or `domain/graph/catalysis.yaml` directly and raises the one version in the same pull
  request, a breaking change the second number (0.1.0 -> 0.2.0), an additive change the third (0.1.0 -> 0.1.1).
  New commands: `scale schema diff | bump | check` (`tools/scale/schema_change.py`); `bump` freezes the base version,
  raises the version everywhere it is stated and registers the migration step, and `check`, run by CI's
  `specification-changes` job, asks for the version, the frozen base, the step (and rule, if breaking), a test for
  what is added and a CHANGELOG line, and writes a summary for the reviewer. Removed: the proposal folders
  (`core/proposals/`, `domain/proposals/`), `scale proposal …`, `scale review status`, `scale ci proposal-check |
  proposals`, `scale release build --proposal`, the apply-proposals and proposal-check workflows, the `APPLY_TOKEN`
  secret and decision records per change (`docs/decisions/` keeps decisions about the project). `@scale-agent`
  becomes `@scale-agents` (`.github/workflows/scale-agents.yml`), a team that starts on its own on every new issue,
  comment and pull-request review, with no tag or label: a discovery strategist frames the use case and coordinates; a
  data scientist proposes the corrections to records or changes to schema definitions; a protocol compiler writes
  the tests with their expected outcomes; an evidence verifier assesses the support, the counterexamples and the
  effects on existing records and queries; a systems engineer packages the change set (patch, evidence record,
  test cases, migration assessment) as the pull request (`.github/scale-agents/`). The
  `main` ruleset no longer requires `proposal-check` (re-apply `governance/github/ruleset-main.json`). Review policy
  version 4.
- **A knowledge-graph bundle's schema is the vocabulary: scale-catal 0.1.0.** `kg/schema.json` is no longer the
  subset of types a graph uses, named after the bundle and versioned with it: it is the catalysis vocabulary of the
  scale-graph version the graph pins, every label and edge type with every property a bundle can carry, the same in
  every bundle of that version, named `scale-catal` (catalysis) with the scale-graph version (`scale-kernel` for a
  kernel-only graph). Its `extends` names scale-graph 0.1.0 by its spec digest, which identifies it. A value not of its
  property's declared type is kept as text in `<property>_as_reported` (no type is changed for a graph), property
  names are snake_case (`pH` is `ph`), and every exported record is checked against the schema before anything is
  written. `scale graph validate` refuses a bundle's `kg/graph.json`, whatever version it names. The methanol bundle is
  released as 2.0.0 (`methanol-synthesis-pre1966_v2.0.0.zip`, following 1.1.1), titled "Methanol Synthesis CO/CO2+H2
  Pre-1966"; every type and property of 1.1.1's schema is in it; the format's validator reports 0 errors and one
  warning, that the schema's version is lower than 1.1.1's (the schema is another one, so its numbering restarts).
- **A knowledge-graph bundle has a short title by default.** A platform names an imported graph after the bundle's
  title (`topic`, and the schema's `title`). `scale graph export --to kg-bundle` takes `--title`; by default the title
  is the graph's own when it has at most 40 characters, and otherwise its leading words, cut at a word boundary and
  ending in "…", with the full title kept in the bundle's scope (the export says so). The curate-source skill asks for a
  short graph title with the scope's details in `description`. The methanol graph's title is now "Methanol Synthesis
  CO/CO2+H2 Pre1966" (its former title opens its description), and its bundle is released as 1.1.1 (`methanol-synthesis-pre1966_v1.1.1.zip`, following 1.1.0; only the title changed; the format's validator: 0
  errors, 0 warnings).
- **Maintained by researchers, independent of any institution or project.** The stewardship registry names one
  steward, "SCALE researchers" (`scale:org/scale-researchers`), and one project,
  `scale:project/methanol-synthesis-pre1966` (the methanol benchmark); it names no institution, funder or funded
  project (`exmpl` is now owned by the steward). The methanol example's stewardship, its graph's header and its
  stewardship records name that steward and project.
- **Knowledge-graph bundles in format 1.1.0: withheld quotes and typed absences.** The kg-bundle format 1.1.0 carries a quote
  withheld under the copyright cap (`quote_withheld`: its sha256 and length under `scale-match-text-1`, SCALE's
  verbatim normalization) and a value the source does not report (`_value_status`). `scale graph export --to kg-bundle`
  now writes both instead of dropping them: a link whose quotes are all withheld is an edge, and a typed absence says
  why the record has no value. The methanol graph exports as 17,563 edges instead of 14,107 (3,274 substantive edges
  resting only on withheld quotes) with 227 typed absences, and passes the format's validator with 0 errors and 0
  warnings. A withheld quote longer than the format's 600 characters is left out and counted (`withheld_too_long`: one
  in the methanol graph). The bundle is in the example folder (`methanol-synthesis-pre1966_v1.1.0.zip`), and
  [docs/kg-bundle-format.md](docs/kg-bundle-format.md) notes the format SCALE writes. The exporter is
  `tools/scale/kgbundle.py`, and its target `scale graph export --to kg-bundle`.
- **The methanol example, simplified and ready to recurate.** `examples/methanol-synthesis-pre1966/` keeps only what
  a reader and a recuration need: `sources.json` (the frozen corpus, all 178 candidates with their status, each of the
  105 in-scope sources with its PDF `pdfs/<slug>.pdf` and the PDF's sha256; it replaces `corpus/manifest.json`,
  `corpus/manifest-co-co2-hydrogenation.json` and `corpus/sources.json`), the graph, `rights.yaml`,
  `stewardship.yaml` and `queries/*.yaml`. The PDFs are local and git-ignored, named by slug: the DOI with `/` as `-`
  (a patent or report without a DOI: its number or corpus id). Removed:
  release `v1.0.0` (a second copy of the graph), its kg-bundle (regenerated with `scale graph export --to
  kg-bundle`), the curation guide and assembly report, and the conversion tools of the earlier pipeline; recuration
  follows the `curate-source` skill. The query answers are unchanged.
- **Methanol example: 9 runs get the pressure their source states.** Read against its PDF, Molstad and Dodge (1935,
  `10.1021-ie50302a005`) state one testing pressure for their tests in their Experimental Procedure (178
  atmospheres absolute). The six runs of the high-temperature resistance test and the three Zn50Cr50 catalysts
  (dry-process, Groger) had it as not stated; they now carry it, citing that passage (a quote already withheld
  under the cap, so no quoted text is added), as another run of the paper did. Checklist violations: 121 → 112; the
  graph stays valid (0 errors) and every query answers as before. The other gaps were checked and are the sources'
  own: no temperature for the maxima of Frolich et al. (1928), no pressure for the Fig. 7 and 8 runs of
  `10.1246-bcsj.31.45`, and patent examples that only say "similar conditions".
- **Queries reuse what does not depend on the plan.** Every query used to hash the whole document, read its access and
  the publication status of its sources, and gather its evidence quotes, about 100 ms on the methanol graph whatever
  the plan. `pgraph_query.Graph` now computes each once, when first needed, and `run(..., graph=)` reuses it: the
  agent tools keep a document loaded by path with its graph and evidence index until the file changes, and the
  competency questions and proposal checks build one per document. A repeat query on the methanol graph takes 2-15
  ms; the answers are identical.
- **Text queries and search build the evidence index when none is saved.** `scale graph query` (a plan with `text`),
  `scale graph search`, the agent tools `scale_query` and `scale_search`, the competency questions and `scale proposal
  check` used to fail when no index lay beside the document (three of the methanol example's seven plans stopped with
  a missing-file error). The index is derived from the document alone, so they now build it in memory, deterministically
  and writing nothing, as `scale graph index` would save it; a saved index is still used only for its own document.
  The index stays uncommitted: about 30 MB for the methanol graph, and stale after any edit of a quote.
- **Evidence search for large graphs.** The search scored every quote in Python loops, slow and memory-hungry on a
  large graph. It now reads an inverted index (only the postings of the query's words; saved beside the index as
  `<graph>.evidence.terms`, checked against the items it was saved with), computes the int8 cosine in exact float32
  blocks over norms computed once (the float32 vectors kept in memory after a first query when they fit 2 GB) and
  sorts only the best candidates. Results are unchanged: the same hits, scores and order as before in hybrid, vector
  and keyword mode (checked on the methanol graph; ties go by item id as before), so plans and their `min_score` keep
  their answers. Building the index hashes each feature once. A new mode, `rrf` (reciprocal rank fusion of the keyword
  and vector rankings, scores up to 2/61), is opt-in; `hybrid` stays the default.
- **People and agents open pull requests; one person approves and merges** (review policy version 3). An agent may now
  open a pull request ready for review, no longer only a draft; one person other than its author approves it and
  merges it, and agents still never approve, merge or apply. An agent opens its pull request under its own GitHub
  identity (the Claude GitHub App in the scale-agent workflow, or a bot account), never a person's, since GitHub does
  not let an author approve their own pull request (governance/repository-settings.md, "The agent"). The scale-agent
  workflow may run `gh pr create` without `--draft`.
- **The methanol-synthesis example is public** (`examples/methanol-synthesis-pre1966/`), a small benchmark for the
  repository. The curated graph of the historical methanol-synthesis literature published before 1966 was cleared
  for publication; the example keeps its CO and CO2 hydrogenation scope (105 sources, 4,868
  records, 16,586 links, 684 catalytic tests). It was moved from the earlier schema repository's 0.1.0 to its 0.5.0
  with that repository's tools and re-pinned to 0.1.0 (valid, 0 errors), and its quoted text was capped (`scale
  evidence cap`, which applies to the 50 in-copyright sources only; the 55 public-domain sources, the US patents
  and works published before 1931, keep every quote: 6,920 of 25,230 evidence items, all from in-copyright sources,
  carry withheld text). With it: the corpus (`corpus/sources.json`:
  the 105 sources and each PDF's sha256; the PDFs are local), the rights file, the frozen corpus manifest, the curation
  guide and assembly report, the example's seven query plans and the curation tools. Its first release,
  `releases/v1.0.0/` (2026-10-09), is an immutable snapshot: the graph (sha256 `0dfc8c1c…ed13f`), the corpus list,
  the rights file and the plans, with `RELEASE.yaml` (schema 0.1.0 and its spec digest, counts, each plan's answer)
  and `SHA256SUMS`, built and verified by `tools/release_graph.py`. Its kg-bundle,
  `methanol-synthesis-pre1966_v1.0.0`, passes the format's validator (0 errors, 0 warnings): 4,850 nodes, 14,107
  edges; the 3,277 links whose quotes are withheld under the cap are left out, since format 1.0.0 has no place for
  withheld-quote evidence. The fragments, page
  texts and OCR stay in the restricted copy; the evidence index is built locally. New tests,
  `tools/tests/test_example_methanol.py`, run on the public files.
- **One approval for every change (review policy version 2).** A pull request to `main` now merges with one approving
  review from any reviewer other than its author, instead of two; a reviewer who disagrees with a merged change
  corrects it with a pull request of their own. `governance/review-policy.yaml` sets `approvals.required: 1`, and the
  `main` ruleset (`governance/github/ruleset-main.json`) requires one approving review and no longer a code owner's,
  so that any reviewer, not only the owner, can approve; CODEOWNERS still routes review requests. The owner is a reviewer and
  approves other people's pull requests; the bootstrap rule covers only the owner's own pull requests (GitHub does not
  let an author approve) and ends as soon as a second reviewer joins: `scale proposal decide --bootstrap-bypass` is refused
  once another reviewer can approve (`policy.approvable`), not only once every seat is filled. No schema change.

## 0.1.0 — 2026-10-08

The first version of SCALE — Shared Concepts, Attributes, and Links with Evidence — in `github.com/hlxin/scale`:
one shared framework for evidence-backed scientific knowledge graphs across domains, with the science kernel and
catalysis as the first domain ([decision record 0001](docs/decisions/0001-scale-0.1.0.md)). It continues the work
developed in an earlier schema repository,
whose earlier versions, releases, proposals and decision records stay there. No release has been built yet; the
first will be `v0.1.0`.

- **Schema 0.1.0, one version for the whole schema.** The science kernel (`core/graph/kernel.yaml`) and the catalysis
  file (`domain/graph/catalysis.yaml`), assembled by `domain/graph/scale-graph.yaml`, at **scale-graph 0.1.0**.
  The spec digest of scale-graph 0.1.0 (sha256 of its spec document, `scale graph spec`): `3c2fa7205a7bae5e0bbfa7d87826ff7ab7803e78536129064101c7d5a2c02006`.
  The content is that of the
  catalysis graph schema the work had reached (catalysis 0.5.0 on kernel 0.2.0 in the earlier schema
  repository's numbering): the
  method of science, what is studied and done with and who does it, the value object, evidence, record references,
  stewardship and the source lifecycle in the kernel; catalysis as a whole, the terms of every driving force and one
  checklist whose cases follow a test's `driving_forces` in the catalysis file. The kernel and the catalysis file
  carry no version of their own; `core/CORE.yaml`, `domain/DOMAIN.yaml`, `scale-release.yaml` (`schema_version`) and
  the kernel-only example manifest state the one version, `scale domains check` requires them to agree, and every
  applied proposal raises it whichever file it changes, freezing the version it replaces (its kernel as
  `core/graph/frozen/kernel-<version>.yaml`). Concepts carry no `added_in` or proposal id of the earlier numbering;
  every concept is provisional. The kernel, the catalysis manifest and the kernel-only example manifest say
  `status: candidate` (`scale domains check` requires the kernel's and the kernel-only manifest's status to be the
  manifest's); status is not part of the spec document, so the digest above holds.
- **Schema texts.** Apart from the version metadata, no schema text changed: normalized for the version fields,
  `lineage`, the manifest's `proposals` list and the `added_in` and `proposal` stamps, the spec document of
  scale-graph 0.1.0 equals that of the content it was taken from. Two texts therefore still use the earlier
  schema repository's earlier numbering. The example in the kernel's `graph.follows_domains` description names
  `thermocatalysis@0.1.0`, a frozen driving-force profile of that numbering that this repository does not hold (a
  document that follows it gets an unknown-domain error here; follow `catalysis` or `catalysis@0.1.0`). The
  checklist's `basis` in `domain/graph/catalysis.yaml` cites "the adopted catalysis schema 0.1.0", the catalysis
  schema 0.1.0 of that numbering (the profiles the checklist was first built from), not this repository's
  scale-graph 0.1.0. Changing either text changes the schema's content and needs a proposal; both rewordings are
  open work ([domain/ROADMAP.md](domain/ROADMAP.md), "The schema's wording").
- **Identity by digest.** Spec documents say `lineage: scale`. `scale graph spec --expect <sha256>` (and
  `pgraph.identify`) says whether a version and digest are this repository's; a document pinning a version these
  tools do not hold is reported as such, never read under another version of the same number.
- **Examples and fixtures at 0.1.0.** The public synthetic catalysis examples (the worked example, one document per
  driving force and combination, the source-lifecycle example), the invalid fixtures and the synthetic test proposal
  were moved to today's content with `scale graph migrate` and re-pinned to 0.1.0 (the test proposal's fixtures to
  its target, 0.2.0); the source-lifecycle fixtures already pinned today's content and were re-pinned to 0.1.0. The
  five science-kernel cases already pinned 0.1.0 and are unchanged. The public synthetic fixtures of the catalyst
  states and contexts (two passing documents and eight counterexamples, each failing with exactly its stated error)
  were moved the same way and are kept, re-pinned to 0.1.0, in
  [tools/tests/fixtures/catalyst-states/](tools/tests/fixtures/catalyst-states/README.md) and tested
  (`tools/tests/test_catalyst_states.py`), as the source-lifecycle fixtures are.
- **Tools.** The general tools stay: the validator and checklists, curation with evidence and the copyright cap,
  graph queries with typed absences and the unit rule, evidence search, the source lifecycle, schema proposals (check,
  decide, apply, the version bump after a merge), releases, the kg-bundle export, competency questions, coverage and
  conflict skills, access rules and viewer filters, the agent tools over the command line, HTTP, MCP and Python, and
  the skills (curate-source, query-graph, evolve-schema, triage-feedback, scan-conflicts, map-coverage,
  curate-dataset, export-graph). `scale proposal check` warns while a proposal's migration step (base version to
  target) is not registered in `tools/scale/pgraph_migrate.py`, and `scale proposal new`, `build`, `decide` and
  `apply` refuse the data bundled in an installed package, so that they never write into it when run outside a
  checkout. With no release built, `scale skills install` installs the head's skills and
  `scale release verify` has nothing to verify. The tools may read inputs that may not be committed from an optional
  restricted copy that only an environment variable names. The skills restart their numbering with this
  repository, as the schema does: every skill is at version 0.1.0 (their earlier versions belong to the earlier
  schema repository), and a later change to a skill's text raises its version.
- **Scanned pages read by two readers: `scale pages`.** The check the earlier schema repository's methanol
  corpus tool applied to scanned sources is now a general command for any curated document and source
  ([tools/pagereading.py](tools/pagereading.py); `render`, `region`, `agree`, `check`, `pending`,
  `merge-second`, `import`): a reading of a page image carries its region and transcription; the tool computes its
  agreement with the OCR words in that region and records the OCR engines; a reading OCR does not confirm needs a
  matching, independent second reading; every value of a record read from an image is in a transcription or quote.
  Its tests on synthetic pages came with it, and its guide is in [docs/curation.md](docs/curation.md#reading-scanned-pages-two-readers).
  The page images and OCR words stay local, since they reproduce the source. CI does not cover the real-PDF path:
  `test_render_and_region_read_a_pdf` needs pymupdf (the `pdf` extra) and tesseract, which CI's `dev` install does
  not have, so it is skipped there; run it locally with `uv run --extra dev --extra pdf pytest
  domain/tests/test_vision_ocr.py` where tesseract is installed.
- **Not carried.** The tools that served only examples this repository does not hold, their query plans and READMEs,
  the tests that needed their data, and two unapplied proposals, whose themes are in
  [domain/ROADMAP.md](domain/ROADMAP.md) ([decision record 0001](docs/decisions/0001-scale-0.1.0.md), item 4).
- **A personal repository.** The owner, Hongliang Xin (@hlxin), owns every path in `.github/CODEOWNERS`; two reviewer
  seats are placeholders, two approvals are required once they are filled, and the owner merges under the bootstrap
  rule until then. The `ci` and `proposal-check` workflows run on pull requests without secrets; `apply-proposals` is
  started by hand and needs a token configured for this repository (`APPLY_TOKEN`); `scale-agent` is off unless started
  by hand; `publish` is inert until the PyPI trusted publisher is configured.
