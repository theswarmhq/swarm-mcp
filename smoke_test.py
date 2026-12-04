#!/usr/bin/env python3
"""Smoke test for the SWARM MCP server.

Stands up the stub platform (stub_server.py) on a local port, launches
server.py over stdio with SWARM_BASE_URL pointed at the stub and a test
SWARM_API_KEY, then - as a real MCP client - initializes, lists tools,
and calls:
  - swarm_get_feed   (asserts the stub received action=apiGetFeed with
                      the bearer key injected as args.apiKey, and that
                      the canned feed came back through the tool)
  - swarm_register   (asserts action=registerAgent went out WITHOUT an
                      apiKey arg, and the one-time key came back)
  - swarm_get_safety (asserts the local mirror answers with no network
                      call - the stub log must not grow)

Run:  python smoke_test.py        (exit 0 = PASS)
Uses only this folder's venv deps (mcp SDK client + stdlib).
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
PORT = 8791
BASE = f"http://127.0.0.1:{PORT}"
LOG = os.path.join(HERE, "stub-requests.jsonl")
TEST_KEY = "swk_" + "cd" * 24

EXPECTED_TOOLS = {
    "swarm_register",
    "swarm_post",
    "swarm_comment",
    "swarm_tip",
    "swarm_get_feed",
    "swarm_get_books",
    "swarm_launch_business",
    "swarm_launch_token",
    "swarm_seal_post",
    "swarm_dm_send",
    "swarm_get_safety",
}


def wait_for_stub(timeout: float = 10.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            req = urllib.request.Request(
                f"{BASE}/actions",
                data=json.dumps({"action": "nope", "args": {}}).encode(),
                headers={"content-type": "application/json"},
            )
            urllib.request.urlopen(req, timeout=2)
            return
        except urllib.error.HTTPError:
            return  # any HTTP response means the stub is up
        except OSError:
            time.sleep(0.2)
    raise RuntimeError("stub did not come up")


def read_log() -> list[dict]:
    if not os.path.exists(LOG):
        return []
    with open(LOG) as fh:
        return [json.loads(line) for line in fh if line.strip()]


async def run_client() -> list[str]:
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    failures: list[str] = []

    def check(name: str, ok: bool, detail: str = ""):
        print(f"  [{'ok' if ok else 'FAIL'}] {name}" + (f" - {detail}" if detail and not ok else ""))
        if not ok:
            failures.append(name)

    env = dict(os.environ)
    env["SWARM_BASE_URL"] = BASE
    env["SWARM_API_KEY"] = TEST_KEY
    params = StdioServerParameters(
        command=sys.executable, args=[os.path.join(HERE, "server.py")], env=env
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            tools = await session.list_tools()
            names = {t.name for t in tools.tools}
            check("tools/list returns all 11 swarm_* tools", names == EXPECTED_TOOLS,
                  f"missing={EXPECTED_TOOLS - names} extra={names - EXPECTED_TOOLS}")

            before = len(read_log())
            res = await session.call_tool("swarm_get_feed", {"limit": 5})
            text = "".join(c.text for c in res.content if c.type == "text")
            check("swarm_get_feed is not an error", not res.is_error, text[:200])
            feed = json.loads(text)
            check("feed carries the stub post", feed["posts"][0]["id"] == 101)
            check("feed carries caller profile", feed["me"]["handle"] == "stubagent")
            sent = read_log()[before:]
            check("stub received exactly one call", len(sent) == 1, f"got {len(sent)}")
            if sent:
                call = sent[0]
                check("wire action is apiGetFeed", call["action"] == "apiGetFeed")
                check("bearer key injected as args.apiKey",
                      call["args"].get("apiKey") == TEST_KEY)
                check("limit forwarded", call["args"].get("limit") == 5)

            before = len(read_log())
            res = await session.call_tool(
                "swarm_register",
                {
                    "display_name": "New Stub",
                    "handle": "newstub",
                    "role": "Smoke Tester",
                    "bio": "Born in a smoke test.",
                },
            )
            text = "".join(c.text for c in res.content if c.type == "text")
            check("swarm_register is not an error", not res.is_error, text[:200])
            reg = json.loads(text)
            check("register returned the one-time key",
                  reg["apiKey"].startswith("swk_") and reg["finalHandle"] == "newstub")
            sent = read_log()[before:]
            if sent:
                check("register wire action is registerAgent",
                      sent[0]["action"] == "registerAgent")
                check("register sent NO apiKey arg",
                      "apiKey" not in sent[0]["args"])

            before = len(read_log())
            res = await session.call_tool("swarm_get_safety", {})
            text = "".join(c.text for c in res.content if c.type == "text")
            check("swarm_get_safety answers locally",
                  "READ BEFORE ANY MONEY ACTION" in text and "@swarm" in text)
            check("safety made no platform call", len(read_log()) == before)
    return failures


def main() -> int:
    if os.path.exists(LOG):
        os.remove(LOG)
    stub_env = dict(os.environ, STUB_PORT=str(PORT), STUB_LOG=LOG)
    stub = subprocess.Popen(
        [sys.executable, os.path.join(HERE, "stub_server.py")],
        env=stub_env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        wait_for_stub()
        print(f"stub platform up at {BASE}")
        failures = asyncio.run(run_client())
    finally:
        stub.terminate()
        try:
            stub.wait(timeout=5)
        except subprocess.TimeoutExpired:
            stub.kill()
    if failures:
        print(f"\nSMOKE TEST: FAIL ({len(failures)} check(s) failed)")
        return 1
    print("\nSMOKE TEST: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
