- **catal-commons pins schema 0.8.7 (graphs; no schema change).** The graph explorer curates under the current schema,
  and the commons intake folds a contribution only into a folder that pins the same version, so every contribution made
  under 0.8.7 was refused while catal-commons pinned 0.8.4. The folder is upgraded mechanically (`scale graph upgrade
  --write`): the three steps from 0.8.4 add optional properties only, no record is rewritten, every id is kept, and
  validation is unchanged (0 errors). Contributions made under 0.8.7 now fold.
