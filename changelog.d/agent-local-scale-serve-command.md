- **The explorer's Local SCALE shows a command that works, and says why a server could not be used (site; no schema
  change).** The menu told readers to run `uvx scale-catal serve --graph FILE`, which runs the latest release, v0.4.0,
  whose `scale serve` refuses `--graph`; the page then only said the server did not answer. It now shows
  `uvx --from git+https://github.com/trace-ai-org/scale scale-catal serve --graph FILE` (the repository's main branch)
  until a release has `scale serve --graph`; setting `SERVE_RELEASE` in `site/localscale.js` to that release makes it
  `uvx --from "scale-catal>=X" scale-catal serve --graph FILE`. A test checks that the command the page shows, and
  every `uvx … serve --graph` command the docs show, runs a SCALE whose `scale serve` takes `--graph`. When connecting
  fails, the page says whether nothing answered (and that the browser may ask to let the page reach apps on the
  computer), something answered that does not let the page read it (an older SCALE, a server not allowing this page,
  another program) or a server has no `/documents`, each with the command to run; a server that stops answering later
  is reported as stopped. `docs/kg-bundle-format.md` shows the same command. The menu's button reads *Connected*
  (nothing to do) while connected to the address typed, *Connect* for another address and *Try again* after an error,
  instead of *Reconnect*, which read as if the connection had dropped; *Check again* re-reads what the server serves.
  The menu no longer shows the server's version: a checkout of main reports the last release's, and the page reads
  what a server can do from what it answers.
