- **A graph from a fact record (tools; no schema change).** `python -m scale.factgraph DIR --out OUT --model M` builds a
  source's graph from its facts alone, without the source. A model says which record each fact belongs to; code copies the
  number, the unit and the evidence from the fact, so no number is written a second time. A second reading reviews
  where each value the text states was put (`--review-model` gives it to another model). What fits no record, and any
  call that failed, is listed, and `scale source check` reads the result. It needs no PDF reader: the points of a figure
  come from the record.
- **Whose value is it (tools).** `scale.factplace` holds the checks made on a placement: a value measured on another
  sample, under another condition, or of another quantity than its printed label says is moved, or left off and listed.
- **A value keeps the words of its fact (tools).** Each value a fact gives carries the fact's subject, statement and context as
  its note, so that a price or a time says of what. A reference material gets a record of its own, a treated sample is
  told from the untreated one, a unit is kept whole and a bound stays a bound.
- **Long sources, whole answers (tools).** The records of a source too long for one answer are written a stretch of its facts
  at a time, each told the records there are. An answer the model did not finish counts as a failed call and is not read as a
  short one.
