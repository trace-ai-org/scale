"""Where the engine finds its tools: this checkout, the Python running it, the scale command and tesseract.

Every path comes from here; nothing is tied to one machine. The scale command is `$SCALE_CMD` (as curate_run.py's
`--scale`), default `scale`; tesseract is `$SCALE_TESSERACT`, else the `tesseract` on PATH, else none (the raster
measurement then keeps the page-image reader's values).
"""
import os
import shlex
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = Path(os.environ.get("SCALE_REPO") or HERE.parents[3])   # <checkout>/skills/curate-corpus/scripts/engine -> <checkout>
PY = sys.executable


def scale_cmd() -> list:
    return shlex.split(os.environ.get("SCALE_CMD") or "scale")


def tesseract():
    return os.environ.get("SCALE_TESSERACT") or shutil.which("tesseract")


def import_scale_tools():
    """SCALE's own modules (package `scale`, source folder `tools`): the installed package, else this checkout's."""
    try:
        import scale.curate  # noqa: F401
        return "scale"
    except ImportError:
        if str(REPO) not in sys.path:
            sys.path.insert(0, str(REPO))
        return "tools"
