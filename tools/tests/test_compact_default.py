"""The agent path answers a query in the compact (model) view by default (issue #186): through the MCP server, with no
view named, a 58-row query on the methanol example returns far fewer characters than the full result; the full view
stays available by naming it; the expanded compact result equals the full answer (rows, evidence links, exclusions,
qualifications). Characters are measured, not tokens. Fixture: tools/tests/fixtures/repeated-evidence/query.json."""

import json

from conftest import REPO
from scale import graphparts, modelview
from scale.api import ScaleToolkit
from scale.mcp_server import MCPServer
from scale.util import write_canonical

PLAN = json.loads((REPO / "tools" / "tests" / "fixtures" / "repeated-evidence" / "query.json").read_text())
METHANOL = REPO / "graphs" / "methanol-synthesis-pre1966"


def chars(x) -> int:
    return len(json.dumps(x, separators=(",", ":"), ensure_ascii=False))


def mcp_call(server, name, arguments):
    r = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                       "params": {"name": name, "arguments": arguments}})
    assert not r["result"]["isError"], r
    return r["result"]["structuredContent"]


def setup(tmp_path):
    graph = tmp_path / "methanol.json"
    write_canonical(graph, graphparts.build_folder(METHANOL))
    return {"path": str(graph), "plan": PLAN}


def test_mcp_default_is_compact_and_expands_to_the_full_answer(tmp_path):
    args = setup(tmp_path)
    server = MCPServer(ScaleToolkit(workspace=tmp_path, repo=REPO, compact=True))
    default = mcp_call(server, "scale_query", args)
    full = mcp_call(server, "scale_query", {**args, "view": "full"})
    assert default["view"]["name"] == "model"                       # no view named: compact
    assert full["row_count"] == 58 and "view" not in full             # full stays available
    big = mcp_call(server, "scale_query", {**args, "page_size": 500, "page_chars": 10**8})
    assert modelview.expand(big) == full                              # rows, evidence links, exclusions, qualifications
    assert chars(big) < 0.5 * chars(full)                             # measured on characters (baseline: 59% fewer)


def test_python_toolkit_and_explicit_view_keep_the_full_result(tmp_path):
    args = setup(tmp_path)
    tk = ScaleToolkit(workspace=tmp_path, repo=REPO)
    assert "view" not in tk.call("query", args)                       # the Python default is unchanged
    compact = ScaleToolkit(workspace=tmp_path, repo=REPO, compact=True)
    assert "view" not in compact.call("query", {**args, "view": "full"})
    assert compact.call("query", args)["view"]["name"] == "model"


def test_a_call_across_graphs_is_not_made_compact(tmp_path):
    args = setup(tmp_path)
    compact = ScaleToolkit(workspace=tmp_path, repo=REPO, compact=True)
    r = compact.call("query", {"plan": PLAN, "graphs": [{"alias": "m", "path": args["path"]}]})
    assert "error" not in r and "view" not in r
