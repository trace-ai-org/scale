# Knowledge-graph bundles (kg-bundle format)

SCALE writes a scale-catal document as a **knowledge-graph bundle**: a self-describing folder, shipped as one zip,
that a platform reading this format can load and display without SCALE. SCALE follows the format as published by
its maintainers; it neither defines nor endorses any platform that reads it. The scale-catal document stays the
lossless original; a bundle is an export of it.

## What a bundle holds

```
<bundle_id>_v<version>/
├── bundle.json        manifest: format and version, bundle id and version, previous release, counts, corpus, scale_header
├── CHANGELOG.md       one "## <version>" entry per release
├── SHA256SUMS         digest of every file except itself and validation.json
├── validation.json    the format validator's report for this exact bundle (written when it seals the bundle)
├── kg/
│   ├── schema.json    the bundle schema: node and edge types, typed properties, `extends` naming scale-catal
│   └── graph.json     the graph, node-link JSON
└── scale/             the scale-catal document, lossless, which SCALE queries and answers read
    ├── graph.json     the document the bundle is made of, as the bundle's audience sees it (canonical JSON)
    └── rights.yaml    the rights of the sources it quotes
```

A source text ships under `text/` only when its licence allows redistribution (`--text ID=FILE:LICENCE`). The zip is
named `<bundle_id>_v<version>.zip` with the folder at its top.

## Format version 1.1.0

SCALE writes format **1.1.0** (the identifier the format requires in `bundle.json` is `FORMAT_ID` in
`tools/kgbundle.py`). Beyond 1.0.0 it carries the two things SCALE's rules need:

- **Withheld quotes.** Evidence whose quote is withheld under SCALE's copyright cap is `quote_withheld`: the sha256
  and length of the quote under `scale-match-text-1` (SCALE's verbatim normalization, `match_text` in
  `tools/util.py`), with its source and locator. A reader holding the source finds and checks the passage; no
  text is shipped. A link whose quotes are all withheld stays an edge.
- **Typed absences.** A value the source does not report, did not measure, or gives below a limit is a
  `_value_status` entry (status and, for `not_reported`, the reason), not a missing property.

**Format 1.2.0, when a graph needs it.** A graph extracted into a curated dataset holds two kinds of link the quote
rule cannot carry, and SCALE writes them as format 1.2.0 (`ROW_FORMAT_VERSION`) instead of leaving them out; a graph
without them stays 1.1.0. The export report counts them under `format_1_2`.

