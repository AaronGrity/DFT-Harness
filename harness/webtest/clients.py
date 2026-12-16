"""Optional smoke test using installed clients and a disposable synthetic example.

No real API credentials, manuals, site disclosure or design data are used.
Codex is driven through app-server stdio without a model. Pi talks to a stub
listening only on loopback. This measures the tool protocol, not model quality.
"""

import argparse
import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

EXPECTED = {"dft_plan", "dft_stage", "dft_recommend"}


def codex_probe(cmd, env, base):
    proc = subprocess.Popen(
        [cmd, "app-server"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        cwd=base,
        env=env,
        text=True,
    )
    q = queue.Queue()

    def read():
        try:
            for line in proc.stdout:
                q.put(json.loads(line))
        finally:
            q.put(None)

    reader = threading.Thread(target=read, daemon=True)
    reader.start()

    def notify(msg):
        proc.stdin.write(json.dumps(msg) + "\n")
        proc.stdin.flush()

    def call(i, method, **params):
        notify(dict(id=i, method=method, params=params))
        for _ in range(150):
            response = q.get(timeout=28)
            if response is None:
                raise RuntimeError("app-server exited")
            if "method" in response:
                if "id" in response:
                    raise RuntimeError("unexpected interaction with app-server")
                continue
            if response.get("id") == i:
                if "error" in response:
                    raise RuntimeError(response["error"])
                return response["result"]
        raise RuntimeError("no app-server response")

    try:
        call(
            1,
            "initialize",
            clientInfo={"name": "dft_probe", "version": "0.1"},
            capabilities={"experimentalApi": True},
        )
        notify({"method": "initialized"})
        skills = call(2, "skills/list", cwds=[str(base)], forceReload=True)
        assert any(
            s["name"] == "tessent-dft-assistant" and s.get("enabled")
            for d in skills["data"]
            for s in d["skills"]
        )
        r = call(
            3, "thread/start", ephemeral=True, cwd=str(base), sandbox="read-only", approvalPolicy="never"
        )
        tid = r["thread"]["id"]
        status = call(4, "mcpServerStatus/list", threadId=tid, serverName="dft")
        assert any(d.get("name") == "dft" and set(d.get("tools", {})) == EXPECTED for d in status["data"])
        result = call(
            5,
            "mcpServer/tool/call",
            threadId=tid,
            server="dft",
            tool="dft_recommend",
            arguments={"query": "TAM 选通"},
        )
        return json.loads(result["content"][0]["text"])
    finally:
        proc.stdin.close()
        try:
            proc.wait(4)
        except subprocess.TimeoutExpired:
            proc.terminate()
            proc.wait(5)
        proc.stdout.close()
        reader.join(2)


def probe_pi(cmd, env, base, home):
    requests = []

    class Mock(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append(data)
            assert self.path == "/v1/chat/completions"
            assert self.headers["authorization"] == "Bearer fixture-only"
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            if len(requests) == 1:
                delta = {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "index": 0,
                            "id": "call_dft01",
                            "type": "function",
                            "function": {
                                "name": "mcp__dft__dft_recommend",
                                "arguments": json.dumps({"query": "TAM 选通"}),
                            },
                        }
                    ],
                }
                reason = "tool_calls"
            else:
                delta = {"role": "assistant", "content": "DFT_QUERY_RETURNED"}
                reason = "stop"
            for body, finish in [(delta, None), ({}, reason)]:
                message = {
                    "id": "chatcmpl-local",
                    "created": int(time.time()),
                    "model": "qwen-fixture",
                    "object": "chat.completion.chunk",
                    "choices": [{"index": 0, "delta": body, "finish_reason": finish}],
                }
                self.wfile.write(("data: " + json.dumps(message) + "\n\n").encode())
                self.wfile.flush()
            self.wfile.write(b"data: [DONE]\n\n")

    with HTTPServer(("127.0.0.1", 0), Mock) as srv:
        server = threading.Thread(target=srv.serve_forever, daemon=True)
        server.start()
        try:
            models = json.loads((base / "models.example.json").read_text())
            provider = models["providers"]["intranet"]
            provider["baseUrl"] = "http://127.0.0.1:%s/v1" % srv.server_port
            provider["models"][0]["id"] = "qwen-fixture"
            (home / ".pi/agent/models.json").write_text(json.dumps(models))
            flags = [
                "--no-session",
                "-ne",
                "-e",
                "builtin:mcp",
                "--model",
                "intranet/qwen-fixture",
                "--tools",
                "mcp__dft__*",
                "-p",
                "/skill:tessent-dft-assistant TAM 选通",
            ]
            r = subprocess.run(
                [cmd, *flags],
                env=dict(env, DFT_INTRANET_KEY="fixture-only"),
                cwd=base,
                timeout=36,
                capture_output=True,
                text=True,
            )
            assert r.returncode == 0 and r.stdout.strip() == "DFT_QUERY_RETURNED" and len(requests) == 2
            for req in requests:
                assert {x["function"]["name"] for x in req["tools"]} == {
                    "mcp__dft__" + tool for tool in EXPECTED
                }
                assert any(
                    m["role"] == "user" and '<skill name="tessent-dft-assistant"' in str(m["content"])
                    for m in req["messages"]
                )
            (reply,) = [m for m in requests[1]["messages"] if m["role"] == "tool"]
            return json.loads(reply["content"])
        finally:
            srv.shutdown()
            server.join(2)


