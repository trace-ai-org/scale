# Graphs

The knowledge graphs SCALE curates and shares: the commons, and the methanol-synthesis graph as a finished example
(the synthetic examples are in `domain/examples/`).

| folder | what it is |
|---|---|
| [`catal-commons/`](catal-commons/README.md) | SCALE's shared catalysis graph, grown one source at a time through pull requests |
| [`methanol-synthesis-pre1966/`](methanol-synthesis-pre1966/README.md) | methanol synthesis from CO/CO2 + H2, literature published before 1966: 105 sources |

## A graph here

Every graph is a folder of the same layout, kept as parts ([docs/graph-parts.md](../docs/graph-parts.md)), so that
adding a source adds one file and never collides with another contribution (`tools/tests/test_graphs.py` checks it):

| file | content |
|---|---|
| `header.json` | the graph's own object: title, description, schema version, default stewardship |
| `shared.json` | the records several sources refer to: species, reactions, people, institutions |
| `sources/<slug>.json` | one source: its Source record, every record it alone states, and their links |
| `README.md` | what the graph is, how it was made, how to read it |
| `rights.yaml`, `rights/<slug>.yaml` | each source's rights: its class (public domain, open, in copyright), licence and basis; a contributed source's in a file of its own, read together with `rights.yaml`, which sets the limits |
| `stewardship.yaml` | who curates the graph, for which project |
| `contributors.yaml`, `contributors/<slug>.yaml` | who contributed each source (the leaderboard's credit), a new contribution in a file of its own; `contributors.yaml` holds the earlier ones, or none |
| `questions.yaml` | the graph's own questions, which the graph explorer suggests first (five at most; it makes the rest from the graph's records) |
| `literature/` | what the graph was curated from or with: a corpus (`sources.json`), a topic vocabulary |
| `queries/`, `use-cases/` | optional: the graph's questions and use cases as query plans, with pinned answers |
| `incoming/` | catal-commons only: contributions waiting to be folded in |

Tools still read the older layout, the parts one level down in `parts/`, in a data repository. Tools read the folder
as one graph: `scale graph validate graphs/<name>`, `scale graph query graphs/<name> PLAN`.

## Each source's rights are respected

- **No source texts.** No PDF or page text of a source is committed, the public-domain ones included; each source
  is identified in its `literature/sources.json` by its identifiers and its PDF's sha256.
- **No quoted text of a source in copyright.** Every `rights.yaml` here sets `limits: {quote_chars: 0,
  source_chars: 0}`: a quote from a source in copyright (or one whose rights are unknown) is withheld, kept only as
  its sha256 and length with its locator, and anyone who holds the source restores it (`scale evidence
  rehydrate`). Public-domain and openly licensed sources are quoted in full. `scale check` enforces it (`scale
  evidence report --all`).
- **Facts in our own words.** Records state values, conditions and claims; a claim is written in the curator's own
  words, never copied.
- **Public only.** Every record is `access: public`; project data not cleared for publication is never committed.

The records themselves are CC-BY-4.0 ([governance/licensing.md](../governance/licensing.md)).

## Not yet

- The improved skills for finding, downloading and curating sources, and the agents that grow the commons with spare
  compute; until then people add sources ([Contribute](../README.md#contribute)).
- Merging graphs into bundles, and how the community shares and reuses graphs legally: settled once the commons and
  a few more graphs are curated.
