- **A pull request writes its changelog entry to a file of its own under `changelog.d/` (tools, contributor
  instructions; no schema change).** Every pull request added its entry at the top of `## Unreleased` in
  `CHANGELOG.md`, so any two open ones conflicted there, and the push that resolved the conflict dismissed the
  reviewer's approval. An entry is now a fragment, `changelog.d/<branch>.md`, so two pull requests never touch the same
  file. `scale changelog show` prints the unreleased entries; `scale changelog collect`, a step of preparing a release,
  moves the fragments into `CHANGELOG.md` and deletes them. `scale schema check` accepts a fragment as a schema change's
  changelog entry. `AGENTS.md`, the `@scale-agents` systems engineer, the evolve-schema skill, the pull-request template
  and the release process say so.