- **Structural edges.** A link with no evidence of its own whose two ends are records of one source organizes that
  source's record (a step is `PART_OF` its preparation, a sample `HAS_FORMULATION` its catalyst, a state is
  `STATE_OF` a catalyst and `REACHED_BY` a preparation): `"_structural": true`, the one source in
  `source_paper_ids`, its values kept (a step's `order`), no `_evidence` and no `_statement`. A link with no evidence
  between two sources' records is still left out, and counted in `not_exported_links`.
- **Dataset-row evidence.** A claim whose evidence is a dataset row (`kind: dataset_row`, its source a `Dataset`)
  and a source the dataset attributes it to with no sentence of it to quote (a catalyst's metals, a state's phase)
  cites `{"source_id": <the source>, "dataset_row": {"dataset": <the Dataset's name>, "row": <its locator>}}`. A
  claim quoted from its source cites the quote and needs no row. A reader shows it as the dataset's record, never as
  the source's words.

**The schema is the vocabulary, not the graph's subset.** `kg/schema.json` declares every label and edge type of the
scale-catal version the graph pins, with every property a bundle can carry, so every bundle of that version declares
the same schema: `scale-catal 0.1.0` for a catalysis graph (`scale-kernel` for a kernel-only one). Its `extends`
names scale-catal by version **and** spec digest, which is what identifies it, since a version number names a schema
only within one numbering. A value not of its property's declared type is kept as text in `<property>_as_reported`.

## Making, checking and loading one

```bash
scale graph export G.json --to kg-bundle --out DIR --bundle-id ID --version 1.1.0 \
    --previous PREVIOUS_BUNDLE_DIR --corpus sources.json      # --previous: ids kept, the release it follows recorded
```

**The title.** A platform names an imported graph after the bundle's title (`topic` in `bundle.json`; the bundle
schema's own `title` names the schema, e.g. `scale-catal 0.1.0`), so it is a short name: `--title` gives it; by default it is the graph's own `title` when that has
at most 40 characters, and otherwise the title's leading words, cut at a word boundary and ending in "…" (the export
says so, and the full title goes into the bundle's scope). Give a graph a short `title` and put its scope's details
in `description`, and the default is right.

The export seals the folder (SHA256SUMS) and prints its report: what was converted, what could not be carried
(intervals, replicates, notes, a detection limit), what was withheld for the bundle's audience. Check the folder
with the format's validator (`bundle_validate.py`, with `--previous` for a later release, then `--seal`), and zip
it. The tests run the validator when `SCALE_BUNDLE_VALIDATOR` names that file. Any platform that reads the format
loads the zip as it is: the first release as a new graph, each later release as an update of it, in order.

**To look at one,** open the zip with "Open a graph or bundle" in SCALE's graph explorer (the site, `site/bundle.js`):
it draws the bundle's graph in the browser, with each record's values and evidence, and searches its quotes. It shows
the bundle; it does not validate it or check its digests (the format's validator does). The page reads the graph a
record at a time, so a graph larger than the browser holds as one text still opens. One of more than 60,000 records is
drawn a window at a time, as many records as the reader sets, its sources by year or around a source; the windows one
after the other cover the whole graph, and its search covers every record.

**Asking it questions.** A bundle is answered over the scale-catal document it ships, never over
the format's graph, a display form SCALE's query plans do not read soundly (values in one unit per property, some kept
only as text, ids of its own). A small bundle opens as its document. A windowed one is drawn from its own graph while
its document is loaded into the page's SCALE worker a few MB at a time as the zip is read, never as one text in the page,
its sha256 checked by the worker against `bundle.json`; from then on a question, typed or offered, goes to the reader's
model over the whole document, as it does for a graph opened whole, and an answer's citations (scale-catal ids, the
bundle's `scale_id`) open their records, drawn around their source when outside the window. A bundle without its
document is drawn and searched only: the card says no model was asked and how to export the bundle with its document.
The page says a document is answered over only once SCALE has read it and run a first query on it (the worker's
`load`, `ScaleToolkit.prepare`), never once its bytes are stored; a document it cannot read or hold is dropped, and the
status line and any answer card say so, offer no question and tell the reader to ask on their own machine
(`uvx scale-catal ask scale/graph.json "…"`, or `scale graph query`).

**How large a document the page answers over.** SCALE in the browser runs in Pyodide, whose WebAssembly memory stops at
2 GiB for everything. A document is read a few MB at a time and parsed an element at a time, its recurring keys and
short strings kept once (`scale.util.load_json`), its digest hashed a piece at a time and its evidence index built a
block at a time, so neither its whole text nor its whole float matrix ever exists; every query result is byte for byte
what the whole-text reading gave (`tools/tests/test_lean_loading.py`). Measured in headless Chromium (Pyodide 0.26),
reading a document and answering a first query takes about 1.5 to 1.6 bytes of that memory for each byte of the
document, and a model's first question, which builds the evidence index, about 2.4 to 3 bytes (before, a document of
about 150 MB already failed: its text, four bytes a character once it holds one character beyond the Basic Multilingual
Plane, did not fit beside its bytes and its parsed records). Synthetic documents (a public graph tiled, about half of it evidence) read and queried up to 1,278 MB (2,023 MiB) and
failed at 1,433 MB, with a plain error; with the evidence index they answered at 400 MB (1,209 MiB) and 585 MB
(1,519 MiB) and ran out at 785 MB. The page therefore loads a document of at most **600 MB** (`DOCUMENT_MAX_BYTES` in `site/bundle.js`); a larger
one is not loaded, and the status says it is larger than the page answers over. The first evidence search of a large
document takes a minute or more in the page (its index is built then).

**Local SCALE, for a document too large for the browser.** The reader runs SCALE on their own computer and connects
the page to it with *Local SCALE*, beside the API key. The first time on a computer, the menu's **Copy setup line**
gives one line to paste into a terminal (Terminal on macOS and Linux, PowerShell on Windows; `SETUP` in
`site/localscale.js`): it installs [uv](https://docs.astral.sh/uv/) when it is missing, installs SCALE as a uv tool
from the same source as the command below, and runs `scale-catal serve --install`, which starts the server now and
with the computer from then on, in the reader's own account (a launch agent on macOS, a systemd user unit or an XDG
autostart entry on Linux, a Startup-folder script on Windows; `scale-catal serve --uninstall` removes it). The page
waits for it and connects as soon as it answers; on later visits it connects by itself. A server started this way has
no `--graph`: the page gives it the graph it opens (`POST /documents/<sha256>`, the document or the bundle's zip),
which it keeps in its working directory's `.cache/served/` only when its bytes are that sha256, and serves from then on,
after a restart too, without being sent it again. Or start it by hand with one graph:

```bash
uvx --from git+https://github.com/trace-ai-org/scale scale-catal serve --graph my-graph_v1.0.0.zip
# FILE a kg-bundle zip or a scale-catal document; --graph repeats; --port 8765
```

`scale serve --graph` came after release v0.4.0, which refuses `--graph` (`uvx scale-catal serve` runs the latest
release), so the command runs the repository's main branch until a release has it (in a checkout, `uv run scale serve
--graph FILE`). The page shows the same command (`SERVE_COMMAND` in `site/localscale.js`; setting `SERVE_RELEASE`
there to the first release X that has it makes the command run `scale-catal>=X` instead).

`scale serve --graph` extracts the document a bundle ships (into the working directory's `.cache/served/`, checked
against the sha256 `bundle.json` names), loads it once natively, indexes its evidence (so the first search is not
the slow one) and prints its sha256. The page then draws windows from
the bundle as before, loads nothing into its worker, and sends every tool call on the document (each question's plans,
the checks of the questions it offers, statistics, Analyze) to the server at `http://127.0.0.1:<port>`: the same tools
with the same arguments, giving the same results as the worker, over the whole document. The page uses a server only
for the document it opened: the server's sha256 must be the one `bundle.json` states (for a graph opened whole, the
file's own); a server serving another document is refused, and the page says which it serves. The page keeps its
egress gate: what it sends to a model is gated by the access levels of the document's header and records, which the
server reports. Only addresses on the reader's computer are accepted (`127.0.0.1`, `localhost`, `[::1]`).

The server answers a browser page only from the published explorer, a page on the computer's own loopback (a site
built with `scale site build` and served locally) or an origin named with `--allow-origin` (CORS for that origin
alone, never `*`, no credentials); such a page may run only the explorer's reading tools, and only on the documents
served with `--graph`, by name; and a server on the loopback answers only requests addressed to `127.0.0.1` or
`localhost`, so that no web page reaches it through a name of its own. Requests that do not come from a browser page
are answered as `scale serve` always answers them, under its egress gate (docs/private-data.md). A browser may ask the
reader once whether the page may reach a service on their computer; Safari does not let a secure page call
`http://127.0.0.1`, so use Chrome, Edge or Firefox, or serve the built site locally.

The mapping from scale-catal to the bundle (ids, units, evidence, statements, access) is described in the module
docstring of `tools/kgbundle.py`, and the export skill (`skills/export-graph/SKILL.md`) says when to choose
a bundle over the native document.

## A bundle that carries its scale-catal document

The format's graph is a display form: values are converted to one unit per property, intervals, notes and passages are
left out, and ids are the bundle's own. Queries and answers, and a SCALE reader that must keep everything (a private
graph, catal-commons), need the document itself, so every bundle ships it beside the format's graph (`--with-document`,
which earlier exports needed, is kept for scripts and changes nothing):

