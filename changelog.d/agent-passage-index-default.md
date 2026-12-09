- **A curation run keeps a passage index by default (skills; no schema change).** `curate_run.py prepare` now
  indexes every folder's page texts into `<run>/passages.db`, so a later re-reading (upgrade-curation) can look up
  passages instead of reading whole papers. `--passage-index <file>` picks another file and `--no-passage-index`
  keeps none. Preparing a run again indexes the folders not in the index yet. The index stays private beside the run.
