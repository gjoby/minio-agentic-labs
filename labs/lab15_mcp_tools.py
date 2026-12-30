"""Lab 15 -- MCP tools over MinIO memory/evidence.

Model Context Protocol (MCP) is how agents discover and call tools:
the client asks tools/list, then tools/call by name with JSON args.
This lab implements a minimal MCP server (JSON-RPC 2.0, newline-
delimited over stdio -- the standard MCP transport) with three tools
backed by the bucket, enforcing the Lab 09/10 rules INSIDE the tool:

  search_memory(query)        pattern-only, prefix fixed in code
  read_evidence(key)          evidence by pointer, capped chars
  write_finding(case, text)   writes under findings/, path escapes refused

Run it as a server:  python3 labs/lab15_mcp_tools.py --serve
(then speak JSON-RPC on stdin/stdout; an MCP client does this for you).

Honest scope: hand-rolled minimal protocol (initialize, ping,
tools/list, tools/call) with stdlib only -- no MCP SDK dependency.
It proves the tool contract + guardrails; for production use the
official SDK, which speaks this same wire format.
"""
import json, os, subprocess, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from common import BUCKET, Proof, ensure_bucket, get_text, head, list_keys, put_json, put_text

META = {
    "id": "15", "slug": "lab15", "title": "MCP tools server over MinIO",
    "file": "labs/lab15_mcp_tools.py",
    "video": "Expansion (Tools course)", "deck": "Deck Module 5 (Tools)",
    "aistor": "AIStor ships an MCP server for its own APIs. Here: a minimal MCP server whose tools are "
              "backed by the bucket, with the Lab 09-10 guardrails inside the tools.",
    "concept": "MCP is how an agent discovers and calls tools. Putting the guardrails inside the tool "
               "(fixed prefixes, capped reads, version-pinned citations) means any model, any client, gets "
               "the same limits.",
    "steps": [
        "Negotiate the protocol version on initialize and list three tools with JSON schemas.",
        "search_memory finds a note; read_evidence returns the text and the exact version it read.",
        "write_finding refuses a citation of a version that was not read in this session.",
        "Refuse a path escape and an unknown tool, each with a next step.",
        "Start the server as a real subprocess and speak newline-delimited JSON-RPC to it over stdio.",
        "If the official MCP Python SDK is installed, connect with its stdio client and call a tool.",
    ],
    "scope": "Hand-rolled stdlib server (initialize, ping, tools/list, tools/call). The subprocess and "
             "SDK steps prove the wire format with a real process; the SDK step is skipped, with a reason, "
             "when the mcp package is not installed.",
    "say": "I put the guardrails inside the MCP tools, not the prompt: the server only lets a finding cite "
           "an object version that the same session actually read.",
    "break_it": [
        "Remove the citation check in _write_finding: the invented citation is accepted.",
        "Add a fourth tool without an inputSchema: the tools/list check fails.",
    ],
    "customer": "Whatever model or agent framework you choose, the tools that touch your data enforce the "
                "same rules, because the rules live server-side, next to the data.",
}

# Protocol versions this server speaks, newest first. initialize echoes the
# client's version when it is one of these, and offers the newest otherwise
# (the MCP version negotiation rule). v1 hard-coded 2024-11-05.
PROTOCOL_VERSIONS = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"]

MEMORY_PREFIX = "lab15/memory/investigator/lifetime/"
EVIDENCE_PREFIX = "lab15/evidence/"
FINDINGS_PREFIX = "lab15/findings/"
MAX_CHARS = 2000

TOOLS = [
    {"name": "search_memory",
     "description": "Search the investigator's lifetime memory notes by keyword. "
                    "Returns matching keys only; read a note with read_evidence.",
     "inputSchema": {"type": "object", "properties": {
         "query": {"type": "string"}}, "required": ["query"]}},
    {"name": "read_evidence",
     "description": f"Read one evidence/memory object by exact key (max {MAX_CHARS} chars). "
                    "Cite the key, not the content, in findings.",
     "inputSchema": {"type": "object", "properties": {
         "key": {"type": "string"}}, "required": ["key"]}},
    {"name": "write_finding",
     "description": "Write a finding JSON for a case under the findings prefix. Optional cite: "
                    "{key, version} of an object you read with read_evidence in this session.",
     "inputSchema": {"type": "object", "properties": {
         "case": {"type": "string"}, "text": {"type": "string"},
         "cite": {"type": "object", "properties": {"key": {"type": "string"},
                                                   "version": {"type": "string"}}}},
         "required": ["case", "text"]}},
]


