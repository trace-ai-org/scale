- **A large document is read with far less memory, and the explorer says plainly when it cannot answer over one (tools
  and site; no schema change).** A document was read as one text beside its bytes and its parsed records, its digest
  computed over a second whole text and its evidence index built as one float matrix, so a document of a few hundred MB
  ran a browser page out of memory on its first question, while the page had already said it was answered over the
  whole bundle and quietly offered no questions. JSON documents are now parsed a piece at a time with their recurring
  keys and short strings kept once (`scale.util.load_json`, used by `load_doc`), the digest is hashed a piece at a time
  and the evidence index built a block at a time: the same document, digest, index and query results, byte for byte. The
  page has SCALE read a document and run a first query on it (`ScaleToolkit.prepare`, the worker's `load`) before it says
  the document is answered; one larger than the measured limit the page holds (docs/kg-bundle-format.md) is not loaded,
  and one SCALE cannot read or hold is said so in the status line and the answer card, with no question offered and the
  command that answers it on the reader's machine.
