- **A curator using the curation tools of the web service or the explorer can cite a sentence instead of copying a
  quote (tools; no schema change).** `read_pages` with `sentences: true` gives the page texts split into sentences
  with stable ids (`7.3`, `S12.4` on a supplementary page; `scale.sentences`), and an evidence item given to `upsert`
  with `sentence` (one id or consecutive ids of one page) gets its quote filled with that text, within the source's
  per-quote copyright cap, and a locator that starts with its page. For a value, `around` narrows the quote to the
  part of the cited sentence where the number is printed (its sign and power of ten as printed); where it is not
  printed there, the sentence is quoted whole and the result says so. No other sentence is searched, and an unknown
  id is an error returned to the model with nothing written. Sentences differ from the page text only in what the
  verbatim check ignores, so a quote taken from one is always found by `scale source check`. A quote the model
  writes itself works as before.
