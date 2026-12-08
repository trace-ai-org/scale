- **Values of a figure drawn as vector paths are read from the paths (tools and skills; no schema change).** `scale
  pages vector PDF PAGE --region x0,y0,x1,y1` calibrates a panel's axes on its tick labels and marks (linear or log)
  and returns, by series and with the legend label when it matches, the markers, bar ends, error-bar ends and curve
  points in data units, each with a standard uncertainty from the calibration. Curves keep their drawing order (a
  hysteresis loop keeps both branches), Bézier curves are evaluated rather than read at their control points, a
  sample between vertices is interpolated in page coordinates before the axis transform (right on a log axis) and
  marked as interpolated, and small values keep their significant figures. A raster panel, or one that cannot be
  calibrated on two ticks per axis, is refused with the eye-reading path. The tool never decides which series is
  which material and never writes records; the curate-corpus skill now runs it before reading a vector panel by eye.
