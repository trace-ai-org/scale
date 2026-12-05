- **A curation upgraded to a newer schema can be re-read on a model behind an API (skills; no schema change).**
  `skills/upgrade-curation/scripts/reread.py` does the skill's re-reading step for a source folder: a curator model
  reads only the pages the worklist and the new quantity kinds point to, code writes a value only with a verbatim
  quote, within what the upgrade made recordable, and validated, and a checker model confirms each value against its
  quote. Units that cannot fit are refused, and OCR-noise pages and p-prefixed units are left to a reader of the
  page images. Use it instead of curating the papers again after an upgrade.
