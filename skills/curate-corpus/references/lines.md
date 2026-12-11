# Curation as lines (curate-corpus)

A section of a source can be curated as short lines instead of JSON. `python -m scale.lines <folder> <file>`
(or `scale.lines.run`) compiles them into the build API (`scale.build.Builder`), which checks them against the
schema the folder pins and quotes the cited sentences. Nothing is repaired: every line that cannot be compiled
is listed with its number, and nothing is written until the lines are fixed. `--dry-run` lists the problems
without writing.

## The lines

One statement per line. Fields after ` | ` are separated by `;`. `@` starts the evidence: sentence ids of the
page texts only (`@4.2`, `@4.2,4.3`, `@4.2-4.4` for consecutive sentences of one page).

```
# a comment
DEFAULT CatalyticTest | test_kind=activity
catalyst/{cu,cuzn} Catalyst @3.1 | name="{1}"
test/run-{cu,cuzn} CatalyticTest @3.1 | name="run over {1}"
.conditions.temperature = 250 °C @3.1
.conditions.pressure = 50 bar @3.1
> EXAMINES catalyst/{cu,cuzn} @3.1
USE test/run-cuzn
.conditions.rate_constant = tab1:2:2 s-1
L COMPARED_WITH test/run-cu test/run-cuzn @3.4
```

- `<kind>/<name> <Label>` writes a record and makes it current; `{a,b}` or `{1..3}` writes one per part, and
  `{1}` in the line stands for the part. A link from records written this way to targets written the same way
  pairs them in order (`run-cu` with `cu`).
- `.<prop> = <value>` sets a property of the current records; `.<map>.<key>` an entry of a map property;
  `.<list>[<id>]` an entry of a list property with that value id.
- `> TYPE <target>` links the current record to a target, `< TYPE <source>` a source to it, and
  `L TYPE <source> <target>` any two records.
- `USE <id>` makes a record written above current again; `DEFAULT <Label> | ...` gives every later record of
  that label the fields (its own fields win).

A value is a number and the unit as printed (`12.5 mF cm-2`, `1 ` for a number without one), a range
(`500..550 K`), approximate (`~85 %`) or a bound (`>12 h`), words in quotes (`"room temperature"`), `NR` with a
reason for a value the source does not report, or a cell of a table of the document map (`tab1:3:2`: the table,
its data row from 1, its column by index or by a word of its header; the header's power of ten is applied and
the cell kept as `as_reported`). `as="..."` gives the value as printed when it is printed differently.

## What is not a value

The compiler checks the first two; the others are for whoever writes the lines.

- **A number not printed in the sentence cited.** Cite the sentence that prints it. Never fill in values between
  the ends of a stated range: "from 0 to 100 mol %" is one range, not five catalysts at 0, 25, 50, 75 and 100.
- **A number that is part of a date or a reference.** "The meeting of September 10 to 14" is not a 14 mol %
  composition, and "vol. 20" or "20 (1928)" is not a value of anything.
- **Conditions or results of cited work.** A temperature or a yield that the source reports for another
  author's work ("Patart used 400 °C") belongs to that work, not to this source's tests. Record it only as a
  claim about the cited source, or not at all.
- **The wrong kind of test.** Name tests by what the source did (thermal catalysis, electrochemistry,
  photocatalysis), not by the kind most sources in a corpus report.
- **A misread scan.** On a scanned page the text is OCR. Check a value that matters, or that looks out of line
  (a space velocity of 15,000 where the page image prints 75,000), against the page image before writing it.