def run(pyz, codex, pi):
    if not __debug__:
        raise SystemExit("Run without -O to retain protocol checks")
    with tempfile.TemporaryDirectory(prefix="dft-hosts-") as tmp:
        home = Path(tmp).resolve()
        base = home / "lab"
        cy = home / "user/.codex"
        py = home / "user/.pi/agent"
        cy.mkdir(parents=True)
        py.mkdir(parents=True)
        env = {
            "HOME": str(home / "user"),
            "CODEX_HOME": str(cy),
            "PATH": os.environ["PATH"],
            "PI_OFFLINE": "1",
            "LC_ALL": "C.UTF-8",
            "NO_PROXY": "localhost,127.0.0.1",
            "HTTP_PROXY": "http://127.0.0.1:1",
            "HTTPS_PROXY": "http://127.0.0.1:1",
        }
        subprocess.run(
            [sys.executable, "-IB", pyz.resolve(), "connect", "--example", "--out", base],
            cwd=home,
            env=env,
            check=True,
            capture_output=True,
            timeout=20,
        )
        # The generated demo is the only project trusted by these isolated homes.
        (cy / "config.toml").write_text("[projects." + json.dumps(str(base)) + ']\ntrust_level = "trusted"\n')
        (py / "trust.json").write_text(json.dumps({str(base): True}))

        def check(*argv):
            return subprocess.check_output(argv, env=env, cwd=base, timeout=40, text=True)

        assert any(
            row["name"] == "dft" and row["enabled"]
            for row in json.loads(check(codex, "mcp", "list", "--json"))
        )
        res = json.loads(check(pi, "mcp", "list", "--json"))
        assert not res["errors"]
        assert any(
            s["name"] == "dft"
            and s["state"] == "connected"
            and s["scope"] == "project"
            and set(s["tools"]) == EXPECTED
            for s in res["servers"]
        )
        by_codex = codex_probe(codex, env, base)
        by_pi = probe_pi(pi, env, base, home / "user")
        assert by_codex == by_pi
        assert by_codex["primary"] == "access" and by_codex["origin"] == "synthetic"
        assert "期望 2" in by_codex["next_check"] and "观察到 1" in by_codex["next_check"]
        assert by_codex["evidence"][0]["id"] == "E1"
        assert not by_codex["execution_authorized"] and not by_codex["signoff_granted"]
        print(
            json.dumps(
                dict(
                    codex=check(codex, "--version").strip(),
                    pi=check(pi, "--version").strip(),
                    skill="tessent-dft-assistant",
                    tools=sorted(EXPECTED),
                    primary=by_codex["primary"],
                    result="identical synthetic MCP evidence",
                    remote_inference=False,
                ),
                ensure_ascii=False,
            )
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pyz", type=Path)
    parser.add_argument("--codex", default=shutil.which("codex"))
    parser.add_argument("--pi", default=shutil.which("pi"))
    args = parser.parse_args()
    if not args.codex or not args.pi:
        parser.error("pass --codex and --pi paths or put both CLIs on PATH")
    run(args.pyz, args.codex, args.pi)
