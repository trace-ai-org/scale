- **A curating agent now sees every figure and table of a source before it reads (tools, skills; no schema
  change).** `scale source map <folder>` writes a document map (`work/doc_map.json`, and `work/doc_map.md` for the
  agent): each figure and table of the article PDF and of every supporting-information PDF the page texts hold, found
  by its printed caption, with the page it is drawn on and its caption's page, its region, whether it is drawn as
  vector paths or embedded images (or could not be placed: `unmapped`), and each table's cells as TSV, one file per
  page a table runs over. SI files are found by the sha256 recorded when they were appended, not by their names.
  `scale source start` makes the map when PyMuPDF is installed (and starts without it), `curate_run.py prepare` makes
  it again with the SI, and the curate-corpus skill reads it first.
