- **A paper is curated with its supporting files in the explorer (site; no schema change).** Curate a source takes up to 10
  with each paper: its SI, data tables or notes (`.pdf`, `.docx`, `.txt`, `.md`, `.csv`, `.tsv`, `.xlsx`). They are read as
  the paper's pages S1, S2 … by the curate-corpus skill's own reader and recorded under the paper, not as sources of their
  own. A file named as supporting information goes with the only paper in the list by itself. A private copy of a paper
  holds their text too, not the files. Once added, the page says how many more pages there are to read.
- **A long file name no longer stretches the Contribute window (site).** It is cut to the window's width under the title.
- **Long supporting information is read a few pages at a time.** `read_pages` takes `supplementary: true`; beyond 40,000
  characters, supplementary pages no longer all follow the last page in one answer.
- **An empty cell of an Excel supporting file keeps its place,** so that each value stays under its own header
  (`si_pages.py`); values after an empty cell moved one column to the left before.
