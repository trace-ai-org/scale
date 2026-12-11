- **Curation as lines (tools; no schema change).** `python -m scale.lines <folder> <file>` compiles short lines (a
  record, a property, a map or list entry, a link, with sentence ids as evidence) into the build API, and writes
  them only when no line has a problem; each problem names its line. A value whose number is not printed in the
  sentence it cites, or is printed there only as part of a date or a reference, is a problem rather than a value.
  `skills/curate-corpus/references/lines.md` describes the format and what is not a value. The build API now merges
  a map property written twice (`conditions`) entry by entry instead of calling it a conflict.
