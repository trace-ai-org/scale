- **`@scale-agents` reads the event from a file the workflow writes before it starts (workflow; no schema change).** A
  newer Claude Code refused the agents' `uv run scale thread <n>` under the bare `Bash` allowance, so every run ended
  blocked before reading the issue or pull request. The workflow now writes the thread to `~/scale-thread.md` before the
  agents start, and their shell is explicitly allowed `uv run` (the tools and the tests); the denied commands are
  unchanged.
