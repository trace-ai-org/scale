---
name: harmonize-graphs
version: 0.1.0
description: Join several graphs curated with SCALE - of different sizes, schema versions and scopes, by different people - into one graph kept as parts, ready for one pull request. Each graph is first brought to one schema version mechanically (the same tool as upgrade-curation, its report written), and for each graph the new version asks something of, the person chooses whether upgrade-curation re-reads those passages first; then every graph is folded in source by source by the commons' rules - ids moved into the target's namespace, quotes capped under its rights, a source held twice kept once, shared records (species, reactions, people) merged by identity, a value that differs from the one held reported and never written - and the result is checked and summarized for the reviewer. Use when asked to harmonize, unify, merge, combine or consolidate several knowledge graphs (one graph to a newer version only is upgrade-curation), to bring a batch of curations into catal-commons or into a new shared graph in one pull request, or to see what joining graphs of different versions would give.
scale_release: ">v0.4.0"
inputs:
  - The graphs (graph files, or folders of parts with their rights.yaml), in priority order - for a source curated in two of them, the first is kept
  - Where they go - an existing parts folder (graphs/catal-commons, or another graph in graphs/), or a new folder with its title
  - For a new folder, the schema version (default the highest the graphs pin); an existing folder keeps its own
  - The sources' rights (each graph's rights.yaml, or one file given with --rights); a source with none is taken as in copyright
  - Who to credit (a GitHub login), when the sources go to catal-commons
allowed-tools:
  - Bash(scale graph harmonize:*)
  - Bash(scale graph upgrade:*)
  - Bash(scale graph validate:*)
  - Bash(scale graph build:*)
  - Bash(scale graph describe:*)
  - Bash(scale graph query:*)
  - Bash(scale graph stats:*)
  - Bash(scale evidence report:*)
  - Bash(scale review values:*)
  - Bash(scale graph unify:*)
  # not pre-approved, so a person sees each call: `scale graph harmonize --write`, `scale graph unify --write`,
  # `scale graph upgrade --write`,
  # git commits, pushes and pull requests
outputs:
  - harmonize-report.md - what a reviewer reads in the pull request (the graphs, what each upgrade meant, the sources added, held already or refused, the values that differ, the other names, the rights to confirm, the validation)
  - harmonize-report.json - the same, per source
  - upgrade-<graph>-<from>-to-<to>.md and .json - for each graph upgraded, the upgrade-curation report and its re-reading worklist
  - After approval, the target folder's parts written (one file per source added, parts/shared.json, rights.yaml, contributors.yaml when credited)
validation:
  - "`scale graph harmonize` reports 0 validation errors and every quote within the cap before anything is written"
  - "`scale graph validate <folder>` reports 0 errors after --write"
  - Every source of every graph is accounted for in the report - added, held already (with what matched), refused (with why), or in a graph left out (with why)
  - No value of a held record changed - a differing value is in the report's conflicts, not in the graph
human-review:
  - Always for each upgraded graph - the person reads its upgrade report and chooses a mechanical upgrade only, or a re-reading of its worklist by the upgrade-curation skill (model time, the sources' texts needed)
  - Always before --write - the person reads harmonize-report.md - the conflicts, the sources held twice and which curation was kept, the sources refused, and the rights taken as in copyright
  - Always before the pull request - as for any contribution, a person approves it; the agent never approves or merges
---

# Harmonize several graphs into one

Graphs curated apart do not line up: one pins scale-catal 0.7.1, another 0.8.2; one covers synthesis, another
computed energies; two may hold the same paper, curated twice; both name copper, as `ex:a/species/cu` and
`ex:b/species/copper`. This skill joins them into one graph kept as parts, source by source, with the rules a
one-source contribution to catal-commons follows (`scale graph contribute`), so that a batch goes in one pull request
and nothing is merged by guesswork.

Which skill:

- **One graph to a newer schema version** (and, if wanted, re-reading what the new version asks): upgrade-curation.
- **Several graphs joined and contributed at once**: this skill. It does not repeat upgrade-curation: it brings every
  graph to one version mechanically, and for each graph whose new version asks something worth reading, it asks the
  person and, on a yes, runs upgrade-curation's re-reading on that graph before joining it.
- Not this skill either: one graph into one's own document (`scale add-source --merge`, the add-source skill, which
  refuses on any difference); querying several graphs without joining them (`scale graph query --graph A=… --graph
  B=…`, federation, docs/querying.md).

