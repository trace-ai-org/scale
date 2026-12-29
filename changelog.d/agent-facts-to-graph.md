- **A graph from a fact record (tools; no schema change).** `python -m scale.factgraph DIR --out OUT --model M` builds a
  source's graph from its facts alone, without the source. A model says which record each fact belongs to; code copies the
  number, the unit and the evidence from the fact, so no number is written a second time. A second model may review where
  each value was put (`--review-model`). What fits no record is listed, and `scale source check` reads the result.
- **Whose value is it (tools).** `scale.factplace` holds the checks made on a placement: a value measured on another
  sample, under another condition, or of another quantity than its printed label says is moved, or left off and listed.
