# SCALE Catalysis (catal-commons)

SCALE's shared catalysis graph. It grows one source at a time:
each pull request adds `sources/<slug>.json`, the source's rights in `rights/<slug>.yaml` and, where it reaches
species, reactions or people the graph already holds, links to them in `shared.json`. Agents will grow it
with spare compute; the skills and the workflow for that come later.

[`literature/`](literature/README.md) holds what catalysis brings to SCALE's general skills: the topic vocabulary
`index-sources` uses.

## Every source, quoted as its licence allows

The commons takes every source, whatever its licence: open access or not, public domain or in copyright. What a
source's licence changes is only how much of its text the commons quotes, never whether its records are kept. Every
record (each value with its unit, conditions, outcomes and claims written in our own words) and every evidence
locator (page, section, figure, table) is kept for every source; the records are CC-BY-4.0. Each source's class is
recorded in [`rights.yaml`](rights.yaml) or, for a source added since, `rights/<slug>.yaml` with its licence and the basis for it, and `scale check` enforces the quoting
([`tools/rights.py`](../../tools/rights.py)):

| class in its rights entry | for example | what the commons quotes |
|---|---|---|
| `public_domain` | US patents; works published in the US before 1931 | every quote, verbatim |
| `open` | an open licence, named by its SPDX id (CC-BY-4.0, CC0-1.0, …) | every quote, verbatim |
| `restricted` | text under terms that limit reuse | no text: each quote withheld |
| `in_copyright`, or no entry | most journal articles | no text: each quote withheld |

A withheld quote keeps its locator, and its note keeps the quote's sha256 and length, so anyone who holds the source
restores the exact text (`scale evidence rehydrate`) and checks it. Elsewhere SCALE allows short quotes of a source in
copyright (at most 300 characters each, 4,000 per source); the graphs in this repository set that cap to 0
(`limits` in `rights.yaml`).

One licence rule holds every route into the commons: a source keeps its quotes only under a licence that this
folder's CC-BY-4.0 records can carry, CC BY or the public domain (CC0, the Public Domain Mark), given to the published
text. The explorer's *Contribute* reads the Crossref record of the source's DOI before the graph leaves the page, and
the intake reads it again before folding the source in, whatever licence the graph states; so does the web service
for a graph curated in the reader's browser. A source the service or `scale source start` curated carries the
licences Crossref gives its published text (and the licence of an open copy it read, a manuscript's marked as such),
and `scale graph contribute`, which the service runs too, holds that entry to the same rule
(`rights.commons_rights`): a manuscript's licence alone does not count, nor does a public-domain class beside another
Creative Commons licence. The source's rights entry then says `open` (or `public_domain`), the licence, and
where it was read. Every other source (NonCommercial, NoDerivatives or ShareAlike terms, a licence of the accepted
manuscript or for text mining only, no licence, no DOI, or no answer from Crossref) is recorded as `in_copyright` and
keeps no quote. The person who reviews the fold pull request, or a later one, may record a source's
actual class with its basis (a public-domain patent, an open licence printed on the article); its quotes then come
back with `scale evidence rehydrate` from the source text.

## Adding a source

From the [graph explorer](https://trace-ai-org.github.io/scale/): curate the publication with your own model key,
then **Contribute** on its card. The page signs you in with GitHub and opens a pull request that adds the graph to
[`incoming/`](incoming/README.md), for you to review and create under your login, your credit; its quotes are withheld
unless Crossref records its source in the public domain or under CC BY (above). The commons intake (`.github/workflows/commons-intake.yml`, [`service/scaleweb/intake.py`](../../service/scaleweb/intake.py))
reads it as data, checks that the source is not here already (on main or in an open contribution), and opens the bot's
fold pull request that adds it, crediting you; a person reviews and merges it. With the web service running
([`service/`](../../service/README.md)), the service opens the fold pull request itself. From the command line:

```bash
scale source start --doi DOI --out W        # then curate W/<slug>.graph.json and scale source check W
scale graph contribute W/<slug>.graph.json --to graphs/catal-commons            # already here? what it would add
scale graph contribute W/<slug>.graph.json --to graphs/catal-commons --write    # write the files, then a pull request
```

`scale graph contribute` refuses a source already here: the same DOI, identifier, text digest, or title and year.
It moves the ids into `scale:commons`, leaves out the one-source graph's steward and project, adds the source's
rights entry, caps its quotes under the limits here, and merges its evidence into the shared records it reaches. It
writes only when the commons builds and validates with the source. By hand, the steps are:

1. Curate the source with the `curate-corpus` skill into a scale-catal document (`ns` `scale:commons`: the source is
   `scale:commons/source/<slug>`, its records `scale:commons/<slug>/...`), reusing the ids of the shared records
   already here (`shared.json`).
2. Record its rights in `rights/<slug>.yaml` (class, licence, basis, text_chars). A source in copyright keeps no quoted
   text: `scale evidence cap <doc> --rights graphs/catal-commons/rights.yaml --output <doc>` withholds it.
3. Add it as parts: `scale graph split <doc> --out <scratch>`, then copy its `sources/<slug>.json` here and merge its
   new shared records into `shared.json`.
4. `scale graph validate graphs/catal-commons` (0 errors) and `scale check`, then open the pull request.

Rules for every graph here: [../README.md](../README.md).
