"""A document read with little memory (scale.util.load_json, the digest and the evidence index built a piece at a
time) gives exactly what the whole-text reading gave: the same document, the same digest, the same index and the same
query results, byte for byte, on the public graphs, the examples and the competency questions; and a document SCALE
cannot hold is said so (ScaleToolkit.prepare), never kept half-read."""

import hashlib
import json
from pathlib import Path

import pytest
import yaml

from conftest import REPO
from scale import graphparts, passages, util
from scale.api import ScaleToolkit
from scale.passages import graph_sha256
from scale.util import load_doc, load_json

EXAMPLES = sorted((REPO / "domain/examples").rglob("*.json"))
GRAPHS = [REPO / "graphs/methanol-synthesis-pre1966", REPO / "graphs/catal-commons"]


def whole(path):
    """The reading load_json replaces: the file's whole text, then json.loads."""
    return json.loads(Path(path).read_text(encoding="utf-8"))


def same(a, b):
    """Equal values in the same order (key order included), the floats and strings as they were parsed."""
    return json.dumps(a, ensure_ascii=False) == json.dumps(b, ensure_ascii=False) and a == b


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    """The public graphs kept as parts, each built into one document file."""
    out = tmp_path_factory.mktemp("graphs")
    paths = []
    for g in GRAPHS:
        p = out / f"{g.name}.json"
        p.write_text(json.dumps(graphparts.build_folder(g), ensure_ascii=False, indent=1), encoding="utf-8")
        paths.append(p)
    return paths


def test_a_document_read_a_piece_at_a_time_is_the_document_json_loads_reads(built):
    assert EXAMPLES and len(built) == 2
    for p in [*EXAMPLES, *built]:
        want = whole(p)
        for chunk in (7, 4096, util.LEAN_CHUNK):          # pieces that cut keys, strings, numbers and characters
            got = util._load_json_lean(p, chunk)          # the lean reader itself, not its fallback
            assert same(got, want), (p, chunk)
        assert same(load_json(p), want) and same(load_doc(p), want)


def test_recurring_keys_and_short_strings_are_kept_once(built):
    doc = load_json(built[0])
    nodes, links = doc["nodes"], doc["links"]
    key = lambda d, k: next(x for x in d if x == k)
    assert all(key(n, "props") is key(nodes[0], "props") for n in nodes)
    ids = {n["id"]: n["id"] for n in nodes}
    shared = [e for e in links if e["source"] in ids]
    assert shared and all(e["source"] is ids[e["source"]] for e in shared)     # a link's end is its node's own id
    labels = {}
    assert all(labels.setdefault(n["label"], n["label"]) is n["label"] for n in nodes)


@pytest.mark.parametrize("text", [
    '{"a": 1, "b": [1, 2, 3], "c": {"d": [{"e": "f"}]}}',
    '{"nodes": [], "links": [], "graph": {}}',
    '{}', ' \r\n\t{ "a" : [ ] , "b" : [ { } ] } \r\n ',
    '{"n": [123456789012345678901234567890, 1.5e-300, -0.0, 1E+2, 12345.678901234567]}',
    '{"x": "a\\u00e9\\ud83d\\ude00\\n\\"q\\"", "y": "é😀𝛼 – β", "z": [true, false, null]}',
    '{"dup": 1, "k": {"a": 1, "a": 2}, "dup": [2]}',
    '{"deep": ' + "[" * 3000 + "]" * 3000 + "}",
    '{"a": 1}\n', '{"nodes": ["one", "two", "' + "x" * 200 + '"]}',
])
@pytest.mark.parametrize("chunk", [1, 3, 64])
def test_a_document_of_any_shape_is_read_as_json_loads_reads_it(tmp_path, text, chunk):
    p = tmp_path / "d.json"
    p.write_bytes(text.encode("utf-8"))
    assert same(load_json(p, chunk), json.loads(text))


@pytest.mark.parametrize("raw", [
    b'[1, 2, 3]', b'"text"', b'12', b'{"a": 1', b'{"a": 1} x', b'{"a": [1, 2,]}', b'\xef\xbb\xbf{"a": 1}',
    b'{"a": "\xff"}', b'{"a": NaN, "b": Infinity}', b'', b'{"a": [1 2]}', b'{"a": 1}{"b": 2}',
])
def test_a_file_the_lean_reader_does_not_take_is_read_or_refused_as_json_loads_does(tmp_path, raw):
    """Not an object, not valid JSON, a byte-order mark, invalid UTF-8: the same value, or the same error."""
    p = tmp_path / "d.json"
    p.write_bytes(raw)

    def read(f):
        try:
            return ("value", json.dumps(f(), ensure_ascii=False))     # NaN is not equal to itself: compared as text
        except ValueError as exc:
            return ("error", type(exc), str(exc))
    assert read(lambda: load_json(p, 2)) == read(lambda: json.loads(p.read_text(encoding="utf-8")))


