- **A person's check of key values against the original, apart from machine validation (tools; no schema change).**
  `scale review values` checks a value only against the quotes of its own record, so a value and quote copied together
  from the wrong table column pass. `--checks FILE` (a reviewer's entries: record, property path, reviewer, date, the
  original's row, column and comparison basis, the value read there), `--key PATTERN` (which values are key) and
  `--template FILE` (a blank checks file) add a separate scientific-review report: a value is `reviewed` only when a
  complete check by a person agrees with the record, `rejected` when it disagrees, `held` otherwise (no check, an
  incomplete one, or a machine flag); a machine `ok` only makes a value eligible. With `--strict`, any key value not
  reviewed exits 1. Without these options nothing changes.
