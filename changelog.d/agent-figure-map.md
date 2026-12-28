- **Figure regions in the document map (tools; no schema change).** A figure is now found from the pictures on the page
  (`tools/pictures.py`), each given to the caption nearest it, instead of from everything drawn between two captions. A
  running head's rule or a badge at the foot is no longer taken for a figure or joined to one; a figure beside its
  caption, in the other column's row, or made of many small pieces is found whole, with its labels. The `pdf` extra now
  needs PyMuPDF 1.24.2. Folders mapped before keep their old regions until `scale source map DIR` is run again.
- **Captions found in more layouts (tools).** A caption label set in a font of its own, with no bold flag and no full
  stop, opens a caption, and a page that lists the figures of a supporting information file (five or more) is no longer
  taken for the captions themselves.
