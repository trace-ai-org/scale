- **`scale review values` flags five more kinds of number slips for a person to check, and never changes a value
  (tools).** A range (`lower`, `upper`) is now checked against the pair its text prints: `range_vs_printed` when its
  bounds or signs differ ("−20 to −10 °C" recorded as −10 to 20), `range_is_composition` when the pair reads as the
  parts of a composition ("Ar/CO2 92–8 % v/v", "H2:N2 = 3:1", "80/20 wt%"; decided by a ratio sign, named species, a
  composition basis or a word, never by order alone, so "25–28 wt%" and "80–20 °C" stay ranges).
  `exponent_vs_printed` flags a number with the mantissa of a printed power of ten but not its whole signed exponent,
  including one recorded without its exponent, which the evidence check let through. Across a document,
  `unit_basis_differs` flags values of one property whose units differ only by a normalization basis (g_cat and
  g_metal, cm⁻²_geo and cm⁻²_ECSA), and `potential_sign_outlier` a catalytic test's electrode potential of the minority
  sign whose magnitude is printed with the other sign elsewhere. Each flag has a one-line reason on the sheet and is
  counted by `scale source check` and `scale check`. Powers of ten printed as `4.95E-5` or `10^(−12)` are now read.
