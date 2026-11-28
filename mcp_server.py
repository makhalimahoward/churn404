"""Churn404 MCP server (stdio). Exposes the same read-only tools as the dashboard's AI panel,
so Claude Desktop or any MCP client can query the scored queue, the workings and the model.
Standard library only.

Claude Desktop config (claude_desktop_config.json):
  {"mcpServers": {"churn404": {"command": "python3",
     "args": ["/full/path/to/churn404/mcp_server.py", "--out", "/full/path/to/churn404/output"]}}}
"""
import argparse, json, sys
from pathlib import Path
import agent_tools

ap = argparse.ArgumentParser()
ap.add_argument("--out", default=str(Path(__file__).resolve().parent / "output"))
args = ap.parse_args()
T = agent_tools.load(args.out)
TOOLS = [{"name": t["name"], "description": t["description"], "inputSchema": t["input_schema"]}
         for t in agent_tools.TOOL_SCHEMAS]


def reply(i, result=None, error=None):
    m = {"jsonrpc": "2.0", "id": i}
    m["error" if error else "result"] = error or result
    sys.stdout.write(json.dumps(m) + "\n")
    sys.stdout.flush()


for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    try:
        msg = json.loads(line)
    except ValueError:
        continue
    i, method, p = msg.get("id"), msg.get("method"), msg.get("params") or {}
    if i is None:          # notifications need no reply
        continue
    if method == "initialize":
        reply(i, {"protocolVersion": p.get("protocolVersion", "2024-11-05"),
                  "capabilities": {"tools": {}}, "serverInfo": {"name": "churn404", "version": "1.0"}})
    elif method == "tools/list":
        reply(i, {"tools": TOOLS})
    elif method == "tools/call":
        ctx = {"charts": []}
        try:
            out = T.run(p.get("name"), p.get("arguments"), ctx)
            if ctx["charts"]:
                out = {**out, "chart_spec": ctx["charts"]}
            reply(i, {"content": [{"type": "text", "text": json.dumps(out)}]})
        except Exception as e:
            reply(i, {"content": [{"type": "text", "text": str(e)}], "isError": True})
    elif method == "ping":
        reply(i, {})
    else:
        reply(i, error={"code": -32601, "message": f"Method not found: {method}"})
