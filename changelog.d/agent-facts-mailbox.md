- **Keep a paper's facts instead of the paper (service; no schema change).** The mailbox takes a fact record at `/facts`,
  for a paper of any licence, and the pictures it lists as kept where it would take the paper itself. `scaleweb.mailbox`
  files the record as the source, so `--recurate` curates it again from its facts. The mailbox has to be deployed again.
- **A kept paper can be replaced by its facts.** `python -m scaleweb.mailbox --facts KEY --from FOLDER --drop-paper` keeps
  the record and deletes the PDF and its text, and refuses when the record says it was made from another file or other page texts, has another DOI, is not complete, lacks
  a picture, or was made without the supporting information the kept text has. `scale.factrecord` now writes the digests
  of the PDF and of the page texts into the record (`source.pdf_sha256`, `source.text_sha256`) for this.
