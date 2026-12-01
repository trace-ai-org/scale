# Contributions waiting to be folded in

A graph curated in the [graph explorer](https://trace-ai-org.github.io/scale/) is contributed here, with every quote
of a source in copyright withheld. Its *Contribute* button signs you in with GitHub and opens GitHub's pull request page
for you, the graph attached and the description filled in, to review and create under your login (your credit on the leaderboard) ([`service/github-login`](../../../service/github-login/README.md)).
Until that sign-in is set up, the button downloads the graph and opens GitHub's upload page for this folder: drop the
file there, then **Propose changes** and **Create pull request**.

The commons intake (`.github/workflows/commons-intake.yml`, `service/scaleweb/intake.py`) reads the files as data,
every page of them, and folds them into catal-commons with `scale graph contribute` one after the other in one working
copy of the commons, each source taken as in copyright (no quote kept): a shared record (a species, a reaction) an
earlier source added is matched by the later ones and gains their evidence instead of being added again. It opens ONE
fold pull request with every source it folded, crediting you for each, says source by source what was added, what
catal-commons (or an earlier file of the same pull request) holds already and what was not folded and why, and closes
yours. A pull request may hold any number of sources, one file each (the explorer commits them in one commit); a file
may be as large as GitHub keeps one (100 MiB). A person reviews and merges the fold pull request; the intake never
merges. Nothing stays in this folder.

**Seeding from a bundle.** A curated graph exported with its scale-catal document (`scale graph export G --to
kg-bundle --public --with-document`, [docs/kg-bundle-format.md](../../../docs/kg-bundle-format.md)) goes the same
way: *Add a source*, a new local graph with access Public, drop the bundle's zip, then *Contribute*. The quotes of its
public-domain or openly licensed sources are withheld here too, since nobody verified their licences; a person who
records a source's rights in `rights.yaml` restores them with `scale evidence rehydrate`.
