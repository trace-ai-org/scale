- **The digest lists negative results outside catalytic tests (tools; no schema change).** `scale source digest` listed
  only catalytic tests under negative results, so a failed or aborted computational run and a before/after comparison
  of an analysis were reported as "None recorded". Its new `non_catalytic_results` field lists an Experiment, Analysis
  or Computation that failed or was aborted (with the record's reason) and `_pretrained`/`_finetuned` pairs within one
  such record, as recorded, with the direction "not stated"; section 3 shows them under a sub-heading and its "None
  recorded" names the record types examined. JSON consumers see one new key.