## 1. Look at the graphs

For each graph, before anything else:

```bash
scale graph validate <graph>          # the version it pins, its errors (a graph that does not validate is fixed first)
scale graph stats <graph>             # its labels and size, to say what it covers
```

Tell the person, in a short table: each graph, the version it pins, its sources and records, what it covers, and
whether it has a `rights.yaml`. Ask where it goes if they did not say: an existing folder (its version is the
target; a graph pinning a newer version cannot join it until the folder is upgraded) or a new one (title, version).
Ask the order if two graphs may hold the same papers: the first curation of a source is kept.

## 2. Report (dry run)

```bash
scale graph harmonize <g1> <g2> <g3> --into <folder> [--title "<title>"] [--version <v>] \
    [--rights <rights.yaml>] [--by <login>] --report-dir <dir>
```

Nothing is written. It upgrades each graph that pins an older version to the target (the same `upgrade.plan` as
`scale graph upgrade`, ids kept), writes each `upgrade-<graph>-<from>-to-<to>.md`, folds every source into a working
copy of the folder, and writes `harmonize-report.md`. Read it, and each upgrade report, then tell the person:

- **The upgrades**, as upgrade-curation step 1 says: per graph, how many steps need attention, are optional or nothing
  to do, and the size of its re-reading worklist. A graph whose upgrade stops is left out, with why.
- **The sources**: how many were added, how many are **held already** (the same DOI, identifier, text digest, or title
  and year) and which curation was kept, how many were **refused** and why (the report quotes the validation). A
  refusal is a fact about the graph, not something to work around: a synthetic example cannot join a research graph;
  a record that does not validate is fixed in its own graph first.
- **The values that differ**: a shared record both graphs hold with a different value (a formula, a CAS number) is
  kept as held and the other value is listed, never written. Say each one in a line. These are what the reviewer
  decides; if the held value is the wrong one, it is corrected in its own source, not here.
- **Other names**: a shared record given another name by a later graph ("oxygen" and "O2"). The held name stays.
- **Rights to confirm**: the sources taken as in copyright for want of an entry, so no quote of them is kept. The
  person gives their real entries (`--rights`) to keep what an open licence allows.
- The result: records and links, new records, and **0 validation errors**, quotes within the cap.

## 3. Ask, for each upgraded graph: mechanical upgrade, or re-read too?

`scale graph harmonize` upgrades mechanically and never reads a source: the code is deterministic, and reading needs
a model. Reading is upgrade-curation's, and this skill calls it rather than doing it again. For **each graph the dry
run upgraded with a worklist**, ask the person, one graph at a time:

> "<graph> was upgraded from <from> to <to>. The new version asks for <what the worklist holds, by kind: e.g. 393
> pressures that do not say gauge or absolute; 12 checklist items> in <N> records of <M> sources. Re-read those
> passages before joining it? It takes model time and needs the sources' page texts (a passage index if the
> curation kept one). Or join it upgraded mechanically, the gaps left as they are."

