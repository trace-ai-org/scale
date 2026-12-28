- **A paper's facts made in the graph explorer (site, tools; no schema change).** With your own API key, Curate a source
  can make a PDF's fact record instead of its graph (Make facts, a trial): what its text and tables state, as short facts
  to search and download. The PDF stays in the browser, its text goes to the provider whose key you use, and SCALE
  receives nothing. SCALE's own recorder runs in the page (`scale.factsteps`, `site/factsworker.js`) and says which model
  calls are due; the page makes them. Figures, pages without a text layer and supporting files are not read, and the
  record says so. `scale.factrecord`'s recorder takes `figures=False`, and `curate.start` takes `ocr="never"`.
