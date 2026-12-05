- **Queries and searches over MCP, HTTP and `scale call` answer in the compact model view by default (tools; no
  schema change).** A call on one graph that names no `view` now returns the model view (each evidence item and source
  once, rows in pages) instead of the full result, which repeated them for every row; `view: "full"` still returns the
  full result and expanding the model view restores it exactly. A call across graphs and the Python `ScaleToolkit`
  default (`compact=False`) are unchanged. A test on the methanol example's 58-row query fixture measures characters,
  not tokens.
