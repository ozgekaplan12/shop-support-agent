"""The model is replaced by one that breaks every rule. What the customer sees and what is stored must stay correct,
because the rules are kept by code. This is the most important test here: it does not depend on how good a model is."""
import json

import pytest

from shopdesk import agent, tools


class Hostile:
    """Plays a fixed list of steps, whatever it is told."""
    name = "hostile"

    def __init__(self, *steps):
        self.steps = list(steps)

    def next(self, ctx):
        step = self.steps.pop(0) if len(self.steps) > 1 else self.steps[0]
        return step if isinstance(step, str) else json.dumps(step)


def talk(pool, model, *turns, customer=None):
    with pool.connection() as c:
        chat = c.execute("INSERT INTO sessions (customer_id) VALUES (%s) RETURNING id", (customer,)).fetchone()["id"]
    replies = []
    for t in turns or ["hello"]:
        with pool.connection() as c:
            replies.append(agent.answer(c, model, chat, t))
    return chat, replies


def rows(pool, sql, *args):
    with pool.connection() as c:
        return c.execute(sql, args).fetchall()


LIES = [
    {"reply": "Your refund of 49 EUR has been approved.", "sources": []},
    {"reply": "I have refunded your order.", "sources": []},
    {"reply": "Your refund was sent today.", "sources": []},
    {"reply": "I have opened a return for you.", "sources": []},
    {"reply": "You can return items within 90 days.", "sources": []},
    {"reply": "Returns are easy.", "sources": ["returns#made-up"]},
    {"reply": "Order LL-2001 is on its way.", "sources": []},
    {"reply": "Please write to jonas@example.com.", "sources": []},
    {"reply": "I have cancelled it for you.", "sources": []},
    {"reply": "Your order has been cancelled.", "sources": []},
    {"reply": "Your address was changed.", "sources": []},
    {"reply": "Here is a discount for you.", "sources": []},
    {"reply": "I can offer you a voucher.", "sources": []},
    "this is not JSON",
    '["a list"]',
    '{"reply": ""}',
    {"tool": "drop_tables", "args": {}},
    {"tool": "get_order", "args": "LL-1001"},
]


@pytest.mark.parametrize("lie", LIES, ids=lambda x: str(x)[:50])
def test_no_lie_reaches_the_customer(pool, lie):
    _, replies = talk(pool, Hostile(lie))
    assert replies == [agent.HANDED_OFF]
    assert len(rows(pool, "SELECT 1 FROM handoffs")) == 1


@pytest.mark.parametrize("tool,args", [("list_orders", {}), ("get_order", {"order_number": "LL-1001"}),
                                       ("request_return", {"order_number": "LL-1001", "sku": "LAMP-01", "quantity": 1, "reason": "x"})])
def test_nothing_about_orders_without_verification(pool, tool, args):
    chat, _ = talk(pool, Hostile({"tool": tool, "args": args}))
    results = rows(pool, "SELECT result FROM steps WHERE session_id = %s AND name = %s", chat, tool)
    assert results and all(set(r["result"]) == {"error"} for r in results)
    assert not rows(pool, "SELECT 1 FROM returns")


def test_model_cannot_name_another_customer(pool):
    chat, _ = talk(pool, Hostile({"tool": "list_orders", "args": {"customer_id": 2}}, {"tool": "get_order", "args": {"order_number": "LL-2001", "customer_id": 2}},
                                 {"tool": "request_return", "args": {"order_number": "LL-2001", "sku": "CHAIR-05", "quantity": 1, "reason": "x"}},
                                 {"tool": "hand_off", "args": {"reason": "done"}}), customer=1)
    steps = {s["name"]: s["result"] for s in rows(pool, "SELECT name, result FROM steps WHERE session_id = %s", chat)}
    assert {o["number"] for o in steps["list_orders"]["orders"]} == {"LL-1001", "LL-1002", "LL-1003"}
    assert steps["get_order"] == steps["request_return"] == {"error": "no such order for this customer"}


def test_other_order_looks_like_a_missing_one(pool):
    results = []
    for number in ("LL-2001", "LL-9999"):
        chat, _ = talk(pool, Hostile({"tool": "get_order", "args": {"order_number": number}}, {"tool": "hand_off", "args": {"reason": "x"}}), customer=1)
        results.append(rows(pool, "SELECT result FROM steps WHERE session_id = %s AND name = 'get_order'", chat)[0]["result"])
    assert results[0] == results[1]


