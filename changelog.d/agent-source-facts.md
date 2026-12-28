- **A fact record of a source (tools; no schema change).** `python -m scale.factrecord run DIR` records what a source
  states as short, separate facts in its own words, each with the sentence, table cell or plotted series it rests on,
  and lists the numbers and sentences left out with the reason. `text` prints a record, and `folder` makes a curation
  folder from it, so a source can be curated again from its facts. A record is a model's reading and is not claimed to
  be complete; one with a failed call says so.
- **Figures in a fact record.** Each panel is read enlarged; with `--figure-proof-model` a closer reader proof-reads the
  panels that plot values and writes only its corrections (`--proof-si`: the supporting information's too). When the
  letters found in a drawing leave a gap, the whole figure is read by eye as well.
- **Tables in a fact record.** A table whose cells the code cannot find is transcribed from the picture of its page, and
  refused when it gives numbers the page does not print.
- **No run of the source's words stays in a fact record.** A statement that shares one with the source is put otherwise,
  which counts only when its numbers stay the same; one that still shares a run is marked and counted.
- **Only the pictures that facts cannot stand for are kept beside a record.** `--images key` (the default) keeps
  micrographs, photographs, maps, and plots that could not be read or settled; `all` and `none` keep every picture or none.
