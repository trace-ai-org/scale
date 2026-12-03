# Fixtures of the digest's non-catalytic results (tests/test_digest_non_catalytic.py)

Plain text files (`*.json.txt`), so that no tool globbing `*.json` or `*.graph.json` (`scale check`, intake, rights,
`scale graph build`) reads them as documents. The test copies them to a temporary `*.graph.json`.

- `chemreasoner.graph.json.txt`: a derived representative curation of Sprueill et al., ICML 2024 (PMLR 235), p. 7,
  System Implementation, with one aborted evaluation (Experiment, `experiment_status: aborted`). Quotes are withheld.
- `uq.clean.graph.json.txt`: a derived representative curation of Bilbrey et al., npj Computational Materials
  (doi 10.1038/s41524-026-02051-8, CC BY 4.0), Table 1, alkaline Na-O2* row: pretrained vs fine-tuned Wasserstein
  distances (Å) of MACE and UMA against AIMD.
- `published-cells.csv`: the published cells the clean graph is keyed against.

Source attribution: both papers are cited, never redistributed; the derived records are CC-BY-4.0 (REUSE.toml).

## counterexamples-never-ingest/

`uq.wrong-column` (MACE FT 0.50 instead of 1.40, the UMA column's value, with a quote that still matches) and
`uq.digit-slip` (14 instead of 1.40) are **deliberately wrong**. They are **not author claims**, are **never to be
ingested, cited or treated as reviewed research**, and must stay out of any folder a tool reads as documents.
They exist to show that the digest lists values as recorded and does not verify them.
