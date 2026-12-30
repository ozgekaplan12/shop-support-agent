"""Lets the shop agent use your own Claude Code CLI as its model. For tests on your computer, standard library only.

It offers the one endpoint the agent needs (/v1/chat/completions) and answers with `claude -p`.
Claude gets no tools, no MCP servers and an empty folder, because the prompts contain text from customers.
Every call counts towards your Claude plan. Listens on 127.0.0.1 only and asks for the key in BRIDGE_KEY.
"""
import hmac
import json
import os
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

KEY = os.environ["BRIDGE_KEY"]
MODEL = os.environ.get("CLAUDE_MODEL", "haiku")
PORT = int(os.environ.get("BRIDGE_PORT", "8787"))
slots = threading.Semaphore(3)  # more at once only slows every answer down
workdir = tempfile.mkdtemp(prefix="shopdesk-claude-")


def ask(messages):
    system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
    user = "\n\n".join(m["content"] for m in messages if m["role"] != "system")
    with slots:
        done = subprocess.run(
            ["claude", "-p", "--model", MODEL, "--output-format", "json", "--system-prompt", system, "--tools", "",
             "--strict-mcp-config", "--setting-sources", "", "--disable-slash-commands", "--no-session-persistence"],
            input=user, capture_output=True, text=True, timeout=100, cwd=workdir)
    try:
        answer = json.loads(done.stdout)
    except ValueError:
        raise RuntimeError((done.stderr or done.stdout or "no output from claude").strip()[:300]) from None
    if done.returncode or answer.get("is_error"):
        raise RuntimeError(str(answer.get("result") or done.stderr).strip()[:300])
    usage = answer.get("usage") or {}
    tokens_in = sum(int(usage.get(k) or 0) for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
    return {"model": "claude-cli/" + MODEL, "choices": [{"index": 0, "message": {"role": "assistant", "content": answer["result"]}}],
            "usage": {"prompt_tokens": tokens_in, "completion_tokens": int(usage.get("output_tokens") or 0)}}


class Server(ThreadingHTTPServer):
    request_queue_size = 64


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def reply(self, status, data):
        raw = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if not hmac.compare_digest(self.headers.get("Authorization", "").encode(), ("Bearer " + KEY).encode()):
            return self.reply(401, {"error": {"message": "wrong key"}})
        if self.path != "/v1/chat/completions":
            return self.reply(404, {"error": {"message": "not found"}})
        try:
            self.reply(200, ask(json.loads(body)["messages"]))
        except (RuntimeError, ValueError, KeyError, OSError, subprocess.TimeoutExpired) as e:
            print("claude failed:", str(e)[:300], flush=True)
            self.reply(502, {"error": {"message": str(e)[:300]}})


if __name__ == "__main__":
    print(f"Claude bridge on 127.0.0.1:{PORT}, model {MODEL}", flush=True)
    Server(("127.0.0.1", PORT), Handler).serve_forever()
