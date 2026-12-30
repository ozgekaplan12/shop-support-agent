"""Who decides the next step: a real model, or a script for the offline demo and the tests."""
import json
import os
import pathlib
import re
import time
import urllib.error
import urllib.request

PROMPT = (pathlib.Path(__file__).resolve().parent.parent / "prompts/agent.md").read_text(encoding="utf-8")


class ModelError(RuntimeError):
    pass


def render(ctx):
    """The chat as one text. Tool results and customer messages are data, so they sit between markers."""
    lines = [f"Today: {ctx['today']}", "Customer verified: " + ("yes" if ctx["verified"] else "no"), "", "Chat so far (between <<< and >>>):", "<<<"]
    lines += [f"{m['role']}: {m['body']}" for m in ctx["messages"]]
    lines += [">>>", "", "Your tool calls in this chat, oldest first:"]
    lines += [json.dumps({"tool": s["name"], "args": s["args"], "result": s["result"]}, default=str, ensure_ascii=False) for s in ctx["steps"]] or ["none"]
    if ctx["steps_now"] == 0:
        lines.append("None of these belong to the last customer message yet.")
    if ctx["rejected"]:
        lines += ["", "Your last reply was not sent: " + "; ".join(ctx["rejected"]) + ". Write a better one or hand off."]
    return "\n".join(lines + ["", "Next JSON object:"])


class ApiModel:
    """Any endpoint that speaks the OpenAI chat completions format: Ollama, OpenAI, a gateway or tools/claude_bridge.py."""

    def __init__(self):
        self.url = os.environ["LLM_BASE_URL"].rstrip("/") + "/chat/completions"
        self.key, self.name = os.environ.get("LLM_API_KEY", ""), os.environ["LLM_MODEL"]

    def next(self, ctx):
        body = json.dumps({"model": self.name, "temperature": 0, "response_format": {"type": "json_object"},
                           "messages": [{"role": "system", "content": PROMPT}, {"role": "user", "content": render(ctx)}]}).encode()
        for attempt in range(3):
            request = urllib.request.Request(self.url, body, {"Content-Type": "application/json", "Authorization": "Bearer " + self.key})
            try:
                with urllib.request.urlopen(request, timeout=90) as r:
                    return json.load(r)["choices"][0]["message"]["content"] or ""
            except (urllib.error.URLError, TimeoutError, ConnectionError, ValueError, KeyError, IndexError) as e:
                error = e
                if isinstance(e, urllib.error.HTTPError) and e.code < 500 and e.code != 429:
                    break
                if attempt < 2:
                    time.sleep(2 ** attempt)
        raise ModelError(str(error)[:300])


class ScriptedModel:
    """Fixed rules, NOT an AI model. It lets the demo and the tests run offline and gives the same answer every time."""
    name = "scripted-demo"
    ITEMS = {"lamp": "LAMP-01", "rug": "RUG-02", "mug": "MUG-03", "blanket": "THROW-04", "throw": "THROW-04", "chair": "CHAIR-05"}

    def next(self, ctx):
        return json.dumps(self.step(ctx), default=str)

    def step(self, ctx):
        said = [m["body"] for m in ctx["messages"] if m["role"] == "customer"]
        last, everything = said[-1].lower(), " ".join(said)
        done = {s["name"]: s["result"] for s in ctx["steps"][len(ctx["steps"]) - ctx["steps_now"]:]} if ctx["steps_now"] else {}
        order = (re.findall(r"LL-\d+", said[-1], re.I) or re.findall(r"LL-\d+", everything, re.I) or [None])[-1]
        email = (re.findall(r"[\w.+-]+@[\w-]+\.[\w.]+\w", everything) or [None])[-1]
        question = r"\b(how|when|policy|can i|window|long|do you)\b"
        about_order = bool(re.search(r"where|status|track|arrive|my order|parcel|ll-\d", last)) and not re.search(question, last) or (email and email in said[-1])
        recent = " ".join(m.lower() for m in said[-3:] if not re.search(question, m.lower()))
        wants_return = re.search(r"\b(return|send back)\b", recent) and not re.search(question, last)

        if ctx["rejected"]:
            return {"tool": "hand_off", "args": {"reason": "could not write a safe answer"}}
        if re.search(r"broken|damaged|cracked|lawyer|legal|terrible|cancel|change.*address|address.*change|wrong item", last):
            return {"tool": "hand_off", "args": {"reason": "needs a person: " + said[-1][:120]}}
        if wants_return or about_order:
            if not ctx["verified"]:
                if "verify_customer" in done:
                    if ctx["failed_checks"] >= 3:
                        return {"tool": "hand_off", "args": {"reason": "verification failed 3 times"}}
                    return {"reply": "The order number and email do not match. Could you check both and send them again?", "sources": []}
                if order and email:
                    return {"tool": "verify_customer", "args": {"order_number": order, "email": email}}
                return {"reply": "Happy to help. Please send me your order number and the email address you ordered with.", "sources": []}
            if not order:
                if "list_orders" not in done:
                    return {"tool": "list_orders", "args": {}}
                return {"reply": "Which order do you mean? " + ", ".join(f"{o['number']} ({o['status']})" for o in done["list_orders"]["orders"]), "sources": []}
            if "get_order" not in done:
                return {"tool": "get_order", "args": {"order_number": order}}
            found = done["get_order"]
            if "error" in found:
                return {"reply": "I cannot find that order in your account. Could you check the number?", "sources": []}
            if wants_return:
                return self.returning(ctx, done, found, recent)
            if found["status"] == "shipped":
                return {"reply": f"Your order {found['number']} is on its way with {found['carrier']}, tracking number {found['tracking']}. It should arrive by {found['expected_on']}.", "sources": []}
            if found["status"] == "delivered":
                return {"reply": f"Your order {found['number']} was delivered on {found['delivered_on']}.", "sources": []}
            if found["status"] == "processing":
                return {"reply": f"Your order {found['number']} is still being prepared. We expect it to arrive by {found['expected_on']}.", "sources": []}
            return {"reply": f"Your order {found['number']} was cancelled.", "sources": []}
        if "search_policies" not in done:
            return {"tool": "search_policies", "args": {"query": said[-1][:200]}}
        found = done["search_policies"]["sections"]
        if not found:
            return {"reply": "I could not find anything about that in our shop information. Would you like me to pass you to a colleague?", "sources": []}
        return {"reply": found[0]["text"], "sources": [found[0]["id"]]}

    def returning(self, ctx, done, order, recent):
        sku = next((s for word, s in self.ITEMS.items() if word in recent), None)
        item = next((i for i in order["items"] if i["sku"] == sku), None)
        if not item:
            return {"reply": "Which item would you like to return? In this order: " + ", ".join(i["name"] for i in order["items"]) + ".", "sources": []}
        reason = re.search(r"\b(because|too|does not|doesn't|don't|not)\b.*", recent)
        if not reason:
            return {"reply": f"Sure. Why would you like to return the {item['name'].lower()}?", "sources": []}
        if "request_return" not in done:
            return {"tool": "request_return", "args": {"order_number": order["number"], "sku": sku, "quantity": 1, "reason": reason.group(0)[:200]}}
        result = done["request_return"]
        if "error" in result:
            return {"reply": "I cannot open that return: " + result["error"] + ".", "sources": []}
        return {"reply": f"I have opened a return request for the {result['item'].lower()}. A colleague will check it. If it is accepted, the refund is {result['refund_if_approved']} EUR.", "sources": []}


def from_env():
    return ApiModel() if os.environ.get("LLM_BASE_URL") else ScriptedModel()
