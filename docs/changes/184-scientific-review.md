# Scientific review of key values (issue #184): evidence record

Answers #184. The motivating case is the fixture bundle of PR #183. Quotes are short, from a CC BY 4.0 source; nothing
here is run data.

## Motivating case

| source | locator | what it shows |
|---|---|---|
| Bilbrey et al., doi:10.1038/s41524-026-02051-8 (CC BY 4.0) | p. 3, Table 1, alkaline Na-O2* row | MACE PT 0.00, MACE FT 1.40, UMA PT 0.00, UMA FT 0.50 (Å). The cells are in `tools/tests/fixtures/review-quality/published-cells.csv`. |

A value read from the wrong column (MACE FT recorded as 0.50, the UMA FT cell) with its quote "0.50" passes
`scale review values`, because that check compares a value only with the quotes of its own record. Only a person who
reads the original table catches it. A digit slip (14 for 1.40) is caught by the machine check, as before.

## Existing concepts considered

- `scale review values` (machine check, value against its own quotes): kept unchanged; it cannot see a value and quote
  copied together from the wrong cell.
- `scale review sample` and the Tier 1 check: a sampled reading of the source by a person; they do not tie a person's
  reading to each key value, so they are not reused for the hold.
- Schema: no field is needed; the checks are a separate file, the record is untouched.

## Test cases and expected outcomes

All in `tools/tests/test_review_quality.py`, on the fixtures of `tools/tests/fixtures/review-quality/`.

| case | procedure | expected outcome |
|---|---|---|
| clean control with checks | `--key results.* --checks checks.correct.json --strict` on the clean graph | exit 0; 18 key values reviewed, none held or rejected |
| clean control without checks | same, no `--checks` | machine flags 0; all 18 held; exit 1 |
| digit slip | `--strict` on the digit-slip counterexample | exit 1; one `value_vs_evidence` flag on the value 14 |
| digit slip with a correct check | with `--checks` | held (machine flag, "fix the record first"); exit 1 |
| wrong column, no checks | `--key results.*` | machine validation ok for all 18; the value 0.5 held; exit 1 |
| wrong column, reviewer reads 1.40 | one check, MACE FT | rejected, the reason names 1.40 and 0.5; exit 1 |
| wrong column, full checks | all checks from the original | 17 reviewed, 1 rejected; exit 1. The clean graph then gives exit 0 |
| published-cells oracle | printed cells against the records | one mismatch (MACE FT) for the wrong column, none for the clean graph |
| incomplete check | blank row, column, basis, read_value, reviewer or checked_on | held, the reason names the field; exit 1 |
| missing field key | `basis` deleted | held |
| agent-named reviewer | "claude[bot]", "Claude", "GPT-5", "review agent", "scale-agents bot" | held, "not a person"; exit 1 |
| a range, or two checks for one value | "1.3-1.5"; the same check twice | held |
| separate fields | wrong column, `--key` | every row has `machine_validation` and `scientific_review`; the wrong-column value is ok and held; markdown heading "Scientific review (separate from machine validation)" |
| no options | `--format json --strict` on the wrong column | exit 0; no `scientific_review` in the report |
| `--key` pattern and `--template` | `--key results.na_adsorbed_o2_f*` | 2 key values; the template is blank (6 empty fields per entry) and reviews nothing |
| counterexamples not ingestible | file names | no `.graph.json` suffix; README says COUNTEREXAMPLE |

## Migration assessment

- Kind: additive tooling change; no schema change, no version raised, no migration step.
- Existing records and queries: none affected; no document moves, none is refused. Competency questions unchanged.
- Plain `scale review values` (no `--checks`, `--key` or `--template`): behaviour, report and exit codes unchanged,
  including `--strict`, which does not hold unreviewed key values.
- The hold applies only when `--checks`, `--key` or `--template` is given.

## Not done

- No automatic reading of the original (PDF): a person reads it; the tool only holds the value until that check exists.
- The other cases of #183 (a digest and a repetition case) are separate issues.
- Plain `--strict` does not hold; changing that would alter existing exit codes.

## Governance changes

`governance/public-fixtures.yaml`: one reviewed pattern for `tools/tests/fixtures/review-quality/published-cells.csv`
(four printed cells of a CC BY 4.0 table), because the data guard takes any table for raw data. A person reviews it.