```bash
scale graph export G --to kg-bundle --public --out DIR --bundle-id ID --version 1.0.0
```

`scale/graph.json` is the scale-catal document the bundle was made of, filtered for the bundle's audience (as the
format's graph is), and `scale/rights.yaml` holds the rights of the sources it quotes, from the graph's own rights file.
Every quote must be within its source's cap, or nothing is written (`scale evidence cap` first). `bundle.json` names
both files in `scale_document`, with the document's schema version, counts and sha256, and SHA256SUMS seals them.
A platform that reads the format ignores the folder; an export without the flag leaves no earlier `scale/` behind.

**Into the graph explorer, and on to catal-commons.** *Add a source* reads a dropped bundle's `scale/graph.json` (its
sha256 checked) and merges it, with its rights, into a private graph (`pagelab.bundle`, the code of `scale add-source
--merge`); a document of an older schema version is moved up to the private graph's first, one of a newer version is
refused. A bundle without the document is not merged (its graph is a display form); *Open a graph or bundle* shows
it. Made with access Public, the private graph can be contributed: *Contribute* commits one file per source under
`graphs/catal-commons/incoming/` in one commit of the reader's fork and opens the pull request, every quote withheld,
and the commons intake folds all of them into one fold pull request (`graphs/catal-commons/incoming/README.md`). The
intake takes every contributed source as in copyright, so no quote reaches the commons: a source in the public domain
or under an open licence has its quotes restored by a person who records its rights there (`scale evidence
rehydrate`).

## Bundles in this repository

| bundle | version | graph | edges | notes |
|---|---|---|---:|---|
| — | — | — | — | None is kept in the repository. The full methanol graph is `graphs/methanol-synthesis-pre1966/`, with no quoted text of a source in copyright. `scale graph export graphs/methanol-synthesis-pre1966 --to kg-bundle --public --bundle-id methanol-synthesis-pre1966 --out methanol-synthesis-pre1966_v1.0.0` makes one of it that seeds catal-commons through the graph explorer (above), zipped with the folder at its top. |
