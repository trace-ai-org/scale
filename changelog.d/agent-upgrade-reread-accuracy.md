- **The automated re-reading of an upgraded curation recovers more of what the new schema can hold, and records fewer
  wrong values (skills; no schema change).** `skills/upgrade-curation/scripts/reread.py` now moves values the older
  curation kept under free names onto the added kinds and properties with their evidence, offers the curator every
  number a page prints in a unit an added kind takes that the graph lacks, and copies a condition stated once for a
  group of runs to the records it covers. A printed range stays a range, `cell_operation` goes only on
  electrochemical tests, and the checker judges each value against its kind's definition. One pass is now the
  default. It also fixes an undo that removed every unnamed entry of a list when the checker refused one of them.
