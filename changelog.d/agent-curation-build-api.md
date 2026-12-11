- **A build API for curating a folder in code (tools; no schema change).** `scale.build.Builder(folder)` writes
  records, links and values as calls (`N`, `L`, `V`, `T`, `NR`, `SET`, `ADD`) with evidence cited by sentence id,
  and reads a table cell from the document map by table, row and column (`C`), applying the power of ten its column
  header prints and keeping the printed cell as `as_reported`. Quotes are made by the same code as the agent tools'
  `upsert`. Short ids are placed in the source's namespace and a value's evidence goes on its record. Every mistake
  (an unknown label, link type or property, a link end the link does not take, a sentence id the page texts lack, a
  cell that is not a number, a property written twice with two values) is listed, and nothing is written until it
  is fixed: the API repairs nothing.
