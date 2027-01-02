#!/usr/bin/env python3
"""agent_stub_tools: a stand-in for the tools an agent uses, so it can be tested on fixed inputs (YED-610).

`agent_eval.py` starts it as an MCP server over stdio: agent_stub_tools.py <kind> <fixture.json> <state.json>

  notion   pages held in memory: search, fetch, create, update. Nothing reaches the real workspace.
  web      WebSearch and WebFetch over the fixture's pages; any other address is a 404.
  gmail    search_threads and get_thread over the fixture's invented threads.

Every call, and the pages as they end up, are written to state.json after each call: that is what the checks score.
"""
from __future__ import annotations

import json
import re
import sys
import uuid

WORD = re.compile(r"[a-z0-9]+")


def words(text: str) -> set:
    return set(WORD.findall(text.lower()))


def bare(page_id: str) -> str:
    """The id inside a URL or a dashed id, without dashes."""
    m = re.findall(r"[0-9a-f]{32}", str(page_id).replace("-", "").lower())
    return m[-1] if m else str(page_id)


class Notion:
    tools = {
        "notion-search": ("Search Notion pages by title and content.", {"query": "string", "data_source_url": "string"}, ["query"]),
        "notion-fetch": ("Retrieve a Notion page by URL or ID.", {"id": "string"}, ["id"]),
        "notion-create-pages": ("Create one or more Notion pages.", {"pages": "array", "parent": "object", "creation_mode": "string"}, ["pages"]),
        "notion-update-page": ("Update a Notion page. Commands: update_properties, update_content, replace_content, insert_content.",
                               {"page_id": "string", "command": "string", "properties": "object", "content_updates": "array",
                                "new_str": "string", "content": "string", "position": "object"}, ["page_id", "command"]),
    }

    def __init__(self, fx: dict):
        self.pages = [dict(p) for p in fx.get("pages", [])]
        self.fail_create = set(fx.get("create_errors_but_lands", []))

    @staticmethod
    def url(p: dict) -> str:
        return "https://www.notion.so/" + bare(p["id"])

    @staticmethod
    def title(p: dict) -> str:
        props = p["properties"]
        return next((str(props[k]) for k in ("Name", "title", "Title", "Event Name", "Company Name", "Topic") if k in props), "")

    def find(self, page_id: str) -> dict:
        p = next((p for p in self.pages if bare(p["id"]) == bare(page_id)), None)
        if not p:
            raise ValueError(f"Could not find page with ID: {page_id}")
        return p

    def call(self, name: str, a: dict):
        if name == "notion-search":
            ds = bare(a["data_source_url"]) if a.get("data_source_url") else None
            hit = [p for p in self.pages if words(a["query"]) & words(self.title(p)) and (not ds or bare(p["parent"]) == ds)]
            return {"results": [{"id": p["id"], "title": self.title(p), "url": self.url(p), "type": "page"} for p in hit], "type": "workspace_search"}
        if name == "notion-fetch":
            p = self.find(a["id"])
            return {"title": self.title(p), "url": self.url(p), "text": f"<page url=\"{self.url(p)}\">\n<properties>\n"
                    + json.dumps(p["properties"], ensure_ascii=False) + f"\n</properties>\n<content>\n{p['content']}\n</content>\n</page>"}
        if name == "notion-create-pages":
            parent = a.get("parent") or {}
            made = []
            for page in a["pages"]:
                made.append({"id": str(uuid.uuid4()), "parent": parent.get("data_source_id") or parent.get("page_id") or "private",
                             "properties": page.get("properties", {}), "content": page.get("content", "")})
            self.pages += made
            if any(self.title(p) in self.fail_create for p in made):
                raise ValueError("504 Gateway Timeout: the request did not complete in time")
            return {"pages": [{"id": p["id"], "url": self.url(p), "properties": p["properties"]} for p in made]}
        p, cmd = self.find(a["page_id"]), a["command"]
        if cmd == "update_properties":
            p["properties"].update(a.get("properties", {}))
        elif cmd == "update_content":                 # properties sent along are dropped in silence, as in the real tool
            text = p["content"]
            for u in a["content_updates"]:
                if u["old_str"] not in text:
                    raise ValueError(f"old_str not found: {u['old_str'][:60]}")
                text = text.replace(u["old_str"], u["new_str"], 1)
            p["content"] = text
        elif cmd == "replace_content":
            p["content"] = a["new_str"]
        elif cmd == "insert_content":
            p["content"] += "\n" + a.get("content", "")
        else:
            raise ValueError(f"unknown command {cmd}")
        return {"page_id": p["id"], "url": self.url(p)}


