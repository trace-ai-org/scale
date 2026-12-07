"""Streaming client for an OpenAI-compatible chat endpoint with a usage ledger.

Every call appends one row to LEDGER (if set): model, label, seconds, prompt/completion/reasoning/cached tokens.
"""
import json
import os
import re
import threading
import urllib.error
import time
import urllib.request
from pathlib import Path

API = None        # <base url>/chat/completions, set by configure()
_KEY = None
LEDGER = None
_lock = threading.Lock()
# an endpoint key allows a limited number of concurrent sessions, often shared with other work: cap this process
_slots = threading.BoundedSemaphore(7)

CURATOR = None     # the model ids, set by configure()
CHECKER = None


def configure(base_url, key, slots, curator, checker):
    global API, _KEY, _slots, CURATOR, CHECKER
    API = base_url.rstrip("/") + "/chat/completions"
    _KEY, CURATOR, CHECKER = key, curator, checker
    _slots = threading.BoundedSemaphore(max(1, int(slots)))


def api_key(env=None, name="llm_api_key"):
    """The endpoint's key: its environment variable, else its line in ~/.scale/sources/keys.txt (as curate_run.py's
    reader); never printed."""
    if env and os.environ.get(env):
        return os.environ[env]
    home = os.environ.get("SCALE_SOURCES_HOME") or os.environ.get("PAPER_ACQ_HOME")
    new, old = Path.home() / ".scale" / "sources", Path.home() / ".paper-acquisition"
    f = (Path(home) if home else old if old.is_dir() and not new.exists() else new) / "keys.txt"
    for line in (f.read_text().splitlines() if f.is_file() else []):
        k, sep, v = line.partition(":") if ":" in line else line.partition("=")
        if sep and k.strip() == name and v.strip():
            return v.strip()
    return None


def extra_for(model, effort="low"):
    """Chat-template switches (vLLM `chat_template_kwargs`; an endpoint that does not know them ignores them): the
    curator's reasoning effort, or no reasoning at all; the checker answers without reasoning."""
    if model == CURATOR:
        if effort in ("off", "none", "minimal"):
            # an endpoint may ignore enable_thinking and reason without limit at every effort but "low": "low" is
            # the floor
            effort = "low"
        return {"chat_template_kwargs": {"reasoning_effort": effort}}
    if model == CHECKER:
        return {"chat_template_kwargs": {"thinking": False}}
    return {}


def _draft_done(text: str) -> int:
    """A reasoning model sometimes writes its complete answer, then a self-critique ending in a literal '</think>' and the whole
    answer again. Returns the end of the first answer (its closing fence) once that pattern is visible, else 0."""
    i = text.find("</think>")
    if i < 0:
        return 0
    blocks = list(re.finditer(r"```(?:python|py)\s*\n(.*?)```", text[:i], re.S))
    if not blocks or max(b.group(1).count("\n") for b in blocks) < 30:
        return 0
    # only a full re-write (its first lines repeat the first answer's), never a patch block, is stopped
    m = re.search(r"```(?:python|py)\s*\n", text[i:])
    if not m:
        return 0
    new = [l.strip() for l in text[i + m.end():].split("\n")[:-1] if l.strip()][:3]
    old = [l.strip() for b in blocks for l in b.group(1).split("\n") if l.strip()]
    if len(new) < 3 or new != old[:3]:
        return 0
    return blocks[-1].end()


def _measure(model, messages, text, label):
    """Exact token counts for a stream stopped early (no usage chunk): the prompt alone, and the prompt plus the
    generated text as an assistant turn, each with max_tokens=1. Both calls go in the ledger as their own rows."""
    _, a = call(model, messages, label=label + "_count_prompt", max_tokens=1, effort="off" if model == CURATOR else "low")
    _, b = call(model, messages + [{"role": "user", "content": text}], label=label + "_count_text", max_tokens=1,
                effort="off" if model == CURATOR else "low")
    # + 25: the turn's fixed tokens (think markers, end token), rounded up so the count is never under
    return a, max(0, b["prompt_tokens"] - a["prompt_tokens"]) + 25


