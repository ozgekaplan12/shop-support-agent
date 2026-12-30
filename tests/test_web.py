import uuid

import pytest
from fastapi.testclient import TestClient

from shopdesk import web

STAFF = {"Authorization": "Bearer test-key"}


@pytest.fixture
def client(pool):
    with TestClient(web.app) as c:
        yield c


def chat(client, *texts):
    id = client.post("/api/chats").json()["id"]
    data = None
    for t in texts:
        r = client.post(f"/api/chats/{id}/messages", json={"text": t})
        assert r.status_code == 200, r.text
        data = r.json()
    return id, data


def test_return_from_chat_to_approval(client):
    id, data = chat(client, "LL-1001, mira@example.com", "I want to return the reading lamp from LL-1001 because it is too bright")
    assert "49.00" in data["messages"][-1]["body"]
    desk = client.get("/api/staff/desk", headers=STAFF).json()
    r = desk["returns"][0]
    assert (r["status"], r["customer"], r["item"]) == ("pending", "Mira Sample", "Reading lamp")
    url = f"/api/staff/returns/{r['id']}"
    assert client.post(url, headers=STAFF, json={"decision": "approved", "by": "Sam"}).status_code == 200
    assert client.post(url, headers=STAFF, json={"decision": "rejected", "by": "Sam"}).status_code == 409
    last = client.get(f"/api/chats/{id}").json()["messages"][-1]
    assert last["role"] == "staff" and "approved" in last["body"]


def test_hand_off_and_back(client):
    id, data = chat(client, "Can I talk to a real person?")
    assert data["state"] == "handed_off"
    assert client.post(f"/api/staff/chats/{id}/messages", headers=STAFF, json={"text": "Hi, this is Sam."}).status_code == 200
    data = client.post(f"/api/chats/{id}/messages", json={"text": "Thanks Sam"}).json()
    assert [m["role"] for m in data["messages"]] == ["customer", "agent", "staff", "customer"]
    assert client.post(f"/api/staff/chats/{id}/close", headers=STAFF, json={}).status_code == 200
    data = client.post(f"/api/chats/{id}/messages", json={"text": "How long can I return an item?"}).json()
    assert data["state"] == "open" and "30 days" in data["messages"][-1]["body"]


@pytest.mark.parametrize("method,path", [("get", "/desk"), ("get", f"/chats/{uuid.uuid4()}"), ("post", "/returns/1"), ("post", f"/chats/{uuid.uuid4()}/messages"), ("post", f"/chats/{uuid.uuid4()}/close")])
def test_staff_pages_need_the_key(client, method, path):
    for headers in ({}, {"Authorization": "Bearer wrong"}, {"Authorization": "Bearer "}):
        assert getattr(client, method)("/api/staff" + path, headers=headers).status_code == 401


def test_no_staff_key_means_no_access(client, monkeypatch):
    monkeypatch.setattr(web, "STAFF_KEY", "")
    assert client.get("/api/staff/desk", headers={"Authorization": "Bearer "}).status_code == 401


def test_customer_does_not_see_the_steps(client):
    id, data = chat(client, "Where is LL-1002? mira@example.com")
    assert set(data) == {"id", "state", "verified", "messages"}


def test_bad_input(client):
    id, _ = chat(client, "hello")
    assert client.get(f"/api/chats/{uuid.uuid4()}").status_code == 404
    assert client.get("/api/chats/1").status_code == 422
    for text in ("", "   ", "x" * 2001):
        assert client.post(f"/api/chats/{id}/messages", json={"text": text}).status_code == 422
    assert client.post(f"/api/chats/{id}/messages", json={"text": "a\x00b"}).status_code == 422


def test_message_limit(client):
    id = client.post("/api/chats").json()["id"]
    codes = [client.post(f"/api/chats/{id}/messages", json={"text": "hello"}).status_code for _ in range(web.MESSAGES_PER_MINUTE + 1)]
    assert codes[-1] == 429 and set(codes[:-1]) == {200}


@pytest.mark.parametrize("path", ["/", "/staff", "/style.css", "/chat.js", "/staff.js"])
def test_pages(client, path):
    r = client.get(path)
    assert r.status_code == 200 and "default-src 'self'" in r.headers["content-security-policy"]
