- **A paper's facts made in the graph explorer (site, tools; no schema change).** With your own API key, Curate a source
  can make a PDF's fact record instead of its graph (Make facts, a trial): what its text and tables state, as short facts
  to search and download. The PDF stays in the browser, its text and pictures of the pages with tables go to the provider
  whose key you use, and SCALE receives nothing
  unless you send it the facts. SCALE's own recorder runs in the page (`scale.factsteps`, `site/factsworker.js`) and says which model
  calls are due; the page makes them. Figures, pages without a text layer and supporting files are not read, and the
  record says so. `scale.factrecord`'s recorder takes `figures=False`, and `curate.start` takes `ocr="never"`. A table read from the
  picture of its page is read by the proof-reading model when one is given, and is no longer refused because the page's
  text layer sets its numbers otherwise (`10^3` as `103`).
  This part of the page loads PyMuPDF, which is under the GNU AGPL; the page and `NOTICE` say so and link its source.
