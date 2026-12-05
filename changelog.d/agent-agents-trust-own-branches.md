- **`@scale-agents` may run the tools and tests on its own pull requests again (workflow; no schema change).** The
  Claude Code action began denying package managers, test runners and interpreters (`uv run`, `python3`) on pull
  requests whose author lacks write access, and the Claude GitHub App's own pull requests count as such, so the agents
  could neither check nor push their work there. The workflow sets `restrict_untrusted_prs: "false"`; forks still never
  run and only a collaborator's event starts a run. The Claude Code version pinned for this, wrongly, is unpinned.