def test_the_digest_is_the_digest_of_the_whole_text(built):
    for p in [*EXAMPLES[:20], *built]:
        doc = load_json(p)
        assert graph_sha256(doc) == hashlib.sha256(json.dumps(doc, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    for doc in ({}, {"nodes": []}, {"b": "é", "a": [{"z": 1, "a": [1.5, None]}] * 700, "c": {"x": [1]}}, [1, {"a": 2}],
                {"nodes": list(range(513))}):
        assert graph_sha256(doc) == hashlib.sha256(json.dumps(doc, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def test_the_evidence_index_built_a_block_at_a_time_is_the_whole_index(built, monkeypatch):
    np = pytest.importorskip("numpy")
    items = passages.evidence_items(load_json(built[0]))
    assert len(items) > 1000
    emb = passages.get_embedder()
    want_vec = passages.quantize(emb.encode([i["text"] for i in items]))      # the whole matrix at once
    monkeypatch.setattr(passages, "BUILD_BLOCK", 333)
    ix = passages.Index.build(items, graph_sha256="g")
    assert ix.vectors.dtype == want_vec.dtype and np.array_equal(ix.vectors, want_vec)
    norms = np.linalg.norm(want_vec.astype(np.float64), axis=1)
    norms[norms == 0] = 1.0
    assert np.array_equal(ix.norms, norms)
    # the BM25 postings, as the lists of Python integers they were made from before
    first, words, rows, counts = {}, [], [], []
    for i, it in enumerate(items):
        for w, f in __import__("collections").Counter(passages.tokens(it["text"], ix.formulas)).items():
            words.append(first.setdefault(w, len(first)))
            rows.append(i)
            counts.append(f)
    vocab = sorted(first)
    remap = np.empty(len(first), dtype=np.int64)
    for k, w in enumerate(vocab):
        remap[first[w]] = k
    term = remap[np.asarray(words, dtype=np.int64)]
    order = np.lexsort((np.asarray(rows, dtype=np.int32), term))
    assert ix.vocab == vocab
    assert np.array_equal(ix.post_item, np.asarray(rows, dtype=np.int32)[order])
    assert np.array_equal(ix.post_count, np.asarray(counts, dtype=np.int32)[order])
    # and a search reads the same scores, whatever the cosine's blocks
    monkeypatch.setattr(passages, "CACHE_BYTES", 0)
    monkeypatch.setattr(passages, "BLOCK", 100)
    blocked = ix.cosine("copper zinc oxide catalyst methanol")
    ix2 = passages.Index.build(items, graph_sha256="g")
    monkeypatch.setattr(passages, "CACHE_BYTES", 2 << 30)
    assert np.array_equal(blocked, ix2.cosine("copper zinc oxide catalyst methanol"))


def _plans():
    """Every plan the repository runs on public documents: the competency questions' (and their variants') on their
    documents, and the methanol graph's worked queries on both public graphs."""
    out = []
    for q in sorted((REPO / "domain/competency").glob("*.yaml")):
        m = yaml.safe_load(q.read_text()) or {}
        docs = [REPO / "domain" / d for d in m.get("documents") or []]
        for plan in [m.get("plan"), *[v.get("plan") for v in m.get("variants") or [] if isinstance(v, dict)]]:
            if plan:
                out += [(q.stem, d, plan) for d in docs]
    for q in sorted((REPO / "graphs/methanol-synthesis-pre1966/queries").glob("*.yaml")):
        out += [(q.stem, g, yaml.safe_load(q.read_text())) for g in GRAPHS]
    return out


def test_every_query_result_is_byte_identical_to_the_whole_text_readings(built, tmp_path, monkeypatch):
    plans = _plans()
    assert len(plans) > 40
    where = {g: b for g, b in zip(GRAPHS, built)}
    for d in {d for _, d, _ in plans if d not in where}:
        where[d] = tmp_path / "docs" / d.relative_to(REPO)
        where[d].parent.mkdir(parents=True, exist_ok=True)
        where[d].write_bytes(d.read_bytes())

    def run():
        kit = ScaleToolkit(workspace=tmp_path)
        return [json.dumps(kit.call("query", {"plan": plan, "path": str(where[d])}), ensure_ascii=False, default=str)
                for _, d, plan in plans]

    lean = run()
    monkeypatch.setattr(util, "load_json", lambda path, chunk=0: whole(path))        # the reading before
    monkeypatch.setattr(passages, "graph_sha256", lambda doc: hashlib.sha256(
        json.dumps(doc, sort_keys=True, ensure_ascii=False).encode()).hexdigest())
    before = run()
    assert sum('"rows": [{' in r for r in lean) > 20          # most plans return rows
    for (name, d, _), a, b in zip(plans, lean, before):
        assert a == b, (name, d)


def test_prepare_reads_and_queries_a_document_once_or_says_why_it_cannot(built, tmp_path, monkeypatch):
    kit = ScaleToolkit(workspace=built[0].parent)
    got = kit.prepare(built[0].name)
    doc = whole(built[0])
    assert got == {"nodes": len(doc["nodes"]), "links": len(doc["links"]),
                   "schema_version": doc["graph"]["schema_version"]}
    hit = kit._loaded[str(built[0].resolve())]
    assert hit["graphs"]                                  # its query Graph is built: the first question does not pay
    # a document SCALE runs out of memory reading is said so, and nothing of it is kept
    kit2 = ScaleToolkit(workspace=built[0].parent)

    def short(path):
        raise MemoryError
    monkeypatch.setattr(util, "load_json", short)
    assert kit2.prepare(built[1].name) == {"error": "the document is too large for the memory SCALE has here", "reason": "memory"}
    assert str(built[1].resolve()) not in kit2._loaded
    monkeypatch.undo()
    bad = tmp_path / "bad.json"
    bad.write_text('{"nodes": 3}')
    r = ScaleToolkit(workspace=tmp_path).prepare("bad.json")
    assert r["reason"] == "unreadable" and "not a scale-catal document" in r["error"]
    (tmp_path / "broken.json").write_text('{"nodes": [')
    assert ScaleToolkit(workspace=tmp_path).prepare("broken.json")["reason"] == "unreadable"
