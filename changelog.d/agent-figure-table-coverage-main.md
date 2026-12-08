- **`scale source check` warns of every figure and table of the document map that the curation leaves uncovered
  (tools, skills; no schema change).** Before, only the figures an agent named to `check_figures.py` were checked, so
  a figure or table it never opened went unnoticed. Now each figure and table of the folder's map that no value's
  evidence names, no gap explains and the curator's report does not list under `no_values` (a micrograph or a scheme
  holds no values) is a warning, with its page and how it is drawn; the check never fails on it, and a folder without
  a map gets none. The fix and the second reading of a curation run start from these warnings.
