# Digest: failed runs and worsening comparisons (issue #185): evidence record

Answers #185. Reporter's fixtures (PR #183) are in `tools/tests/fixtures/digest-non-catalytic/`; the two deliberately wrong
graphs are in `counterexamples-never-ingest/` and are never ingested.

## Motivating records

| source | locator | what it shows |
|---|---|---|
| Sprueill et al., ICML 2024, proceedings.mlr.press/v235/sprueill24a | p. 7, System Implementation | an evaluation the authors did not complete (an aborted computational Experiment, with the authors' reason) |
| Bilbrey et al., Nat. Comput. Mater./npj, doi:10.1038/s41524-026-02051-8 (CC BY 4.0) | Table 1, alkaline Na–O2* row | Wasserstein RDF distance vs AIMD, pretrained and fine-tuned columns, for MACE and UMA; the table's note says smaller means better agreement |

The digest read only CatalyticTest records, so these were skipped and section 3 said "None recorded".

## Existing concepts considered

- `experiment_status` (failed/aborted) and `status_reason` already express the aborted run: no schema change.
- No property states a metric's direction or a baseline: direction exists only in the record's prose `note`. The digest
  therefore lists pretrained/finetuned pairs with `direction: not stated` and quotes the note verbatim; it never parses
  prose. A provisional `better_when` property is deferred until a reviewer wants ranked "worsened" claims.
- Pair detection (`*_pretrained`/`*_finetuned` keys, same unit) is a listing convention, not a schema rule.