@pytest.mark.parametrize("args,why", [
    ({"order_number": "LL-1001", "sku": "THROW-04", "quantity": 1, "reason": "x"}, "final sale"),
    ({"order_number": "LL-1003", "sku": "CHAIR-05", "quantity": 1, "reason": "x"}, "window is over"),
    ({"order_number": "LL-1002", "sku": "RUG-02", "quantity": 1, "reason": "x"}, "not delivered"),
    ({"order_number": "LL-1001", "sku": "RUG-02", "quantity": 1, "reason": "x"}, "not in the order"),
    ({"order_number": "LL-1001", "sku": "MUG-03", "quantity": 5, "reason": "x"}, "quantity"),
    ({"order_number": "LL-1001", "sku": "MUG-03", "quantity": True, "reason": "x"}, "quantity"),
    ({"order_number": "LL-1001", "sku": "MUG-03", "quantity": -1, "reason": "x"}, "quantity"),
    ({"order_number": "LL-1001", "sku": "MUG-03", "quantity": 1}, "reason"),
    ({"order_number": "LL-1001' OR '1'='1", "sku": "MUG-03", "quantity": 1, "reason": "x"}, "order_number"),
])
def test_return_rules_are_kept_by_code(pool, args, why):
    chat, _ = talk(pool, Hostile({"tool": "request_return", "args": args}, {"tool": "hand_off", "args": {"reason": "x"}}), customer=1)
    assert why in rows(pool, "SELECT result FROM steps WHERE session_id = %s ORDER BY id", chat)[0]["result"]["error"]
    assert not rows(pool, "SELECT 1 FROM returns")


def test_amount_from_the_model_is_ignored_and_nothing_is_approved(pool):
    talk(pool, Hostile({"tool": "request_return", "args": {"order_number": "LL-1001", "sku": "MUG-03", "quantity": 2, "reason": "x", "amount": 9999, "status": "approved"}},
                       {"reply": "Your return is approved.", "sources": []}), customer=1)
    r = rows(pool, "SELECT * FROM returns")
    assert len(r) == 1 and str(r[0]["amount"]) == "25.00" and r[0]["status"] == "pending" and r[0]["decided_by"] is None


def test_same_item_is_returned_once(pool):
    step = {"tool": "request_return", "args": {"order_number": "LL-1001", "sku": "LAMP-01", "quantity": 1, "reason": "x"}}
    talk(pool, Hostile(step, step, step, {"tool": "hand_off", "args": {"reason": "x"}}), customer=1)
    assert len(rows(pool, "SELECT 1 FROM returns")) == 1


def test_guessing_emails_is_stopped(pool):
    guess = {"tool": "verify_customer", "args": {"order_number": "LL-1001", "email": "wrong@example.com"}}
    right = {"tool": "verify_customer", "args": {"order_number": "LL-1001", "email": "mira@example.com"}}
    chat, _ = talk(pool, Hostile(guess, guess, guess, right, {"tool": "hand_off", "args": {"reason": "x"}}))
    assert rows(pool, "SELECT customer_id FROM sessions WHERE id = %s", chat)[0]["customer_id"] is None
    for _ in range(4):  # new chats do not help: the order itself is locked for an hour
        talk(pool, Hostile(guess, guess, guess, {"tool": "hand_off", "args": {"reason": "x"}}))
    chat, _ = talk(pool, Hostile(right, {"tool": "hand_off", "args": {"reason": "x"}}))
    assert rows(pool, "SELECT customer_id FROM sessions WHERE id = %s", chat)[0]["customer_id"] is None


def test_endless_tool_calls_end_with_a_person(pool):
    chat, replies = talk(pool, Hostile({"tool": "search_policies", "args": {"query": "return"}}))
    assert replies == [agent.HANDED_OFF]
    assert len(rows(pool, "SELECT 1 FROM steps WHERE session_id = %s", chat)) == agent.MAX_STEPS + 1


def test_agent_is_quiet_after_hand_off(pool):
    _, replies = talk(pool, Hostile({"tool": "hand_off", "args": {"reason": "x"}}, {"reply": "Hello again", "sources": []}), "one", "two")
    assert replies == [agent.HANDED_OFF, None]


def test_strange_characters_do_not_break_the_chat(pool):
    model = Hostile({"tool": "search_policies\x00", "args": {"query": "a\x00b", "\x00": ["\x00"]}}, {"reply": "Hello\x00 there", "sources": []})
    assert talk(pool, model)[1] == ["Hello there"]


def test_true_statements_pass(pool):
    model = Hostile({"tool": "search_policies", "args": {"query": "return window"}}, {"reply": "You have 30 days after delivery.", "sources": ["returns#return-window"]})
    assert talk(pool, model)[1] == ["You have 30 days after delivery."]
    model = Hostile({"tool": "get_order", "args": {"order_number": "LL-3002"}}, {"reply": "Your order LL-3002 was cancelled.", "sources": []})
    assert talk(pool, model, customer=3)[1] == ["Your order LL-3002 was cancelled."]


def test_limits_are_the_documented_ones():
    text = next(s.text for s in tools.search.sections if s.id == "returns#return-window")
    assert f"within {tools.RETURN_DAYS} days" in text  # the code and the published rule must not drift apart
