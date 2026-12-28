"""The fact record (:mod:`scale.factrecord`) made step by step, by a caller that asks the model itself.

A web page runs SCALE in a worker that has no network, no threads and never holds the reader's key. So nothing here
calls a model: :meth:`Steps.step` returns the calls that are due, the caller makes them (several at a time) and hands
the answers in, until the record is there::

    steps = Steps(folder)
    due = steps.step()
    while "ask" in due:
        due = steps.step({q["id"]: answer(q) for q in due["ask"]})     # {"text", "usage"} or {"error"}
    due["record"]

The recorder itself is not written twice. Each step runs it from its start on the answers so far: a call already
answered returns at once, and the first ones that are not stop the run and are what is due. Its code between two calls
depends on nothing but the answers, so the record is the one ``python -m scale.factrecord run`` makes from the same
answers.

Only the text and the tables are read; a table whose cells the code cannot find is first transcribed from the page's
image, as the command does with a figure model. The figures, and the pages without a text layer (:func:`start` has no OCR), are
listed as not read, and the record is then not marked complete.
"""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

from . import curate, sourcetext
from .factrecord import Recorder, read_tables
from .util import ScaleError


class Due(BaseException):
    """Stops a run at calls not yet answered. No ``Exception``: the recorder notes those as failed calls and goes on."""

    def __init__(self, calls: list[dict]):
        super().__init__(f"{len(calls)} calls due")
        self.calls = calls


class _Replayed(Recorder):
    """A recorder that takes the parts of a many-part step one after the other, and gathers all that are due."""

    def many(self, jobs: list) -> list[str]:
        got, due = [], []
        for j in jobs:
            try:
                got.append(self.ask(*j))
            except Due as d:
                due += d.calls
        if due:
            raise Due(due)
        return got

    def ask(self, label: str, *rest, **more) -> str:
        try:
            return super().ask(label, *rest, **more)
        except Due as d:
            raise Due([{**c, "label": label} for c in d.calls]) from None


class Steps:
    """One source's record, a step at a time (module docstring). ``folder``: a curation folder (``scale source start``)."""

    unread: tuple = ()                                   # the pages without a text layer, as the page texts number them

    def __init__(self, folder: Path, **settings):
        self.answers: dict[str, dict] = {}
        self.tries: dict[str, int] = {}
        self.folder, self.settings, self.recorder = Path(folder), settings, None
        self.looked: list[dict] = []                     # the calls that read a table's image, and those that failed
        self.unseen: list[str] = []

    def _model(self, role: str):
        def call(messages: list[dict]) -> str:
            system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
            user, image = "\n\n".join(m["content"] for m in messages if m["role"] != "system" and isinstance(m["content"], str)), ""
            for part in (c for m in messages if not isinstance(m["content"], str) for c in m["content"]):
                if part["type"] == "text":
                    user += part["text"]
                else:
                    image = part["source"]["data"]
            key = hashlib.sha256(json.dumps([role, system, user, image]).encode("utf-8")).hexdigest()[:24]
            n = self.tries[key] = self.tries.get(key, 0) + 1     # the same call again in one run is another try of it
            a = self.answers.get(f"{key}-{n}")
            if a is None:
                raise Due([{"id": f"{key}-{n}", "role": role, "system": system, "user": user, **({"image": image} if image else {})}])
            call.last.usage = a.get("usage")
            if a.get("error"):
                raise RuntimeError(a["error"])
            if not (a.get("text") or "").strip():
                raise RuntimeError("the model gave no text")
            return a["text"]
        call.last = SimpleNamespace(usage=None)
        return call

    def _tables(self) -> None:
        """The tables only the page's image gives (``factrecord.read_tables``), all asked for in one step."""
        listed = self.folder / "work" / "doc_map.json"
        if not listed.is_file():
            return
        was, ask, due = listed.read_text(encoding="utf-8"), self._model("look"), []
        self.looked, self.unseen = [], []

        def look(messages: list[dict]) -> str:
            try:
                return ask(messages)
            except Due as d:
                due.extend({**c, "label": "tables"} for c in d.calls)
            except RuntimeError as e:                    # listed as not read, as the command does
                self.unseen.append(f"tables: {e}")
            finally:
                self.looked.append({"label": "tables", "seconds": 0.0, **(ask.last.usage or {})})
            return ""
        read_tables(self.folder, look)
        if due:                                          # nothing of a pass without its answers is kept
            listed.write_text(was, encoding="utf-8")
            raise Due(due)

    def step(self, answers: dict | None = None) -> dict:
        """``{"ask": [{"id", "label", "role", "system", "user"}]}``, or ``{"record": ...}`` when nothing is due. An
        answer is ``{"text", "usage"}`` or ``{"error"}``. ``role``: ``write``, ``check`` (another model does better), or
        ``look``, whose call has an ``image`` too (a PNG in base64)."""
        self.answers.update(answers or {})
        self.tries.clear()
        try:
            if self.recorder is None:
                self._tables()
                self.recorder = _Replayed(self.folder, self._model("write"), self._model("check"), figures=False, **self.settings)
            run = copy.copy(self.recorder)
            run.calls, run.failed, run.pictures, run.parts = list(self.looked), list(self.unseen), [], []
            rec = run.run()
        except Due as d:
            return {"ask": d.calls}
        if self.unread:
            rec["not_captured"]["pages_without_text"] = list(self.unread)
            rec["complete"] = False
        return {"record": rec}


def start(folder: Path, pdf: Path, doi: str | None = None, crossref: str | None = None, version: str | None = None) -> Steps:
    """A curation folder made from ``pdf`` without a network, and its steps. ``crossref``: Crossref's answer for the
    DOI, as the caller got it; without it the title stays the file's name."""
    def get(url, headers=None):
        if crossref and "api.crossref.org" in url:
            return crossref.encode("utf-8")
        raise ScaleError("no network here")
    curate.start(folder, pdf=pdf, doi=doi or None, version=version or None, get=get, lookup_optional=True, ocr="never")
    pages = sourcetext.extract_pages(pdf, ocr="never")["pages"]
    unread = tuple(p["page"] for p in pages if len(p["text"].strip()) < sourcetext.MIN_CHARS)
    if len(unread) == len(pages):
        raise ScaleError("the PDF has no text layer to read (a scan?): its facts need text, which OCR would give")
    steps = Steps(folder)
    steps.unread = unread
    return steps
