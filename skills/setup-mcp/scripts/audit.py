#!/usr/bin/env python3
"""Audit the tools of a running MCP server against the limits in SKILL.md.

Usage: MCP_TOKEN=... python3 audit.py https://app.example.com/mcp

It only lists tools, it never calls one. Exits 1 when a limit is broken.
"""
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

HINTS = ("readOnlyHint", "destructiveHint", "openWorldHint")
PROTOCOL = "2025-06-18"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect would send the token to another address."""

    def redirect_request(self, *args):
        return None


class Server:
    def __init__(self, url, token):
        self.url = url
        self.opener = urllib.request.build_opener(NoRedirect)
        self.headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "User-Agent": "setup-mcp-audit/1.0",  # firewalls block urllib's default
        }
        if token:
            self.headers["Authorization"] = f"Bearer {token}"

    def post(self, message):
        body = json.dumps({"jsonrpc": "2.0", **message}).encode()
        request = urllib.request.Request(self.url, body, self.headers)
        return self.opener.open(request, timeout=30)

    def call(self, method, params):
        with self.post({"id": 1, "method": method, "params": params}) as response:
            session = response.headers.get("Mcp-Session-Id")
            if session:
                self.headers["Mcp-Session-Id"] = session
            if response.headers.get_content_type() == "text/event-stream":
                reply = read_event(response)
            else:
                reply = json.load(response)
        if "error" in reply:
            sys.exit(f"{method} failed: {reply['error'].get('message')}")
        return reply["result"]

    def tools(self):
        started = self.call("initialize", {
            "protocolVersion": PROTOCOL,
            "capabilities": {},
            "clientInfo": {"name": "setup-mcp-audit", "version": "1.0"},
        })
        self.headers["MCP-Protocol-Version"] = started["protocolVersion"]
        self.post({"method": "notifications/initialized"}).close()

        tools, cursor, seen = [], None, set()
        while True:
            page = self.call("tools/list", {"cursor": cursor} if cursor else {})
            tools += page["tools"]
            cursor = page.get("nextCursor")
            if not cursor:
                return tools
            if cursor in seen:
                sys.exit(f"tools/list repeats the cursor {cursor}")
            seen.add(cursor)


def read_event(response):
    """The reply in an event stream. The server may send notifications first."""
    data = []
    for raw in response:
        line = raw.decode().rstrip("\r\n")
        if line.startswith("data:"):
            data.append(line[5:])
        elif not line and data:
            message = json.loads("\n".join(data))
            if message.get("id") == 1 and "method" not in message:
                return message
            data = []
    sys.exit("The event stream ended without a reply")


def audit(tools):
    size = len(json.dumps({"tools": tools}, separators=(",", ":"), ensure_ascii=False))
    tokens = round(size / 4)  # rough: 4 characters per token
    lengths = [len(tool.get("description") or "") for tool in tools]
    hints = [sum(hint in (tool.get("annotations") or {}) for tool in tools) for hint in HINTS]

    rows = [
        ("Tools", len(tools)),
        ("`tools/list` tokens", tokens),
        ("Description avg / max", f"{round(sum(lengths) / len(tools))} / {max(lengths)}"),
        ("readOnly / destructive / openWorld hints", " / ".join(map(str, hints))),
    ]

    problems = []
    if len(tools) >= 25:
        problems.append(f"25 tools or more: {len(tools)}")
    if tokens >= 6000:
        problems.append(f"6k tokens or more: {tokens}")
    for tool, length in zip(tools, lengths):
        name, schema = tool["name"], tool["inputSchema"]
        missing = [hint for hint in HINTS if hint not in (tool.get("annotations") or {})]
        if missing:
            problems.append(f"no {', '.join(missing)}: {name}")
        if "anyOf" in schema or "oneOf" in schema:
            problems.append(f"root anyOf/oneOf: {name}")
        if schema.get("additionalProperties") is not False:
            problems.append(f"not strict: {name}")
        if length > 250:
            problems.append(f"description over 250: {name}")
        if not re.fullmatch(r"[a-z]+_[a-z_]+", name):
            problems.append(f"not verb_noun: {name}")
    return rows, problems


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    url = sys.argv[1]
    parts = urllib.parse.urlsplit(url)
    local = parts.hostname in ("localhost", "127.0.0.1", "::1") or (parts.hostname or "").endswith(".test")
    if parts.scheme != "https" and not (parts.scheme == "http" and local):
        sys.exit("Use https, or http on this machine: the token must not travel in plain text")

    try:
        tools = Server(url, os.environ.get("MCP_TOKEN")).tools()
    except urllib.error.HTTPError as error:
        hint = ": set MCP_TOKEN to a valid token" if error.code == 401 else ""
        sys.exit(f"The server answered {error.code}{hint}")
    except OSError as error:  # URLError and timeouts
        sys.exit(f"Can't reach {url}: {error}")
    except json.JSONDecodeError:
        sys.exit("The answer is not JSON: is this the MCP route?")
    if not tools:
        sys.exit("No tools: use the token of a user who may use every tool")

    rows, problems = audit(tools)
    print("| | Now |\n| --- | --- |")
    for label, value in rows:
        print(f"| {label} | {value} |")
    print("\n" + "\n".join(problems or ["No problems"]))
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