- **Mechanical only** (no): nothing more to do for that graph; its gaps stay as the upgrade left them, stated.
- **Re-read** (yes, all of the worklist, some sources, or some kinds of gap): run upgrade-curation on that graph,
  from its step 2 (the upgrade with `--write`, on a copy if the graph is not the person's own) through its step 4
  (its re-reading of the worklist only, with the passage index when there is one, and its checks). Then use the
  re-read graph in place of the original in the next dry run.

When the person changes anything here (a graph re-read, the order, a graph left out, rights given), run the dry run
(step 2) again and report what changed. Then ask: **write**, **change something else**, or **stop**. Stop until they
answer.

## 4. Write (on approval)

```bash
scale graph harmonize <g1> <g2> <g3> --into <folder> … --write
scale graph validate <folder>                    # 0 errors
scale evidence report <folder>/parts/sources/<slug>.json --rights <folder>/rights.yaml   # optional: a source's quotes
```

`--write` refuses unless the result validates with every quote within the cap. On a branch (`agent/…`), commit the
folder's changed files with the report as the pull request's body (harmonize-report.md: it says what the pull
request adds, what it left out and why, and what the reviewer decides). The pull request says what changed and the
general reason, never a run's sizes or a dataset's name in the commit message (AGENTS.md).

## 5. Make each source's copies one (optional, on approval)

Harmonizing merges the shared records the graphs share, but a source curated on its own may keep its own copy of a
species every source names (`<ns>/<slug>/species/co`): such a copy is that source's, so the sources do not meet
through it. After writing, look for them and offer to make them one:

```bash
scale graph unify <folder> --report-dir <dir>          # unify-report.md: what would be made one, what kept apart
scale graph unify <folder> --report-dir <dir> --write  # only on the person's go-ahead: it changes record ids
scale graph validate <folder>                           # 0 errors
```

Tell the person how many records become how many, the largest groups, and what is kept apart and why (an isotope
label, an adsorbed form, a source's own reagent purity, a curation calling one species an atom and another a
molecule). The kept-apart list is for the curators, not something to force.

## How records are joined

- **One version.** Every graph is at the target version before any record is compared.
- **Ids.** A source's records move into the target's namespace (`<ns>/source/<slug>`, `<ns>/<slug>/…`). A record a
  graph names without its source (`<ns>/computation/cu-111`) and that only one source's evidence states is that
  source's record: it moves under the source (`<ns>/<slug>/computation/cu-111`), so that two graphs' different
  `cu-111` never merge by name. A record linked to another source's record, or citing several sources or none,
  stays shared. Link ids move under their source too: graphs reuse local link ids.
- **Shared records** (species, reactions, variables, people, institutions) are one when they have the same id in the
  target, or the same identity (label and identifier, InChI, SMILES, ORCID or ROR, else the same name with no
  conflicting formula). The record held keeps its values; it gains the new source's evidence and the properties it
  did not state. A link the target holds (the same ends and type) is a repeat: its evidence goes to the link held.
- **A reference to another source's record** of the same graph follows that record into the target; a source whose
  reference cannot resolve yet is tried again once the graph's other sources are in.
- **Sources once**: the first curation of a source is kept, in the order the graphs are given. The same title and
  year is not the same source when both state an identifier of one kind that differs (sibling patents). A source
  whose slug another paper holds, or whose slug is no file name (a DOI's parentheses), takes the first free one;
  the report lists it.
- **Links**: two links of the same ends and type that state different things are two statements, both kept; a
  link between two shared records goes with the sources it cites, with their evidence.
- **Nothing dropped unseen**: shared records no source reaches (no link, reference or evidence) are carried and
  counted, for the reviewer to prune.

## What must never happen

- `--write`, an upgrade, a commit or a pull request without the person's own go-ahead.
- Writing a value that differs from a held one, choosing between two values, or merging two records the identity
  rules do not make one.
- Editing a refused source to make it fit (a synthetic record relabelled, a quote kept beyond the cap, a failing
  record dropped): it is fixed in its own graph, by its curator.
- Re-reading a source itself, or without the person's yes for that graph: a re-reading is upgrade-curation's, on its
  own worklist, run from step 3 of this skill.
- Approving or merging the pull request.
