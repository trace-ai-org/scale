- **A run's sources curated on an OpenAI-compatible endpoint without an agent loop (curate-corpus; no schema
  change).** `curate_run.py engine --run <run> --checker-model <model>` curates each prepared source with the run's
  endpoint and curator (`prepare --curator api:<model> --api-base-url …`); `scripts/engine/curate.py <folder>` does
  one folder. The curator writes each section as short lines, one record, value or link per line
  (`scripts/engine/rules_dsl.md`), compiled by `scripts/engine/dsl.py` to a build API (`scripts/engine/api.py`); a
  section of many table cells is written as Python against the same API, and `--format python` writes every
  section that way. A line the compiler cannot read goes back to the model with the check's errors. Code builds the
  graph; a checker model confirms values against their quotes and a completeness pass asks for numbers left
  uncited. Mechanical repairs with one right answer are made by code and listed: a value or conditions map given
  to several records is copied per record, positional arguments written after keyword ones are moved before them, a
  link from a record to itself is dropped, a short text not verbatim in the source becomes the record's description
  rather than a quote, a Faradaic efficiency or yield a figure reader put on an LSV record moves to the CA record of
  its potential, a power of ten printed in a unit (`10-5 mA/cm2`) or a table column header (`i0 (*10-5 mA/cm2)`)
  scales the number with the printed one kept as reported, a printed range stays a range while the two parts of a
  composition (`92–8 % v/v`) do not become one, brace-expanded records link to brace-expanded targets pairwise, a
  list of enum words is stored as the words, two values under one id get their own ids, and a dimensionless
  efficiency recorded as an energy yield moves to the test's results. Figures drawn as images are left as jobs
  (`work/engine/raster/`) for a page-image reader, whose rows are merged and, where the axes are calibrated, snapped
  to the measured traces. `curate_run.py engine` writes `work/curation.json`, as a curator subagent writes it (the one-folder script leaves the graph only), so the second reading
  and fixes follow unchanged. The endpoint, the models, the key's variable or keys.txt name, the scale command
  (`SCALE_CMD`) and tesseract (`SCALE_TESSERACT`, optional) are flags or environment; nothing is hard-coded. Offline
  tests: `skills/curate-corpus/tests/test_engine_repairs.py`.
