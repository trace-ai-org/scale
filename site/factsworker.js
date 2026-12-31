// The fact record's worker: SCALE's own recorder (scale.factsteps) in Pyodide, on a PDF that stays in this browser. It
// has a worker of its own because it needs PyMuPDF (page texts and tables as the command line reads them), which only
// newer Pyodide releases carry, and is loaded only when facts are made. PyMuPDF is under the GNU AGPL: index.html names
// the version this Pyodide carries, its licence and its source (NOTICE); change both together. It asks no model and is given no key: a step
// returns the calls that are due and the page makes them (facts.js).
// {id, op: "start", bytes, doi, crossref, version} reads the PDF and returns the first calls; {id, op: "step", answers}
// takes their answers and returns the next, {ask: [...]}, or {record}.
const PYODIDE = "https://cdn.jsdelivr.net/pyodide/v0.29.0/full/";
importScripts(PYODIDE + "pyodide.js");

let steps = null;
const ready = (async () => {
  const py = await loadPyodide({ indexURL: PYODIDE });
  await py.loadPackage(["pyyaml", "jsonschema", "numpy", "sqlite3", "pymupdf"]);
  const zip = await fetch("py/scale-py.zip");
  if (!zip.ok) throw new Error(`py/scale-py.zip: HTTP ${zip.status}`);
  py.unpackArchive(await zip.arrayBuffer(), "zip", { extractDir: py.runPython("import site; site.getsitepackages()[0]") });
  py.runPython(`
import json, shutil
from pathlib import Path
from scale import factsteps

_steps = None

def facts_start(args_json):
    global _steps
    a = json.loads(args_json)
    shutil.rmtree("/facts/source", ignore_errors=True)
    _steps = factsteps.start(Path("/facts/source"), Path("/facts") / a["name"], a.get("doi"), a.get("crossref"), a.get("version"))
    return json.dumps(_steps.step(), default=str)

def facts_step(answers_json):
    return json.dumps(_steps.step(json.loads(answers_json)), default=str)
`);
  py.FS.mkdirTree("/facts");
  steps = { start: py.globals.get("facts_start"), step: py.globals.get("facts_step") };
  return py;
})();
ready.catch(() => { /* said to the first request */ });

onmessage = async (e) => {
  const { id, op } = e.data;
  try {
    const py = await ready;
    if (op === "start") {
      const { name, doi, crossref, version } = e.data;
      py.FS.writeFile(`/facts/${name}`, e.data.bytes);
      postMessage({ id, ok: true, result: JSON.parse(steps.start(JSON.stringify({ name, doi, crossref, version }))) });
    } else if (op === "step") {
      postMessage({ id, ok: true, result: JSON.parse(steps.step(JSON.stringify(e.data.answers))) });
    } else throw new Error(`unknown op ${op}`);
  } catch (err) {
    const last = String((err && err.message) || err).trim().split("\n").pop();
    postMessage({ id, ok: false, error: last.replace(/^(scale\.util\.)?ScaleError: /, "").slice(0, 1000) });
  }
};
