- **The document map places figures on scanned pages (tools; no schema change).** A scanned PDF is one image per
  page, often under an OCR text layer, so no figure was drawn apart from the page and every figure was listed as
  `unmapped`. On such a page, a figure above its caption is now the space between the last body line above it, in
  the caption's column, and the caption (`kind: raster`, `scanned: true`): a place to look on the page image, not an
  exact frame.
