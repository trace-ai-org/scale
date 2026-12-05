- **Local SCALE: the graph explorer answers over a document too large for the browser (site, `scale serve`; no schema
  change).** SCALE in the browser cannot hold a document of a few hundred MB, so such a bundle was drawn and searched but
  never answered. `scale serve --graph FILE` (a scale-catal document, or a kg-bundle zip whose document it extracts and
  checks) now serves the document from the reader's own computer, and the explorer's *Local SCALE* setting connects to
  it: the page keeps drawing windows from the bundle and sends every tool call on the document to that server, with the
  same tools, arguments and results as its worker. The page uses the server only when its document's sha256 is the
  opened one's, and accepts only loopback addresses; the server answers only the published explorer, loopback pages and
  origins named with `--allow-origin`, runs only the explorer's reading tools on the documents it serves, refuses a
  request addressed to a host name that is not loopback, and reports the document's access levels for the page's egress
  gate.
