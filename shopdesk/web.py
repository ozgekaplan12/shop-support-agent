"""HTTP API and the two pages: the customer chat and the staff desk."""
import hmac
import os
import pathlib
import uuid
from contextlib import asynccontextmanager
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from . import agent, db, models

STATIC = pathlib.Path(__file__).resolve().parent / "static"
STAFF_KEY = os.environ.get("STAFF_KEY", "")
MESSAGES_PER_MINUTE, MESSAGES_PER_CHAT, CHATS_PER_MINUTE = 12, 80, 60


@asynccontextmanager
async def lifespan(app):
    app.state.pool = db.pool()
    db.prepare(app.state.pool)
    app.state.model = models.from_env()
    yield
    app.state.pool.close()


app = FastAPI(title="Shop support agent", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def headers(request, call_next):
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


def connection(request: Request):
    with request.app.state.pool.connection() as c:
        yield c


Db = Annotated[object, Depends(connection, scope="function")]


def staff(authorization: Annotated[str, Header()] = ""):
    if not STAFF_KEY or not hmac.compare_digest(authorization.encode(), ("Bearer " + STAFF_KEY).encode()):
        raise HTTPException(401, "wrong staff key")


class NewMessage(BaseModel):
    text: str = Field(min_length=1, max_length=2000, pattern=r"^[^\x00]*[^\s\x00][^\x00]*$")


class Decision(BaseModel):
    decision: Literal["approved", "rejected"]
    by: str = Field(min_length=1, max_length=60, pattern=r"\S")


def chat(c, session_id):
    session = c.execute("SELECT id, state, customer_id IS NOT NULL AS verified FROM sessions WHERE id = %s", (session_id,)).fetchone()
    if not session:
        raise HTTPException(404, "no such chat")
    session["messages"] = c.execute("SELECT id, role, body, sources, created_at FROM messages WHERE session_id = %s ORDER BY id", (session_id,)).fetchall()
    return session


@app.get("/health")
def health(c: Db):
    c.execute("SELECT 1")
    return {"ok": True, "model": app.state.model.name}


@app.post("/api/chats", status_code=201)
def new_chat(c: Db):
    # The random id is the customer's key to this chat, so it is treated like a password.
    if c.execute("SELECT count(*) AS n FROM sessions WHERE created_at > now() - interval '1 minute'").fetchone()["n"] >= CHATS_PER_MINUTE:
        raise HTTPException(429, "too many new chats, please wait a minute")
    return c.execute("INSERT INTO sessions DEFAULT VALUES RETURNING id").fetchone()


@app.get("/api/chats/{chat_id}")
def read_chat(chat_id: uuid.UUID, c: Db):
    return chat(c, chat_id)


@app.post("/api/chats/{chat_id}/messages")
def send_message(chat_id: uuid.UUID, message: NewMessage, c: Db):
    chat(c, chat_id)
    n = c.execute("""SELECT count(*) AS total, count(*) FILTER (WHERE created_at > now() - interval '1 minute') AS minute
                     FROM messages WHERE session_id = %s AND role = 'customer'""", (chat_id,)).fetchone()
    if n["minute"] >= MESSAGES_PER_MINUTE or n["total"] >= MESSAGES_PER_CHAT:
        raise HTTPException(429, "too many messages, please wait a little")
    agent.answer(c, app.state.model, chat_id, message.text.strip())
    return chat(c, chat_id)


@app.get("/api/staff/desk", dependencies=[Depends(staff)])
def desk(c: Db):
    return {
        "returns": c.execute("""SELECT r.id, r.quantity, r.reason, r.amount, r.status, r.created_at, r.decided_by, r.session_id, o.number, p.name AS item, cu.name AS customer
                                FROM returns r JOIN orders o ON o.id = r.order_id JOIN products p USING (sku) JOIN customers cu ON cu.id = o.customer_id
                                ORDER BY r.status <> 'pending', r.id DESC LIMIT 50""").fetchall(),
        "handoffs": c.execute("""SELECT h.id, h.reason, h.created_at, h.session_id, cu.name AS customer FROM handoffs h JOIN sessions s ON s.id = h.session_id
                                 LEFT JOIN customers cu ON cu.id = s.customer_id WHERE h.closed_at IS NULL ORDER BY h.id LIMIT 50""").fetchall(),
        "chats": c.execute("""SELECT s.id, s.state, cu.name AS customer, count(m.id) AS messages, max(m.created_at) AS last_at
                              FROM sessions s JOIN messages m ON m.session_id = s.id LEFT JOIN customers cu ON cu.id = s.customer_id
                              GROUP BY s.id, cu.name ORDER BY last_at DESC LIMIT 30""").fetchall(),
    }


@app.get("/api/staff/chats/{chat_id}", dependencies=[Depends(staff)])
def staff_chat(chat_id: uuid.UUID, c: Db):
    return chat(c, chat_id) | {"steps": c.execute("SELECT id, kind, name, args, result, created_at FROM steps WHERE session_id = %s ORDER BY id", (chat_id,)).fetchall()}


@app.post("/api/staff/returns/{return_id}", dependencies=[Depends(staff)])
def decide(return_id: int, d: Decision, c: Db):
    row = c.execute("""UPDATE returns r SET status = %s, decided_at = now(), decided_by = %s FROM order_items i JOIN products p USING (sku)
                       WHERE r.id = %s AND r.status = 'pending' AND i.order_id = r.order_id AND i.sku = r.sku
                       RETURNING r.session_id, r.amount, p.name AS item""", (d.decision, d.by.strip(), return_id)).fetchone()
    if not row:
        raise HTTPException(409, "already decided, or no such return")
    if row["session_id"]:
        text = (f"Your return of the {row['item'].lower()} is approved. The label comes by email, and {row['amount']} EUR go back to you after the item has arrived."
                if d.decision == "approved" else f"We could not approve the return of the {row['item'].lower()}. Please write here if you have questions.")
        c.execute("INSERT INTO messages (session_id, role, body) VALUES (%s, 'staff', %s)", (row["session_id"], text))
    return {"status": d.decision}


@app.post("/api/staff/chats/{chat_id}/messages", dependencies=[Depends(staff)])
def staff_message(chat_id: uuid.UUID, message: NewMessage, c: Db):
    if chat(c, chat_id)["state"] != "handed_off":
        raise HTTPException(409, "the agent still has this chat")
    c.execute("INSERT INTO messages (session_id, role, body) VALUES (%s, 'staff', %s)", (chat_id, message.text.strip()))
    return {"ok": True}


@app.post("/api/staff/chats/{chat_id}/close", dependencies=[Depends(staff)])
def close(chat_id: uuid.UUID, c: Db):
    """Gives the chat back to the agent."""
    if not c.execute("UPDATE sessions SET state = 'open' WHERE id = %s AND state = 'handed_off' RETURNING id", (chat_id,)).fetchone():
        raise HTTPException(409, "this chat is not handed off")
    c.execute("DELETE FROM handoffs WHERE session_id = %s", (chat_id,))
    return {"ok": True}


@app.exception_handler(agent.ModelError)
def model_failed(request, error):
    return JSONResponse({"detail": "the assistant is not reachable"}, 503)


PAGES = {"/": "chat.html", "/staff": "staff.html", "/style.css": "style.css", "/chat.js": "chat.js", "/staff.js": "staff.js"}
for path, name in PAGES.items():
    app.add_api_route(path, lambda name=name: FileResponse(STATIC / name), methods=["GET"])
