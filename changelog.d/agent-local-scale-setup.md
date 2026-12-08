- **Local SCALE is set up once from the explorer, then connects by itself (site; no schema change).** On a computer
  where SCALE was not running, the Local SCALE menu only said that nothing answered and showed a command to run with a
  file of one's own. The menu now has a **Copy setup line** button (Terminal on macOS and Linux, PowerShell on Windows):
  the line installs uv when it is missing, SCALE as a uv tool, and runs the new `scale serve --install`, which starts
  the server now and with the computer from then on, in the user's own account (`--uninstall` removes it). The page
  waits for the server and connects as soon as it answers, and by itself on later visits. A server started this way has
  no `--graph`: the page gives it the graph it opens through the new `POST /documents/<sha256>` (the document, or the
  bundle's zip), which the server keeps only when its bytes are that sha256 and serves again after a restart without
  being sent it. `scale serve --graph FILE` still works and is shown as the way by hand.
