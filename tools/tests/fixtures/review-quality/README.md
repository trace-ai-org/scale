# Fixtures for the scientific review of key values (`scale review values --checks/--key/--template`)

Source: Bilbrey et al., doi 10.1038/s41524-026-02051-8, licensed CC BY 4.0, Table 1 (p. 3). The graphs are a derived,
representative curation of that table's alkaline and neutral rows, made to test the review; they are not a record of
the paper to cite.

- `uq.clean.graph.json`: the control; every value matches the table.
- `uq.digit-slip.counterexample.json`: COUNTEREXAMPLE, never ingest or cite. MACE FT Na-O2* is 14 where the table
  prints 1.40; machine validation must flag it.
- `uq.wrong-column.counterexample.json`: COUNTEREXAMPLE, never ingest or cite. MACE FT Na-O2* carries 0.50 with its
  quote "0.50", read from the UMA FT column; machine validation passes it, only a person's check of the original
  catches it.
- `published-cells.csv`: the printed cells of the four Na-O2* values (the oracle for the tests).
- `checks.correct.json`: a reviewer's complete checks, one per key value, with the value read in the table (fictional reviewer "Dr. Test Reviewer"); the tests derive the other check files from it.

The counterexamples carry no `.graph.json` suffix so that no folder intake picks them up; they are used only by
`tools/tests/test_review_quality.py`.