READ_TIMEOUT = float(os.environ.get("ENGINE_READ_TIMEOUT", 150))   # seconds without a byte from the stream: retry


def call(model, messages, label="", max_tokens=16000, effort="low", temperature=0, draft_guard=False):
    """messages: list of {role, content}; or (system, user) tuple. Returns (text, usage-row).
    draft_guard: stop the stream when the model starts re-writing a complete answer (see _draft_done)."""
    if isinstance(messages, tuple):
        messages = [{"role": "system", "content": messages[0]}, {"role": "user", "content": messages[1]}]
    body = {"model": model, "messages": messages, "max_tokens": max_tokens, "temperature": temperature,
            "stream": True, "stream_options": {"include_usage": True}}
    body.update(extra_for(model, effort))
    data = json.dumps(body).encode()
    hdr = {"Authorization": "Bearer " + _KEY, "Content-Type": "application/json"}
    t0 = time.time()
    err = None
    for attempt in range(6):
        try:
            content, usage, finish, first, reasoning, cut = [], {}, None, None, [], 0
            think_seen = False
            with _slots, urllib.request.urlopen(urllib.request.Request(API, data=data, headers=hdr), timeout=READ_TIMEOUT) as resp:
                for raw in resp:
                    line = raw.decode("utf-8", "ignore").strip()
                    if not line.startswith("data:"):
                        continue
                    chunk = line[5:].strip()
                    if chunk == "[DONE]":
                        break
                    d = json.loads(chunk)
                    if d.get("usage"):
                        usage = d["usage"]
                    for ch in d.get("choices") or []:
                        delta = ch.get("delta") or {}
                        if first is None and (delta.get("content") or delta.get("reasoning_content") or delta.get("reasoning")):
                            first = time.time()
                        if delta.get("reasoning_content") or delta.get("reasoning"):
                            reasoning.append(delta.get("reasoning_content") or delta.get("reasoning"))
                        if delta.get("content"):
                            content.append(delta["content"])
                            # check at '</think>' and, once it was seen, at every new line: the re-written answer's
                            # opening lines arrive after the marker, in chunks that need not hold a '>'
                            if draft_guard and (">" in delta["content"] or think_seen and "\n" in delta["content"]):
                                joined = "".join(content)
                                think_seen = think_seen or "</think>" in joined
                                cut = _draft_done(joined) if think_seen else 0
                        if ch.get("finish_reason"):
                            finish = ch["finish_reason"]
                    if cut:
                        break
            if not cut and finish is None and not content:   # the stream closed with nothing (a dropped connection)
                raise ConnectionError(f"{model} {label}: stream ended without content or finish_reason")
            err = None
            break
        except Exception as e:  # noqa: BLE001
            err = e
            busy = isinstance(e, urllib.error.HTTPError) and e.code == 429
            time.sleep((15 if busy else 5) * (attempt + 1))
    if err:
        raise err
    text = "".join(content)
    if cut:                                    # stopped early: count the tokens exactly with two 1-token calls
        gen = "".join(reasoning) + text
        a, ntok = _measure(model, messages, gen, label)
        usage = {"prompt_tokens": a["prompt_tokens"], "prompt_tokens_details": {"cached_tokens": a["cached_tokens"]},
                 "completion_tokens": ntok, "completion_tokens_details": {"reasoning_tokens": 0}}
        finish, text = "draft_stop", text[:cut]
    ptd = usage.get("prompt_tokens_details") or {}
    row = {"model": model, "label": label, "seconds": round(time.time() - t0, 1),
           "ttft": round((first or time.time()) - t0, 1),
           "prompt_tokens": usage.get("prompt_tokens", 0),
           "cached_tokens": ptd.get("cached_tokens", 0) or 0,
           "completion_tokens": usage.get("completion_tokens", 0),
           "reasoning_tokens": (usage.get("completion_tokens_details") or {}).get("reasoning_tokens", 0),
           "finish": finish, "at": round(t0, 1)}
    if LEDGER:
        with _lock, open(LEDGER, "a") as f:
            f.write(json.dumps(row) + "\n")
    return text, row
