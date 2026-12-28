- **Open contributions to catal-commons no longer block one another (tools, web service; no schema change).** Every
  contribution appended its source's rights to `rights.yaml` and its credit to `contributors.yaml`, so merging one
  made every other open one conflict, and an approved pull request with passing checks stayed unmerged. A contribution
  now adds files of its own, `rights/<slug>.yaml` and `contributors/<slug>.yaml`, read together with the two lists,
  whose entries stay where they are. The rights limits stay in `rights.yaml`; a source with two entries is refused.
  Two contributions that extend the same record of `shared.json` can still conflict. An earlier release of the tools
  does not read the new files: use this one with the current catal-commons.