class McpServer:
    """Minimal MCP server; s3 client + bucket injected (moto in tests)."""

    def __init__(self, s3, bucket=BUCKET):
        self.s3, self.bucket = s3, bucket
        self.reads = set()                      # (key, version) read this session

    # -- tools (guardrails live here, not in the prompt) -----------------
    def _search_memory(self, query):
        hits = []
        for key in list_keys(self.s3, MEMORY_PREFIX, bucket=self.bucket):
            if query.lower() in get_text(self.s3, key, bucket=self.bucket).lower():
                hits.append(key)
        return {"hits": hits}

    def _read_evidence(self, key):
        if ".." in key or key.startswith("/") or not (
                key.startswith(EVIDENCE_PREFIX) or key.startswith(MEMORY_PREFIX)):
            raise ValueError(f"key outside allowed prefixes. Next step: use a "
                             f"key from search_memory under {MEMORY_PREFIX}")
        version = head(self.s3, key, bucket=self.bucket).get("VersionId")
        text = get_text(self.s3, key, bucket=self.bucket, version_id=version)
        self.reads.add((key, str(version)))
        return {"key": key, "version": version, "text": text[:MAX_CHARS],
                "truncated": len(text) > MAX_CHARS}

    def _write_finding(self, case, text, cite=None):
        if "/" in case or ".." in case:
            raise ValueError("case must be a plain id like CASE-1042")
        if cite is not None and (cite.get("key"), str(cite.get("version"))) not in self.reads:
            raise ValueError("citation refused: that key and version were not read in this session. "
                             "Next step: call read_evidence on it first, then cite the version it returns.")
        key = f"{FINDINGS_PREFIX}{case}.json"
        version = put_json(self.s3, key, {"case": case, "finding": text, "cite": cite},
                           bucket=self.bucket, metadata={"via": "mcp"})
        return {"key": key, "version": version}

    # -- JSON-RPC dispatch ------------------------------------------------
    def handle(self, msg):
        method, mid = msg.get("method"), msg.get("id")
        try:
            if method == "initialize":
                asked = (msg.get("params") or {}).get("protocolVersion")
                result = {"protocolVersion": asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
                          "capabilities": {"tools": {}},
                          "serverInfo": {"name": "minio-agentic-labs",
                                         "version": "1.0"}}
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": TOOLS}
            elif method == "tools/call":
                name = msg["params"]["name"]
                args = msg["params"].get("arguments", {})
                fn = {"search_memory": lambda: self._search_memory(args["query"]),
                      "read_evidence": lambda: self._read_evidence(args["key"]),
                      "write_finding": lambda: self._write_finding(
                          args["case"], args["text"], args.get("cite"))}.get(name)
                if fn is None:
                    raise ValueError(f"unknown tool {name!r}. Next step: tools/list")
                result = {"content": [{"type": "text",
                                       "text": json.dumps(fn())}],
                          "isError": False}
            elif method and method.startswith("notifications/"):
                return None                      # notifications get no reply
            else:
                return {"jsonrpc": "2.0", "id": mid,
                        "error": {"code": -32601, "message": f"no method {method}"}}
        except Exception as exc:                 # tool errors are results, not crashes
            result = {"content": [{"type": "text", "text": str(exc)}],
                      "isError": True}
        return {"jsonrpc": "2.0", "id": mid, "result": result}

    def serve(self, stdin=sys.stdin, stdout=sys.stdout):
        for line in stdin:
            if line.strip():
                reply = self.handle(json.loads(line))
                if reply is not None:
                    stdout.write(json.dumps(reply) + "\n")
                    stdout.flush()


def _call(server, name, args, mid=1):
    reply = server.handle({"jsonrpc": "2.0", "id": mid, "method": "tools/call",
                           "params": {"name": name, "arguments": args}})
    content = reply["result"]["content"][0]["text"]
    return reply["result"]["isError"], content


