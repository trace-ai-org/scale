- **Figures of several panels read panel by panel (tools; no schema change).** An image the drawing gives no values for is
  cut into its panels (`tools/panels.py`, needs numpy), and each is read enlarged, beside the whole figure for its legend,
  instead of all at once. The reader also gives each axis's printed numbers and each series' colour, so that a single
  reading is measured on the image where its marks can be found (`tools/digitize.py`). Each panel is a call of its own.
- **A drawn panel is traced only from three tick labels or more on each axis (tools).** With two, a label of another
  panel could pass for a tick and put every value on a wrong scale; such a panel is now read by eye.
- **Plotted series kept apart (tools).** An inset or a second plot in a panel has a name of its own (`fig1a2`), two
  series given one number stay two, and two readings are compared on their own panel's scale. A `#` inside a name no
  longer cuts the line, and a line of a reading that cannot be used is listed in the summary.
