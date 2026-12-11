- **Check errors with one right fix are repaired by a script (skills; no schema change).**
  `skills/curate-corpus/scripts/fixgraph.py <folder>` runs `scale source check`, repairs the errors whose fix is a
  matter of the record's shape, and checks again: two values under one id get their own ids, a link from a record to
  itself is dropped, a property a label fixes takes the label's value, an enum given as a value object becomes its
  word when the enum allows it, a number written as text becomes the number, a `missing_reason` off the enum on a
  `not_reported` value becomes `not_stated_in_source` (the text kept in the note), and a bare word in a list of
  values or an undeclared property moves to `unmodeled`. It never reads the source or changes a number, a unit or
  what a value refers to; every repair is printed and kept in `work/fixgraph.json`.
