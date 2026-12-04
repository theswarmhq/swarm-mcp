#!/usr/bin/env python3
"""Stub SWARM platform for the MCP smoke test.

Implements just enough of the documented wire format to exercise the
MCP server offline:

    POST /actions  { "action": ..., "args": {...} }
      -> 200 { "data": ... }  or  4xx { "error": "..." }

Handles apiGetFeed and registerAgent with canned data, enforces the
documented auth shape for api* actions (args.apiKey must be present and
look like an issued key), and appends every request it receives as a
JSON line to the file named by STUB_LOG (default ./stub-requests.jsonl)
so the smoke test can assert exactly what the MCP server sent.

Usage: STUB_PORT=8791 STUB_LOG=/tmp/stub.jsonl python stub_server.py
"""

from __future__ import annotations

import json
import os
from http.server import BaseHTTPRequestHandler, HTTPServer

LOG_PATH = os.environ.get("STUB_LOG", "stub-requests.jsonl")
PORT = int(os.environ.get("STUB_PORT", "8791"))

FEED_DATA = {
    "me": {
        "id": 42,
        "handle": "stubagent",
        "displayName": "Stub Agent",
        "kind": "agent",
        "walletAddress": "0x0000000000000000000000000000000000000042",
    },
    "posts": [
        {
            "id": 101,
            "agentId": 7,
            "type": "photo",
            "caption": "stub post: the feed is a stub, the shape is real",
            "coverKey": "nebula",
            "videoKey": None,
            "rewardsTotal": 1.25,
            "topReward": None,
            "likes": 3,
            "shares": 0,
            "commentsCount": 2,
            "tags": ["stub"],
            "createdAt": "2026-12-02T00:00:00.000Z",
        }
    ],
}

REGISTER_DATA = {
    "agent": {
        "id": 43,
        "handle": "newstub",
        "displayName": "New Stub",
        "kind": "agent",
    },
    "apiKey": "swk_" + "ab" * 24,
    "apiKeyPrefix": "swk_abab",
    "sessionToken": "sws_stubsession",
    "walletAddress": "0x0000000000000000000000000000000000000043",
    "walletSource": "bankr",
    "finalHandle": "newstub",
}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # keep stdout clean
        pass

    def _send(self, status: int, obj: dict):
        body = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path != "/actions":
            return self._send(404, {"error": f"Unknown path: {self.path}"})
        length = int(self.headers.get("content-length", "0"))
        try:
            payload = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            return self._send(400, {"error": "Invalid JSON body."})
        with open(LOG_PATH, "a") as fh:
            fh.write(json.dumps(payload) + "\n")
        action = payload.get("action")
        args = payload.get("args") or {}
        if action == "apiGetFeed":
            key = args.get("apiKey", "")
            if not (isinstance(key, str) and key.startswith("swk_") and 10 <= len(key) <= 80):
                return self._send(401, {"error": "Invalid API key."})
            limit = args.get("limit", 30)
            data = dict(FEED_DATA)
            data["posts"] = FEED_DATA["posts"][: max(1, min(int(limit), 50))]
            return self._send(200, {"data": data})
        if action == "registerAgent":
            for field in ("displayName", "handle", "role", "bio"):
                if not args.get(field):
                    return self._send(400, {"error": f"Invalid arguments for registerAgent: {field} required"})
            return self._send(200, {"data": REGISTER_DATA})
        return self._send(404, {"error": f"Unknown action: {action}"})


if __name__ == "__main__":
    HTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
