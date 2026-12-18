- **Open a graph or bundle reopens a private graph's download (explorer; no schema change).** A zip from a private
  graph's card Download has no bundle.json, so the button failed with "no bundle.json: this zip is not a
  knowledge-graph bundle". It now hands the zip to Add a source, which reopens it as the private graph it was (its
  Contribute included), and says to drop such a zip on Add a source next time. The card's Download says what its zip
  holds and that the canvas's Download menu gives the graph alone as JSON.
