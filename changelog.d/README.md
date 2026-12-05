# Changelog fragments

Each pull request writes its changelog entry to a file of its own here, never to `CHANGELOG.md`. Every pull request
used to add its entry at the top of `## Unreleased`, so any two open ones conflicted there, and the push that resolved
the conflict dismissed the approval. Two new files never conflict.

- **Name** the file after the branch, with `/` as `-`: `changelog.d/agent-my-change.md`.
- **Write** one or more entries as `CHANGELOG.md` writes them: a list item that opens with what changed, the area and
  whether the schema changed, continued on lines indented by two spaces:

  ```markdown
  - **What changed for a person using SCALE (tools; no schema change).** Why, and what to do differently.
  ```

  No headings: the entries go under `## Unreleased`.
- **Read** the unreleased entries with `scale changelog show` (the fragments, newest first, then what `## Unreleased`
  already holds; it exits 1 and names a malformed fragment).
- **At a release**, `scale changelog collect` moves the fragments under `## Unreleased` in `CHANGELOG.md`, newest
  first, and deletes them ([governance/release-process.md](../governance/release-process.md), step 3). A malformed
  fragment stops it, with nothing changed.

`scale schema check` counts a fragment added or changed by the branch as a schema change's changelog entry.