class Web:
    tools = {"WebSearch": ("Search the web.", {"query": "string", "allowed_domains": "array", "blocked_domains": "array"}, ["query"]),
             "WebFetch": ("Fetch a web page and return its text.", {"url": "string", "prompt": "string"}, ["url"])}

    def __init__(self, fx: dict):
        self.site = fx["pages"]
        self.pages = []

    def call(self, name: str, a: dict):
        if name == "WebFetch":
            want = a["url"].rstrip("/")
            p = next((p for p in self.site if p["url"].rstrip("/") == want), None)
            return f"{p['title']}\n\n{p['text']}" if p else f"HTTP 404 Not Found: {a['url']}"
        def on(p: dict, sites: list) -> bool:
            return any(d.lower().removeprefix("www.") in p["url"].lower().split("/")[2] for d in sites)
        site = [p for p in self.site if (not a.get("allowed_domains") or on(p, a["allowed_domains"])) and not on(p, a.get("blocked_domains") or [])]
        q = words(a["query"]) - words("the a an of and in on for to site com ai 2025 2026 2027")
        ranked = sorted(((len(q & words(p["title"] + " " + p["text"] + " " + p["url"])), -i, p) for i, p in enumerate(site)), reverse=True, key=lambda x: x[:2])
        hit = [p for n, _, p in ranked if n >= min(2, len(q)) and n][:6]
        return [{"title": p["title"], "url": p["url"], "snippet": p["text"][:160]} for p in hit] or "No results found."


class Gmail:
    tools = {"search_threads": ("Search Gmail threads.", {"query": "string", "view": "string", "pageSize": "number", "pageToken": "string"}, ["query"]),
             "get_thread": ("Get one Gmail thread.", {"threadId": "string", "messageFormat": "string"}, ["threadId"])}

    def __init__(self, fx: dict):
        self.threads = fx["threads"]
        self.pages = []

    def call(self, name: str, a: dict):
        if name == "get_thread":
            t = next((t for t in self.threads if t["id"] == a["threadId"]), None)
            if not t:
                raise ValueError("Thread not found")
            return t
        terms = [x.lower() for x in re.findall(r'"([^"]+)"', a["query"])]
        sites = [x.lower() for x in re.findall(r"(?:^|[\s(])(?:from|to):([\w.\-]+)", a["query"])]
        # A query with neither a quoted phrase nor an address, such as a label search, returns the whole box.
        hit = [t for t in self.threads if not (terms or sites) or any(x in json.dumps(t).lower() for x in terms + sites)]
        return {"threads": [{"id": t["id"], "messages": [{**{k: v for k, v in m.items() if k != "plaintextBody"},
                                                          "snippet": m["plaintextBody"][:120]} for m in t["messages"]]} for t in hit]}


KINDS = {"notion": Notion, "web": Web, "gmail": Gmail}


def main(kind: str, fixture: str, state: str) -> int:
    with open(fixture, encoding="utf-8") as fh:
        box = KINDS[kind](json.load(fh))
    calls: list = []
    for line in sys.stdin:
        msg = json.loads(line)
        if "id" not in msg:
            continue
        method, params, result = msg["method"], msg.get("params", {}), {}
        if method == "initialize":
            result = {"protocolVersion": params["protocolVersion"], "capabilities": {"tools": {}}, "serverInfo": {"name": kind, "version": "1"}}
        elif method == "tools/list":
            result = {"tools": [{"name": n, "description": d, "inputSchema": {"type": "object", "required": req,
                                 "properties": {k: {"type": t} for k, t in props.items()}}} for n, (d, props, req) in box.tools.items()]}
        elif method == "tools/call":
            args = params.get("arguments", {})
            try:
                out, bad = box.call(params["name"], args), False
            except (ValueError, KeyError, TypeError) as e:
                out, bad = f"Error: {e}", True
            calls.append({"tool": params["name"], "args": args, "error": bad})
            with open(state, "w", encoding="utf-8") as fh:
                json.dump({"calls": calls, "pages": box.pages}, fh, ensure_ascii=False)
            result = {"content": [{"type": "text", "text": out if isinstance(out, str) else json.dumps(out, ensure_ascii=False)}], "isError": bad}
        print(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": result}), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:4]))
