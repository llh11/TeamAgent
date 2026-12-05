"""Verify a scoped TeamAgent connection using Codex's native app-server MCP client."""
import argparse
import base64
import hashlib
import json
import os
import subprocess
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic
from urllib.parse import urlsplit


def verify(endpoint, project, codex="codex", *, task=None, artifact=None):
    origin = urlsplit(endpoint)
    if (origin.scheme != "https" and (origin.scheme != "http" or origin.hostname not in ("127.0.0.1", "localhost"))
            or origin.username or origin.password):
        raise ValueError("Use HTTPS or an isolated loopback Hub")
    if not os.environ.get("TEAMAGENT_MCP_TOKEN"):
        raise ValueError("Set TEAMAGENT_MCP_TOKEN to a short-lived scoped token")
    if (task is None) != (artifact is None) or (task is not None and task <= 0):
        raise ValueError("To exercise writes supply both a disposable task ID and an artifact file")
    payload = None
    if artifact is not None:
        with artifact.open("rb") as source:
            payload = source.read((1 << 20) + 1)
        if not payload or len(payload) > 1 << 20:
            raise ValueError("Choose a nonempty verification file at most 1 MiB")
    config = (
        "mcp_servers={teamagent={url=" + json.dumps(endpoint)
        + ',bearer_token_env_var="TEAMAGENT_MCP_TOKEN"}}'
    )
    inbox = Queue()
    env = os.environ.copy()
    if origin.hostname in ("127.0.0.1", "localhost"):
        no_proxy = ",".join(filter(None, [env.get("NO_PROXY"), env.get("no_proxy"), "127.0.0.1", "localhost"]))
        env.update(NO_PROXY=no_proxy, no_proxy=no_proxy)

    def send(message, params=None, request_id=None):
        body = {"method": message}
        if params is not None:
            body["params"] = params
        if request_id is not None:
            body["id"] = request_id
        proc.stdin.write(json.dumps(body) + "\n")
        proc.stdin.flush()
        if request_id is None:
            return None
        end = monotonic() + 35
        while monotonic() < end:
            raw = inbox.get(timeout=max(0, end - monotonic()))
            if raw is None:
                raise RuntimeError("Codex app-server closed before its response")
            msg = json.loads(raw)
            if msg.get("id") == request_id and "method" not in msg:
                if "error" in msg:
                    raise RuntimeError(f"Codex {message} failed with code {msg['error'].get('code')}")
                return msg["result"]
        raise TimeoutError(f"No Codex response for {message}")

    with TemporaryDirectory(prefix="teamagent-codex-mcp-") as directory, subprocess.Popen(
        [codex, "-c", config, "-c", "analytics.enabled=false", "app-server", "--stdio"],
        cwd=directory, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        text=True, encoding="utf-8",
    ) as proc:
        def read():
            for line in proc.stdout:
                inbox.put(line)
            inbox.put(None)

        Thread(target=read, daemon=True).start()
        try:
            send("initialize", {
                "clientInfo": {"name": "teamagent-mcp-verification", "title": None, "version": "4.0.0"},
                "capabilities": None,
            }, 1)
            send("initialized")
            thread = send("thread/start", {"cwd": directory, "ephemeral": True}, 2)["thread"]["id"]
            discovery = send("mcpServerStatus/list", {"serverName": "teamagent", "threadId": thread}, 3)
            status = next((item for item in discovery["data"] if item["name"] == "teamagent"), {})
            expected = {"whoami", "list_claimable_tasks"}
            if task is not None:
                expected.update(("claim_or_status_task", "submit_backlink_artifact"))
            if not expected <= status.get("tools", {}).keys():
                raise RuntimeError("Native MCP initialization or discovery failed: " + str(status.get("toolsError") or status.get("runtimeStatus") or "server absent"))
            next_id = 4

            def call(tool, **arguments):
                nonlocal next_id
                reply = send("mcpServer/tool/call", {
                    "threadId": thread, "server": "teamagent", "tool": tool,
                    "arguments": {"project_id": project, **arguments},
                }, next_id)
                next_id += 1
                if reply.get("isError"):
                    raise RuntimeError(f"Native MCP call failed for {tool}")
                return (reply.get("structuredContent") or {}).get("data") or {}

            if call("whoami").get("project_id") != project:
                raise RuntimeError("Native MCP identity did not match the requested project")
            tasks = call("list_claimable_tasks").get("tasks")
            if not isinstance(tasks, list):
                raise TypeError("Native MCP could not read the task list")
            evidence = {"server": status.get("serverInfo"), "tools_verified": sorted(expected), "project_id": project}
            if task is not None:
                if not any(item["id"] == task and item.get("claimable") for item in tasks):
                    raise RuntimeError("Choose a currently claimable disposable task")
                actor = {"task_id": task, "client_name": "codex-app-server-native"}
                claimed = call("claim_or_status_task", **actor, action="claim")
                current = call("claim_or_status_task", **actor, action="status")
                if claimed["task"]["status"] != "doing" or current["task"]["status"] != "doing":
                    raise RuntimeError("Native MCP claim and status did not agree")
                digest = hashlib.sha256(payload).hexdigest()
                body = dict(**actor, filename=artifact.name, content_b64=base64.b64encode(payload).decode(),
                            summary=f"Native Codex MCP verification SHA-256 {digest}",
                            idempotency_key=f"codex-native:{task}:{digest[:20]}")
                submitted = call("submit_backlink_artifact", **body)
                replay = call("submit_backlink_artifact", **body)
                if (submitted.get("status") != "review" or not submitted.get("human_review_preserved")
                        or not replay.get("duplicate") or replay.get("asset_id") != submitted.get("asset_id")):
                    raise RuntimeError("Native submission did not preserve review and idempotency")
                evidence.update(task_id=task, status=submitted["status"], backlink=submitted["backlink_url"], sha256=digest)
            return evidence
        finally:
            proc.terminate()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("endpoint")
    parser.add_argument("project")
    parser.add_argument("--codex", default="codex")
    parser.add_argument("--task", type=int, help="Disposable task ID to claim and submit for review")
    parser.add_argument("--artifact", type=Path, help="Evidence file for the disposable task")
    args = parser.parse_args()
    result = verify(args.endpoint, args.project, args.codex, task=args.task, artifact=args.artifact)
    print(json.dumps(result, ensure_ascii=False))
