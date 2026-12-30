import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from shopdesk import models

CTX = {"today": "2027-01-02", "verified": False, "failed_checks": 0, "messages": [{"role": "customer", "body": "hello"}], "steps": [], "steps_now": 0, "rejected": []}


@pytest.fixture
def endpoint(monkeypatch):
    seen, codes = [], []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            seen.append((self.path, self.headers["Authorization"], json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            code = codes.pop(0) if codes else 200
            raw = json.dumps({"choices": [{"message": {"content": '{"reply": "hi", "sources": []}'}}]}).encode()
            self.send_response(code)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("LLM_BASE_URL", f"http://127.0.0.1:{server.server_port}/v1/")
    monkeypatch.setenv("LLM_API_KEY", "secret")
    monkeypatch.setenv("LLM_MODEL", "some-model")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    monkeypatch.setattr(models.time, "sleep", lambda s: None)
    yield seen, codes
    server.shutdown()


def test_request(endpoint):
    seen, _ = endpoint
    assert json.loads(models.from_env().next(CTX)) == {"reply": "hi", "sources": []}
    path, key, body = seen[0]
    assert (path, key, body["model"]) == ("/v1/chat/completions", "Bearer secret", "some-model")
    assert "customer: hello" in body["messages"][1]["content"] and "Customer verified: no" in body["messages"][1]["content"]


def test_tries_again_after_a_server_error(endpoint):
    seen, codes = endpoint
    codes += [500, 429]
    models.from_env().next(CTX)
    assert len(seen) == 3


def test_wrong_key_is_not_repeated(endpoint):
    seen, codes = endpoint
    codes += [401]
    with pytest.raises(models.ModelError):
        models.from_env().next(CTX)
    assert len(seen) == 1


def test_without_settings_the_script_answers(monkeypatch):
    monkeypatch.delenv("LLM_BASE_URL", raising=False)
    assert models.from_env().name == "scripted-demo"
