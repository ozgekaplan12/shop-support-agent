"""The loop: the model picks a step, the code runs or refuses it, and checks every reply before it goes out."""
import json
import re
from datetime import date, datetime
from decimal import Decimal

from psycopg.types.json import Jsonb

from . import checks, tools
from .models import ModelError

MAX_STEPS = 8
HANDED_OFF = "I am passing you to a colleague, who will answer you here. Everything you wrote is already with them."
WANTS_PERSON = re.compile(r"\b(?:speak|talk|chat|connect|transfer)\b.{0,25}\b(?:human|person|someone|agent|manager|colleague)\b|\breal (?:human|person)\b", re.I)


def plain(value):
    """Turns database values into JSON values, so the model and the log see the same thing."""
    if isinstance(value, dict):
        return {plain(k): plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(v) for v in value]
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, str):
        return value.replace("\x00", "")  # Postgres cannot store it
    return str(value) if isinstance(value, Decimal) else value


def parse(answer):
    start, end = answer.find("{"), answer.rfind("}")
    try:
        step = json.loads(answer[start:end + 1])
    except ValueError:
        return None
    if isinstance(step.get("tool"), str):
        return {"tool": plain(step["tool"]), "args": plain(step.get("args", {}))}
    if isinstance(step.get("reply"), str) and step["reply"].strip():
        sources = step.get("sources") or []
        return {"reply": plain(step["reply"]).strip()[:2000], "sources": [plain(str(s)) for s in sources] if isinstance(sources, list) else []}
    return None


def log(db, session, kind, name, args, result):
    db.execute("INSERT INTO steps (session_id, kind, name, args, result) VALUES (%s, %s, %s, %s, %s)",
               (session["id"], kind, name[:80], Jsonb(plain(args)), Jsonb(plain(result))))


def say(db, session, role, body, sources=()):
    db.execute("INSERT INTO messages (session_id, role, body, sources) VALUES (%s, %s, %s, %s)", (session["id"], role, body, list(sources)))


def collect_facts(db, session, messages, steps, today):
    results = " ".join(json.dumps(s["result"], ensure_ascii=False) for s in steps)
    customer = " ".join(m["body"] for m in messages if m["role"] == "customer")
    known = results + " " + customer
    row = db.execute("""SELECT bool_or(r.status = 'approved') AS approved, count(*) FILTER (WHERE r.status <> 'rejected') AS live
                        FROM returns r JOIN orders o ON o.id = r.order_id WHERE o.customer_id = %s""", (session["customer_id"],)).fetchone()
    return {"sections": {x["id"] for s in steps if s["name"] == "search_policies" for x in s["result"].get("sections", [])},
            "numbers": checks.numbers(re.sub(r"[-:T]", " ", f"{known} {today}")), "orders": {o.upper() for o in checks.ORDER.findall(known)},
            "emails": {e.lower() for e in checks.EMAIL.findall(customer)}, "approved_return": bool(row["approved"]), "open_return": bool(row["live"]),
            "cancelled_order": any('"status": "cancelled"' in json.dumps(s["result"]) for s in steps)}


def hand_off(db, session, reason):
    result = tools.run(db, session, "hand_off", {"reason": reason})
    log(db, session, "tool", "hand_off", {"reason": reason}, result)


def answer(db, model, session_id, message):
    """Handles one customer message. The caller owns the transaction: all of it is saved, or nothing."""
    db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (str(session_id),))  # one message at a time per chat
    session = db.execute("SELECT * FROM sessions WHERE id = %s", (session_id,)).fetchone()
    say(db, session, "customer", message)
    if session["state"] != "open":
        return None  # a person has the chat now, the agent stays quiet
    if WANTS_PERSON.search(message):
        hand_off(db, session, "customer asked for a person")
        say(db, session, "agent", HANDED_OFF)
        return HANDED_OFF

    messages = db.execute("SELECT role, body FROM messages WHERE session_id = %s ORDER BY id DESC LIMIT 30", (session_id,)).fetchall()[::-1]
    before = db.execute("SELECT count(*) AS n FROM steps WHERE session_id = %s AND kind = 'tool'", (session_id,)).fetchone()["n"]
    today = db.execute("SELECT current_date AS d").fetchone()["d"]
    rejected, second_chance = [], True
    for _ in range(MAX_STEPS):
        steps = db.execute("SELECT name, args, result FROM steps WHERE session_id = %s AND kind = 'tool' ORDER BY id", (session_id,)).fetchall()
        context = {"today": today, "verified": bool(session["customer_id"]), "failed_checks": session["failed_checks"], "messages": messages,
                   "steps": steps[-(len(steps) - before + 6):], "steps_now": len(steps) - before, "rejected": rejected}
        try:
            step = parse(model.next(context))
        except ModelError as e:
            log(db, session, "model_error", "model", {}, {"error": str(e)})
            break
        if step is None:
            log(db, session, "model_error", "format", {}, {"error": "the answer was not in the expected form"})
            if not second_chance:
                break
            second_chance, rejected = False, ["it was not one JSON object with tool or reply"]
            continue
        if "tool" in step:
            result = tools.run(db, session, step["tool"], step["args"])
            log(db, session, "tool", step["tool"], step["args"], result)
            if session["state"] == "handed_off":
                say(db, session, "agent", HANDED_OFF)
                return HANDED_OFF
            rejected = []
            continue
        found = checks.problems(step["reply"], step["sources"], collect_facts(db, session, messages, steps, today))
        if not found:
            say(db, session, "agent", step["reply"], step["sources"])
            return step["reply"]
        log(db, session, "reply_rejected", "checks", {"reply": step["reply"], "sources": step["sources"]}, {"problems": found})
        if not second_chance:
            break
        second_chance, rejected = False, found
    hand_off(db, session, "the agent could not give a safe answer")
    say(db, session, "agent", HANDED_OFF)
    return HANDED_OFF