def run(s3, bucket=BUCKET):
    p = Proof("Lab 15 MCP tools")
    ensure_bucket(s3, bucket)
    put_text(s3, MEMORY_PREFIX + "retry-pattern.md",
             "duplicate-charge gateway-retry: check capture count", bucket=bucket)
    put_text(s3, EVIDENCE_PREFIX + "ev-1.txt",
             "gateway log: capture attempted twice for CASE-1042", bucket=bucket)
    server = McpServer(s3, bucket=bucket)

    init = server.handle({"jsonrpc": "2.0", "id": 0, "method": "initialize"})
    p.check("initialize handshake answers",
            init["result"]["serverInfo"]["name"] == "minio-agentic-labs")
    listed = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    names = [t["name"] for t in listed["result"]["tools"]]
    p.check("tools/list exposes 3 tools with schemas",
            names == ["search_memory", "read_evidence", "write_finding"]
            and all("inputSchema" in t for t in listed["result"]["tools"]))

    err, out = _call(server, "search_memory", {"query": "gateway-retry"})
    p.check("search_memory finds the note by keyword",
            not err and "retry-pattern.md" in out, out)
    err, out = _call(server, "read_evidence",
                     {"key": MEMORY_PREFIX + "retry-pattern.md"})
    p.check("read_evidence resolves the pointer",
            not err and "capture count" in out)
    err, out = _call(server, "read_evidence", {"key": "../secret.txt"})
    p.check("path escape refused inside the tool, next step named",
            err and "Next step" in out, out)
    err, out = _call(server, "write_finding",
                     {"case": "CASE-1042",
                      "text": "verify capture count, then refund"})
    written = json.loads(out) if not err else {}
    p.check("write_finding persists under findings prefix",
            not err and written.get("key") == FINDINGS_PREFIX + "CASE-1042.json"
            and "refund" in get_text(s3, written["key"], bucket=bucket))
    err, out = _call(server, "delete_everything", {})
    p.check("unknown tool refused with next step", err and "tools/list" in out)
    p.check("notifications get no reply",
            server.handle({"jsonrpc": "2.0",
                           "method": "notifications/initialized"}) is None)

    p.step("v3: version negotiation, version-pinned reads, citation gate")
    nego = server.handle({"jsonrpc": "2.0", "id": 9, "method": "initialize",
                          "params": {"protocolVersion": "2025-06-18"}})
    old_client = server.handle({"jsonrpc": "2.0", "id": 10, "method": "initialize",
                                "params": {"protocolVersion": "1999-01-01"}})
    p.check("initialize echoes a supported client version and offers the newest otherwise",
            nego["result"]["protocolVersion"] == "2025-06-18"
            and old_client["result"]["protocolVersion"] == PROTOCOL_VERSIONS[0])
    err, out = _call(server, "read_evidence", {"key": EVIDENCE_PREFIX + "ev-1.txt"})
    read = json.loads(out)
    p.check("read_evidence returns the exact version it read", not err and bool(read.get("version")),
            str(read.get("version"))[:12])
    err, out = _call(server, "write_finding", {"case": "CASE-1042", "text": "refund the duplicate",
                                               "cite": {"key": read["key"], "version": read["version"]}})
    p.check("a finding citing a version read this session is accepted", not err, out[:60])
    err, out = _call(server, "write_finding", {"case": "CASE-1042", "text": "invented",
                                               "cite": {"key": EVIDENCE_PREFIX + "ev-9.txt",
                                                        "version": "made-up"}})
    p.check("a finding citing a version never read is refused, next step named",
            err and "Next step" in out, out[:70])

    p.step("v3: the same server as a real subprocess over stdio")
    replies = _stdio_roundtrip(bucket)
    p.check("a subprocess server answers initialize, tools/list and tools/call over stdio",
            len(replies) == 3 and replies[1]["result"]["tools"][0]["name"] == "search_memory"
            and replies[2]["result"]["isError"] is False, f"{len(replies)} replies")

    sdk = _sdk_roundtrip(bucket)
    if sdk is None:
        p.skip("the official MCP Python SDK client lists and calls the tools",
               "pip install mcp to run this interop check")
    else:
        p.check("the official MCP Python SDK client lists and calls the tools",
                sdk["tools"] == ["search_memory", "read_evidence", "write_finding"] and sdk["hit"],
                f"negotiated {sdk['version']}")
    return p.summary()


def _server_env(bucket):
    env = dict(os.environ)
    env["LAB_BUCKET"] = bucket
    return env


def _stdio_roundtrip(bucket):
    """Spawn `lab15_mcp_tools.py --serve` and talk JSON-RPC lines to it."""
    msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize",
             "params": {"protocolVersion": PROTOCOL_VERSIONS[0]}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
             "params": {"name": "search_memory", "arguments": {"query": "gateway-retry"}}}]
    proc = subprocess.run([sys.executable, os.path.abspath(__file__), "--serve"],
                          input="\n".join(json.dumps(m) for m in msgs) + "\n",
                          capture_output=True, text=True, timeout=60, env=_server_env(bucket))
    return [json.loads(l) for l in proc.stdout.splitlines() if l.strip()]


def _sdk_roundtrip(bucket):
    """Interop with the official MCP Python SDK, if installed. None if not."""
    try:
        import anyio
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
    except ImportError:
        return None

    async def go():
        params = StdioServerParameters(command=sys.executable,
                                       args=[os.path.abspath(__file__), "--serve"],
                                       env=_server_env(bucket))
        async with stdio_client(params) as (r, w):
            async with ClientSession(r, w) as session:
                init = await session.initialize()
                tools = await session.list_tools()
                res = await session.call_tool("search_memory", {"query": "gateway-retry"})
                text = res.content[0].text if res.content else ""
                return {"version": getattr(init, "protocol_version", None) or getattr(init, "protocolVersion", "?"),
                        "tools": [t.name for t in tools.tools],
                        "hit": "retry-pattern.md" in text}
    try:
        return anyio.run(go)
    except Exception as exc:                       # report, never hide
        return {"version": f"error: {type(exc).__name__}: {exc}", "tools": [], "hit": False}


if __name__ == "__main__":
    from common import client_from_env
    if "--serve" in sys.argv:
        b = os.environ.get("LAB_BUCKET", BUCKET)
        ensure_bucket(client_from_env(), b)
        McpServer(client_from_env(), bucket=b).serve()
    else:
        from common import standalone
        standalone(run)
