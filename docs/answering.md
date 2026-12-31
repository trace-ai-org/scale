# Answering questions from the evidence graph

How an answer drawn from a scale-catal graph is found, written and checked: in the graph explorer (questions answered
with a reader's own key, `site/explorer.js`, in the `scale ask` loop or, in Deep mode, the skill's tool loop), and for any agent that follows the query-graph skill. The principles
come from a design review that weighed what a reader needs, scientific rigor and cost against one another, and
measured the tools' real output on the public methanol graph.

## Principles

1. **Support first.** Every factual clause has identifiable supporting evidence (a record id and a locator); prose
   never repairs missing support.
2. **Find before you answer.** Reach the relevant records by at least two routes, a structured query plan and an
   evidence search with synonyms, narrower terms and other spellings; before stating that the graph holds none, run
   another plan; say how the rows were found. (One plan on "inactive" in a test's name found 3 of at least 17 tests
   that report no methanol: a fully cited answer can still miss most of the evidence.)
3. **Result identity.** A value keeps its own product, assay, specimen, conditions and evidence (an `entries` step).
4. **Scientific compatibility.** Values as reported, in their units and bases; comparisons and rankings only within
   one context (`comparison: scientific`; a filter's `convert: true` for exact unit conversions only).
5. **Relevance before counting.** Candidates, relevant records, sources and independent works are different counts;
   identical wording in sibling patents is one claim repeated, not corroboration.
6. **Explicit epistemic status.** What was observed, what the authors read it as showing, and the answer's own
   inference are kept visibly apart.
7. **Typed uncertainty.** Source silence, curation gaps, withheld quotes, schema gaps and incompatible context are
   answers, named by kind; an absence in the graph is not an absence in the literature.
8. **Answer first.** A lead of one to three sentences; then a table when the records share columns (conditions shared
   by a source stated once, a column for what was varied) or short attributed prose; caveats that change the meaning
   beside their claims; a Limits line. The information is fixed, not the headings.
9. **Inspectability.** Short citations (source, year, kind, locator) that show the quote and open the record; plans
   and coverage one click away.
10. **Proportionate investigation.** Decompose only compound questions; look for counter-evidence where a claim is
    causal, a consensus, an earliest record or an absence; stop when every distinction asked for has support or an
    explicit unresolved status.
11. **Reversible compression.** Remove repetition before removing information; paginate rather than truncate.
12. **Mechanical checks, honestly labelled.** The page checks references, not meaning.

## Retrieval and reconciliation

An answer is found by a small loop, each step leaving something a reader can inspect. Finding comes before writing:
every route is run, what only one route found is read, and the records the answer rests on are profiled before the
first sentence or claim is written. Claims check what was found; they never stand in for finding more.

1. **Intent.** Say what is asked: the answer kind (lookup, list, count, ranking, comparison, path, explanation,
   absence), its grain (records, result entries, sources, independent works, pairs, groups), the entities and
   requirements, and whether the answer must be an exact lookup, exhaustive, or a discovery.
2. **Ground** every name (`scale graph ground`): candidate records with the rule that matched each; an ambiguous name is
   several records, chosen by their links or asked about, never merged; an element in any compound with `--element`.
3. **Plan** from a pattern where one fits (`scale graph pattern`: tests by their catalysts' components, distinct counts,
   reachability, loops, records without a link, claims about a record), adapted and read before it runs; `scale graph
   explain` diagnoses it.
4. **Retrieve by routes** (`scale graph retrieve`, `scale_retrieve`): the structured plan, and for a discovery or an
   exhaustive question an evidence search for the words the sources use (or a second plan by another path). The routes
   run on one loaded document and are combined by code (union, intersection, difference), each record keeping the
   routes that found it and the evidence its rows cite.
5. **Read what only one route found.** A route that is another path to the same records says so (`checks: <route>`);
   its disagreements with that route are measured before any set operation (`disagreements`), so an intersection never
   hides them. A record only the search found is a record the plan missed or one the search found by a stray word:
   read it, and either widen the plan or say why it does not answer.
6. **Completeness.** `routes_complete` says every route ran to completion: no limit cut it, no comparison or absence
   was undecidable, no record was left out for a value missing or not comparable, no path stopped at its max, no text
   search or evidence search stopped at its k, and a search found quotes at all. `exhaustive_for_these_routes` adds
   that a route checks another's recall and they agree. Otherwise an absence is written "not found by these routes",
   never "none". An exact lookup (`intent.completeness: exact_lookup`) needs one complete plan; an absence, an earliest
   record, a consensus or a causal reading needs a checking route, and a structured plan among the routes. Records come
   in pages (`offset`, `page_size`, `page.next`); a result entry is a record of its own (`record#path`).
7. **Write** the answer from its claims (`scale graph render-answer`, `scale_render_answer`: the lead in the writer's
   words, then the values as one table with citations, relations, counts, the authors' readings, what is missing and
   own computations, each fact written once). A claim's `cite: auto` cites its record's own evidence (the first
   distinct sources and locators), so a writer never copies a locator; the command checks the claims and the lead and
   limits as below, and exits 1 until they pass. Look at results in the summary first (`scale graph query`'s default,
   `view: summary`: sizes, stages, the first rows, no evidence) and read with evidence only what the answer cites. Each claim comes from the rows and groups the routes returned, cited to their evidence (below); the authors'
   readings apart. Then **check** the claims (`scale graph check-answer`, `scale_check_answer`, the explorer's
   check_answer): typed as a value (a record's or a result entry's value as reported), a relation, a count (recomputed
   from its plan or retrieval), an absence (its wording against the retrieval's completeness) or an interpretation (a
   claim or hypothesis with its recorded status and source), each with its citations. A citation passes only when its
   source and locator are evidence of that record (of that entry, for a result entry) and a quoted phrase is in that
   item; a quote withheld for copyright is unverifiable, not failed. A record that a result returned only in a plan or
   an exclusion supports nothing. Given the answer's text (`--answer`), it also lists every number and cited record the
   text states that no claim backs (`coverage`: years, pages, tables, figures, examples and patent numbers aside). A
   number is backed by a value, a count, an own computation, a condition or the catalyst composition recorded for the
   result a claim names (never another outcome of that test: its conversion is claimed as one), or the statement of a claim or hypothesis that an interpretation names; the interpretation's own sentence is held to that statement, not to another one's.
   A value with decimals may be told rounded to a whole number (15.2 as 15). Each
   listed one is claimed, labelled as the writer's own computation (`own: {text, note}`, never checked), or dropped. It lists too
   every sentence that says what the graph or its records do not hold ("the graph records only the year", "these links
   carry no outcome", "no test records the comparison", "none of the 83 values qualify"): each needs a claim whose
   `says` quotes it (an absence with its retrieval, a value whose status says it), or the wording "not found by these
   routes", or is dropped; profile the records first (`scale graph profile`), since most such sentences are written
   about a field the answer never read. The check is structural and never says that a sentence is right.

Every host offers the same answering tools, reaching the same code: the agent tools and MCP (`scale_describe`,
`scale_stats`, `scale_search`, `scale_query`, `scale_ground`, `scale_explain`, `scale_retrieve`, `scale_pattern`,
`scale_check_answer`), the explorer in the browser, the hosted service's question loop, and the query-graph skill's
commands (`tools/tests/test_answering_hosts.py` keeps them so). Without numpy (a plain install), evidence search runs on
keywords only, with the same words and BM25 as the full index, and says so in its result.

What stays with the model: reading the question, judging relevance, choosing comparisons that make sense, separating
observations from the authors' readings. What the tools do: match names, check plans, traverse, set operations, counts,
provenance, completeness. Nothing is filled in: no typical values, no merged identities, no value chosen between two
that disagree.

## The answer

- **Lead**: the answer in one to three sentences.
- **Evidence**: a table or short paragraphs, every factual sentence cited as `[record id, locator]`.
- **Authors' reading**: their interpretations, apart from the observations.
- **What is missing**: each absence by its kind.
- **Found by**: the routes used and what each returned.
- **Limits**: what was left out and why, from the coverage.

## scale ask

`scale ask <graph> "<question>"` (`scale_ask` in the agent tools, `scale call ask`) is a short answering path with a
fixed number of model calls, built on the same executor and the same checks. The model never calls a tool; code reads
and checks:

1. **Context, in code.** An evidence search for the question (the graph's evidence index, hybrid or keyword-only), a
   digest of what the graph uses of its schema (each label with its count and its properties, how many records fill
   each, the units in use and an enumeration's values; the link patterns between labels, from `scale graph stats`; its most
   linked reactions by name), and
   the worked plans (three at Fast, five at Thorough) whose questions share the most words with the question (the catalysis competency questions,
   and for a graph kept as a folder its `queries/` and `use-cases/`), weighted by how much of what each plan names the
   graph holds. Each is a deterministic function of the graph and the question.
2. **One plan.** The model writes one query plan, under the rules that matter for plans: a numeric filter states its
   unit, units and bases are kept apart, a plan that compares or ranks values takes `comparison: scientific`, and a
   question about one result binds it with an `entries` step. A text query on one variable, in a plan that neither groups
   nor orders, also matches the records' own words (a claim's statement, the names of what it is about), since a graph
   holds no quotes of a closed paper; the result's limitations say so. Two slips are read as meant: a `text` written inside `match`, and a list of labels in `to`, which becomes any
   label.
3. **Run and revise.** SCALE's executor runs the plan (on the toolkit's cached graph). A plan that cannot run or
   returns no rows goes back with `scale graph explain`'s diagnostics and the rows each stage kept, at most
   `max_revisions` times (the depth's: 2 at Fast, 4 at Thorough); the model may send the same plan again when the empty result is the answer to the
   question as asked. A plan is never weakened by code, but for that
   list of labels.
4. **The answer, from the rows.** The model reads up to 40 rows (or groups) at Fast and 100 at Thorough, with their bound ids, values as reported
   (a text up to 1,000 characters) and evidence, the result's status, counts, stages, records left out, limitations and access, and writes a lead,
   typed claims (value, relation, interpretation, count, own), each with its sentence (`says`), the claims the lead
   rests on (`lead_claims`) and limits. `render_answer` checks them as `scale graph render-answer` does and writes them
   in the cited form (below); a failed check goes back once with its failures. An answer whose check still fails says
   so at its top.
   When more rows came back than the model reads, code picks them (`scale.ask.pick_rows`), since a result comes in the
   graph's order, one source after another, and its first rows are often from a few sources only. A row
   scores by how many of the returned properties it reports and how many of the question's distinctive words it holds;
   for a question about an effect, by how much it speaks of change (raises, lowers, an optimum, depends) before that, since
   a row that only names the condition says nothing of its effect. The best is taken each time, a source's next row
   counting for less, so that the sources share the rows. A text counts once: a claim that a plan
   repeats for each test of its source is picked for what it says one time. Of equal rows, the one that adds a value its source has not shown yet comes first. A comparison is
   read within a source: for a question that asks one, the sources whose catalysts a word of the question tells apart
   (copper in one, none in the next) come first and give their series (up to a quarter of the rows, 12 at least)
   before their next row counts for less; a test counts once, and the writer is told which series it reads in part. The writer is told to compare only results of one source, or to say in the same sentence what differs,
   and to name each catalyst by its composition. This ranks closeness to
   the question, never how good a source is. A plan with an `order_by`, and a grouped result, keep their order. A plan
   without an `order_by` whose limit cuts the result, and is above the rows the model reads, runs again with a limit of
   5,000, so that the rows are picked before the cut. "How it was answered" says how many rows were read, from how many
   sources, and how many of the different claims they hold.
5. **Absences, in code.** A final result with no rows is answered without a model: "not found by these routes", an
   absence claim resting on the plan that ran, and the reminder that an absence in the graph is not one in the
   literature. At Thorough a second route runs first (below).

**The cited form.** Every answer of the loop is written in one form, by one renderer
(`scale.answering.render_answer(..., style="cited")`, which calls `cited_answer` for the structure and
`cited_markdown` for its Markdown). For a question about catalysts reported inactive for methanol synthesis it reads:

```
The 1927 patent's account of earlier work identifies oxides of iron, nickel, and cobalt as considered inactive for
methanol synthesis under "normal conditions"; it says the reaction produced only methane. This is a report of
prior-art claims, not a finding that these substances are always inactive. [1, 2]

- The catalysts described as ineffective were the oxides of iron, nickel, and cobalt. The record gives no specific
  operating values for "normal conditions." [1, 2]
- A 1932 source likewise recommends avoiding iron-group metals in the catalyst and reacting gases, but does not
  specify conditions or report an inactivity test. [3]

Limits: answered; 20 rows returned; no candidates excluded; 60 fields missing. The conditions are reported only as
"normal conditions"; an absence is an absence in this graph, not in the literature.

1. Catalyst for synthetic-methanol production (1927), p. 1 ↗
2. Catalyst for synthetic-methanol production (1927), p. 2 ↗
3. Production of methanol and other carbon compounds by the … (1932), p. 2 ↗
▸ Data · 20 rows
▸ How it was answered
```

- **Lead**: the writer's prose answer, followed by the citations of the claims it rests on (`lead_claims`; the first
  claim when none are named). What a source states or concludes is framed as the source's ("the patent says"), never
  as a finding of SCALE.
- **Bullets**: one per claim, its `says` in prose, values as reported with their units as written, each ending with
  its citations. Claims that share a `point` make one bullet. A claim without `says` gets a sentence written from what
  it states. The writer's own computations (`own` claims) stand apart, labelled as the writer's.
- **Limits**: one line whose counts are read by code from the result (its status, the rows returned, the candidates
  excluded and the fields missing a context, from the result's coverage), then the writer's limits, then always the
  reminder that an absence is an absence in this graph, not in the literature.
- **Numbered sources**: citation numbers are given by code, never by the model: each distinct (source, locator) a
  claim cites gets the next number in order of first use (the lead first, then the bullets), so one source cited at
  two locators has two numbers. An entry gives the source's title (cut at 60 characters, at a word, with …), its year
  and the locator, and links (↗) to the source's `url`, else its DOI (`https://doi.org/…`); a source with neither has
  no link. Every citation is still evidence of a record the plan returned (the check).
- **Data · N rows** (folded): the rows as a table, the plan's returned values as reported and each row's first
  evidence item (the source's title and year, and the locator), at most 100 rows.
- **How it was answered** (folded): the depth, the model calls, each plan tried (status, rows, error), the plan that
  ran, the evidence search (`search: hybrid` or `keyword-only`) and Thorough's second route.

An **absence** (no rows) has the same form without bullets and sources: its lead says what was not found and by which
routes (the plan, the evidence search, and at Thorough the second route), its Limits line states the counts, and How it
was answered is open. The result also carries the form as data (`cited`: `form` answer, absence or unanswered; `lead`
{text, cites}; `points` [{text, cites, kind, claims}]; `own`; `limits` {counts, line, text, full}; `sources` [{n,
source, record, title, year, locator, url}]; `rows` {columns, rows, records, row_count}; `how`), which the explorer
draws; the Markdown (`scale ask --format markdown`) is written from the same structure.

`scale graph render-answer` (and `scale_render_answer`) keeps its table form by default, as documented under The answer
and in the query-graph skill; `--style cited` (`style: "cited"`) writes the cited form from the same claims (without a
result, its Limits line has no counts).

The result holds the plan, every attempt (its plan, status, rows, error and feedback), the result's summary, the
answer, its cited structure, its claims and check, the number of model calls and the time each step took. A question costs at
most `2 + max_revisions + 1` model calls (five at Fast, seven at Thorough).

**Depth.** How much context and room the loop takes is one setting, `depth` (`scale ask --depth fast|thorough`,
`scale_ask` and `scale_ask_step`'s `depth`, `scale.ask.DEPTHS`); the first step keeps it in the state, so every later
step, `ask()` and the toolkit use the same numbers:

| depth | evidence passages (k) | worked plans | plan revisions | second route before an absence | model calls (clean run, at most) |
| --- | --- | --- | --- | --- | --- |
| `fast` (default) | 8 | 3 | 2 | no | 2, 5 |
| `thorough` | 16 | 5 | 4 | yes | 2, 7 |

Thorough's **second route** is a keyword search over the whole graph's evidence for the question's distinctive words
(those found in at most 5% of the passages; words of asking such as *tested* or *reported* are left out, a word no
passage holds is named, and nothing is searched by common words alone when one is missing). It runs, in code, the first
time a plan returns no rows: the records its 50 passages cite go to the reviser with explain's feedback, and an absence
lists them in **How it was answered** and rests on both routes (the search route checking the plan's recall, the plan's
records the answer), so the check says "not found by these routes". It adds no model call. `max_revisions` still
overrides a depth's revisions. **Deep** (the explorer's third stop) is no depth of this loop: it is the query-graph
skill's tool loop, and `scale ask --depth deep` is refused with a pointer to that skill.

**No model package is needed.** The toolkit and the explorer call no model library: `scale.ask.ask(graph, question,
model)` takes any callable from messages to text, and the loop is also a set of model-free steps a caller drives with
its own model (below). Only the command line's convenience client (`messages_client`, used when `scale ask` is given no
model) needs a model package, imported when it is called and never a dependency; it uses `claude-opus-5-5` (`--model`
names another) with the key from the environment, never logged. A graph whose records are not public reaches the model only when the
egress policy approves the endpoint for their levels ([private-data.md](private-data.md)); otherwise it is refused
before any model call, with the gate's message.

**The steps.** `scale.ask.prepare(graph, question)` returns `{state, messages}`: the context and the plan prompt.
Send `messages` (`[{role, content}]`, the first the system's) to the model, then give its reply to
`scale.ask.step(graph, state, reply)` (`run_plan` at the plan stage, `finish` at the answer stage), which returns the next
`{state, messages}` (a revision with explain's feedback, the answer prompt, or the one repair) or `{done: true, result}`
with what `ask` returns. The state is plain JSON and the graph is given again at each step (a path is read once, through
the toolkit's cache), so the steps can run in another process or a web worker; the agent tools expose them as
`scale_ask_step` (`scale call ask_step`), and `ask` itself runs them, so the same replies give the same answer.

**When to use the full query-graph skill instead.** `scale ask` writes one plan and reads one result: it suits a lookup,
a list of what a plan returns, a comparison one plan can make. Discovery (what does the graph hold about X), an
exhaustive list or an absence that must hold across several routes (`scale graph retrieve`), a question that needs
grounding of ambiguous names, several plans or a recipe read whole, and a proposal (how to make a material, how to run
a test) need the skill's procedure.

## What the explorer does with it

- **Answer depth.** A slider beside the question box sets how a question asked with the reader's own key is answered,
  in three stops: **Fast** (the default), **Thorough** and **Deep**. Each stop's tooltip says what it does and roughly
  how many model calls it takes; the arrow keys move it; the choice is remembered on this device (when the browser
  keeps storage; otherwise Fast in each new tab).
- **Fast and Thorough** run the `scale ask` loop at that depth: its steps run in the page's worker (`scale_ask_step`
  on the graph on the canvas, given the depth), and between them the page sends the plan and answer prompts to the
  reader's provider as plain requests, with no tools: two calls for a clean run, at most five (Fast) or seven
  (Thorough). The card draws the answer's cited structure (never its Markdown): the lead and bullets with their
  citation numbers, the Limits line, the numbered sources, **Data · N rows** and **How it was answered** folded (open
  for an absence), the code check, and which depth answered with its calls ("Fast · 2 model calls (at most 5)").
  Hovering a number lights its source; clicking it scrolls to the source and marks it; clicking a source selects the
  record that cites it in the graph, and a row of Data the record it is about; ↗ opens the source online in a new tab.
  Everything from the graph or the model is escaped. A cited record counts as returned when the plan's rows returned it. An absence, an unanswered question or an
  answer whose check failed offers the next depth in one click (**Try Thorough**, **Try Deep**), which moves the
  slider and asks again.
- **Deep** runs the query-graph skill's tool loop instead: the model calls the tools below itself, many turns. It is
  slower and costlier, and is for discovery, exhaustive lists and proposals. Its tools are the page's own and, when the
  worker's toolkit holds one, its graph computation tool (`scale_graph_compute`, offered as `graph_compute`): the page
  asks the worker which tools it holds, so Deep picks it up once it is there.
- The egress gate runs before every request to the provider, at every depth; it passes a graph made in the
  explorer ([private-data.md](private-data.md#egress-what-a-model-may-receive)). The rest of this section is about
  Deep.
- The prompt is the query-graph skill without the proposal procedure (`data/query-graph.md`, built by `scale site
  build`); a question that asks how to make a material or run a test fetches the procedure through the
  `proposal_procedure` tool (`data/query-graph-propose.md`). The answering rules above follow the skill in the prompt.
- Each citation becomes a short link (source title, year, kind and locator) whose title shows the cited record's
  quote at that locator and whose click opens the record.
- **Reference checks**, run in the page on every answer: each cited id is a record of the graph; a tool returned it
  while the answer was written; the cited locator is one the record's evidence gives; a phrase quoted in the
  citation's sentence is in that record's evidence (line-break hyphens, page marks, spacing and ellipses aside). The line
  says "reference checks", never that the answer is verified: whether a record supports a sentence is a reader's
  judgment.

## The tools' results

The page asks the toolkit for the **model view** of query and search results (docs/querying.md, "The model view"):
each quote once (`E1`..`En`) with explicit ownership, each source once, ids shortened with `~` for an id prefix,
rows in pages fetched with `page.next` rather than truncated; `stats` and `describe` narrowed to what a plan needs.
On the methanol graph this sends the model 49-65% fewer characters per query, losing nothing an answer uses (a
round-trip test rebuilds the full result).

## How it was tested

Six questions (five on the methanol graph, one on catal-commons) were answered by the current prompt and by the new
one, each with the page's four tools, and judged blind by a second model that checked every claim against the graph
(faithfulness, recall, scientific care, reader effort, 1-5 each). After a first round the answering rules were revised
for what the judge found (missed record kinds, retrieval gaps written as source absences, lost context, unchecked
counts, too much narration). In the second round the new answers scored 90 against 83 in total, with preferences
split (2 new, 3 current, 1 tie); they read 3 to 15 times less tool output on five of the six questions and were
about 40% shorter. The judge's remaining weaknesses (misses that become absence claims, claim statuses, scope,
locators, numerical context) shaped the last rules and the locator check. This is a small test: six questions,
one answering model, one judge.
