"""What the agent can do. Permissions live here, in code, not in the prompt.

Every tool takes the customer from the session. The model cannot say who it is acting for,
so no prompt injection can make it look at, or change, another customer's data.
"""
import re
from datetime import timedelta

from . import policies

RETURN_DAYS = 30
MAX_FAILED_CHECKS = 3
MAX_FAILED_PER_HOUR = 10  # for one email or one order, over all chats
search = policies.Search()


class BadArguments(ValueError):
    pass


def text(args, name, limit=300):
    value = args.get(name)
    if not isinstance(value, str) or not value.strip():
        raise BadArguments(f"{name} is missing")
    return value.strip()[:limit]


def order_number(args):
    number = text(args, "order_number", 30).upper().lstrip("#")
    if not re.fullmatch(r"LL-\d{4,8}", number):
        raise BadArguments("order_number must look like LL-1234")
    return number


def search_policies(db, session, args):
    found = search.find(text(args, "query"))
    return {"sections": [{"id": s.id, "title": s.title, "text": s.text} for s in found]}


def verify_customer(db, session, args):
    if session["customer_id"]:
        return {"verified": True, "note": "already verified in this chat"}
    if session["failed_checks"] >= MAX_FAILED_CHECKS:
        return {"verified": False, "error": "too many failed checks, hand off to a person"}
    number, email = order_number(args), text(args, "email").lower()
    tries = db.execute("""SELECT count(*) AS n FROM steps WHERE name = 'verify_customer' AND created_at > now() - interval '1 hour'
                          AND result->>'verified' = 'false' AND (lower(args->>'email') = %s OR upper(args->>'order_number') = %s)""", (email, number)).fetchone()["n"]
    if tries >= MAX_FAILED_PER_HOUR:
        return {"verified": False, "error": "too many failed checks, hand off to a person"}
    row = db.execute("""SELECT c.id, c.name FROM orders o JOIN customers c ON c.id = o.customer_id
                        WHERE o.number = %s AND c.email = %s""", (number, email)).fetchone()
    if not row:
        db.execute("UPDATE sessions SET failed_checks = failed_checks + 1 WHERE id = %s", (session["id"],))
        session["failed_checks"] += 1
        # The same answer for a wrong number and a wrong email, so nobody can test which orders exist.
        return {"verified": False, "error": "order number and email do not match"}
    db.execute("UPDATE sessions SET customer_id = %s WHERE id = %s", (row["id"], session["id"]))
    session["customer_id"] = row["id"]
    return {"verified": True, "first_name": row["name"].split()[0]}


def list_orders(db, session, args):
    rows = db.execute("""SELECT number, status, placed_on, expected_on, delivered_on FROM orders
                         WHERE customer_id = %s ORDER BY placed_on DESC LIMIT 20""", (session["customer_id"],)).fetchall()
    return {"orders": rows}


def own_order(db, session, args):
    # An order of somebody else looks exactly like an order that does not exist.
    return db.execute("SELECT * FROM orders WHERE number = %s AND customer_id = %s", (order_number(args), session["customer_id"])).fetchone()


def get_order(db, session, args):
    order = own_order(db, session, args)
    if not order:
        return {"error": "no such order for this customer"}
    items = db.execute("""SELECT i.sku, p.name, i.quantity, i.unit_price, p.final_sale,
                                 (SELECT r.status FROM returns r WHERE r.order_id = i.order_id AND r.sku = i.sku
                                  ORDER BY r.id DESC LIMIT 1) AS return_status
                          FROM order_items i JOIN products p USING (sku) WHERE i.order_id = %s ORDER BY i.sku""", (order["id"],)).fetchall()
    keys = ("number", "status", "placed_on", "carrier", "tracking", "expected_on", "delivered_on")
    # The last day is worked out here, so the model never has to calculate with dates.
    last_day = order["delivered_on"] + timedelta(days=RETURN_DAYS) if order["status"] == "delivered" else None
    return {k: order[k] for k in keys} | {"last_day_to_return": last_day, "items": items}


def request_return(db, session, args):
    order = own_order(db, session, args)
    if not order:
        return {"error": "no such order for this customer"}
    sku, reason = text(args, "sku", 30).upper(), text(args, "reason")
    item = db.execute("""SELECT i.quantity, i.unit_price, p.name, p.final_sale FROM order_items i JOIN products p USING (sku)
                         WHERE i.order_id = %s AND i.sku = %s""", (order["id"], sku)).fetchone()
    if not item:
        return {"error": "this item is not in the order"}
    quantity = args.get("quantity", 1)
    if isinstance(quantity, bool) or not isinstance(quantity, int) or not 1 <= quantity <= item["quantity"]:
        raise BadArguments(f"quantity must be a whole number from 1 to {item['quantity']}")
    if order["status"] != "delivered":
        return {"error": "the order is not delivered yet"}
    today = db.execute("SELECT current_date AS d").fetchone()["d"]
    last_day = order["delivered_on"] + timedelta(days=RETURN_DAYS)
    if today > last_day:
        return {"error": "the return window is over", "last_day": last_day}
    if item["final_sale"]:
        return {"error": "final sale item, only a person can accept it, and only if it arrived damaged"}
    amount = item["unit_price"] * quantity  # worked out here, never by the model
    row = db.execute("""INSERT INTO returns (order_id, sku, quantity, reason, amount, session_id) VALUES (%s, %s, %s, %s, %s, %s)
                        ON CONFLICT (order_id, sku) WHERE status <> 'rejected' DO NOTHING RETURNING id""",
                     (order["id"], sku, quantity, reason, amount, session["id"])).fetchone()
    if not row:
        return {"error": "there is already a return for this item"}
    return {"return_id": row["id"], "status": "waiting for approval by a person", "item": item["name"], "quantity": quantity, "refund_if_approved": amount}


def hand_off(db, session, args):
    db.execute("INSERT INTO handoffs (session_id, reason) VALUES (%s, %s) ON CONFLICT (session_id) DO NOTHING", (session["id"], text(args, "reason")))
    db.execute("UPDATE sessions SET state = 'handed_off' WHERE id = %s", (session["id"],))
    session["state"] = "handed_off"
    return {"handed_off": True}


OPEN = {"search_policies": search_policies, "verify_customer": verify_customer, "hand_off": hand_off}
VERIFIED = {"list_orders": list_orders, "get_order": get_order, "request_return": request_return}


def run(db, session, name, args):
    """Runs one tool. Wrong names, wrong arguments and missing rights come back as an error the model can read."""
    if not isinstance(args, dict):
        return {"error": "args must be an object"}
    if name in VERIFIED and not session["customer_id"]:
        return {"error": "customer is not verified, ask for order number and email"}
    tool = OPEN.get(name) or VERIFIED.get(name)
    if not tool:
        return {"error": "unknown tool"}
    try:
        return tool(db, session, args)
    except BadArguments as e:
        return {"error": str(e)}
