- **The contributors' score adds up points for each paper instead of a share of the leader's totals (tools, site, service; no
  schema change).** A score was each count divided by the largest on the board, so the first contributor had 1.00
  whatever they added, and everyone else's fell when the leader added more. Each paper that is not free to read now
  earns 1 + √facts / 10 + completeness (the 1 from 25 facts on), and a score is their sum: it only grows, and nobody
  else changes it. The columns are the same; *How scoring works* explains the points with an example, and a paper's
  score shows its facts and completeness on hover. In `data/leaderboard.json` and `GET /leaderboard`, `formula` replaces
  `weights`.
