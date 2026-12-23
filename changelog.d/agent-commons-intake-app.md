- **A graph contributed to catal-commons is proposed by the commons intake's own GitHub App, not under a person's account
  (workflow, service; no schema change).** The intake opened its fold pull requests with a maintainer's token, so GitHub
  showed the maintainer as the author of other people's contributions and did not let them approve one. It now asks for a
  short-lived token of a GitHub App, minted for the run from the workflow's identity with no key stored; the contributor
  stays credited on the leaderboard and in the pull request, and is now also the commit's co-author. Until a person
  sets the App up (governance/repository-settings.md), the intake only comments what folding would add.
- **A stranger's pull request can no longer stop the commons intake or hold a paper back (service; no schema change).** A
  fork's branch named `contrib/…` counted as an open contribution, so one with a broken file stopped every intake run and
  one naming a paper's DOI kept the real contribution out; only this repository's branches count now. A contributed title
  stays on one line, so it cannot forge a co-author or skip the checks, a contributed source id is no longer printed in the
  pull request, and a fold whose pull request fails to open leaves no branch that blocks the next try.
