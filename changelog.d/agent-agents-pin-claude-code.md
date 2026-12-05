- **`@scale-agents` runs on Claude Code 2.1.336, pinned (workflow; no schema change).** Claude Code 2.1.337 refused the
  agents' `uv run` (the tools and the checks) and some `git push`es although their allowed tools permit them, so runs
  ended blocked before checking or pushing their work. The workflow now installs 2.1.336 and hands it to the action; the
  pin is raised once a newer version runs a test event cleanly.
