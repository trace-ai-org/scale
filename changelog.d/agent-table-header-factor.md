- **The document map says when a table column's header prints a power of ten (tools; no schema change).** A cell
  printed `3.2` under `i0 (×10⁻⁵ mA cm⁻²)` is 3.2 × 10⁻⁵ mA cm⁻², and one under `k × 10³ (s⁻¹)` is 3.2 × 10⁻³ s⁻¹;
  read cell by cell, the factor is easy to lose. Each table segment now lists such columns under `column_factors`
  with the factor, and `work/doc_map.md` names them beside the table. The cells stay as printed: the curator records
  the quantity, with the printed cell as reported. A power written only by its digits (`(103 h)`, a superscript lost
  in extraction) is not read, except after a times sign (`σ2×103`).
