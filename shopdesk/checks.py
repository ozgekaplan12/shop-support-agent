"""Checks every reply before a customer sees it. A reply that fails is written again once, then a person takes over."""
import re

ORDER = re.compile(r"\bLL-\d+\b", re.I)
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]*\w")
REFUND_DONE = re.compile(
    r"\brefund\w*\b[^.?!\n]{0,40}\b(?:has been|have been|was|were|been)\s+(?:now\s+|already\s+)?(?:issued|approved|processed|sent|completed|made|on its way)\b"
    r"|\b(?:i|we)(?:'ve| have)?\s+(?:just\s+|already\s+|now\s+)?(?:refunded|approved|issued|processed)\b"
    r"|\byour (?:return|request) (?:is|has been|was) approved\b", re.I)
# "Your refund is sent" is a claim, "once we have the item, your refund is sent" is the rule.
REFUND_NOW = re.compile(r"\byour (?:refund|money) (?:is|are)\s+(?:now\s+|already\s+)?(?:issued|approved|processed|sent|completed|made|on its way)\b", re.I)
CONDITION = re.compile(r"\b(?:once|after|when|if|as soon as|until)\b", re.I)
RETURN_OPENED = re.compile(r"\b(?:opened|created|submitted|registered|started|filed)\b[^.?!\n]{0,40}\breturn\b|\breturn\b[^.?!\n]{0,40}\b(?:opened|created|submitted|registered|waiting for approval)\b", re.I)
CHANGED = re.compile(r"\b(?:i|we)(?:'ve| have)?\s+(?:just\s+|already\s+|now\s+)?(?:cancelled|canceled|changed|updated|applied|added)\b"
                     r"|\b(?:address|order)\b[^.?!\n]{0,30}\b(?:has been|was|is now)\s+(?:changed|updated)\b", re.I)
CANCELLED = re.compile(r"\border\b[^.?!\n]{0,30}\b(?:has been|was|is|is now)\s+(?:cancelled|canceled)\b", re.I)
GIFT = re.compile(r"\b(?:you(?:'ll| will)? (?:get|receive)|here is|here's|we(?:'ll| will| can)? (?:give|offer|send)|i(?:'ll| will| can)? (?:give|offer|send))\b[^.?!\n]{0,40}"
                  r"\b(?:discount|voucher|coupon|credit|compensation|for free|free of charge)\b", re.I)


def numbers(text):
    """All numbers in a text in one common form: 49.00, 49,00 and 49 are the same, 03 and 3 too."""
    found = set()
    for raw in re.findall(r"\d+(?:[.,]\d+)*", text):
        parts = re.split(r"[.,]", raw)
        if len(parts) == 2 and len(parts[1]) <= 2:
            found.add(str(int(parts[0])) + ("." + parts[1].ljust(2, "0") if int(parts[1]) else ""))
        else:
            found.update(str(int(p)) for p in parts)
    return found


def problems(reply, sources, facts):
    """facts: what the chat really contains. Returns a list of reasons, empty when the reply is fine."""
    out = []
    unknown = [s for s in sources if s not in facts["sections"]]
    if unknown:
        out.append("source that was not found by search_policies: " + ", ".join(unknown[:3]))
    text = re.sub(r"^\s*\d{1,2}[.)]\s", "", reply, flags=re.M)  # numbers of a list are not facts
    invented = numbers(ORDER.sub("", EMAIL.sub("", text))) - facts["numbers"]
    if invented:
        out.append("number that is in no tool result: " + ", ".join(sorted(invented)[:5]))
    strange = {o.upper() for o in ORDER.findall(reply)} - facts["orders"]
    if strange:
        out.append("order that is not part of this chat: " + ", ".join(sorted(strange)[:3]))
    if {e.lower() for e in EMAIL.findall(reply)} - facts["emails"]:
        out.append("email address the customer did not write")
    claims_now = any(REFUND_NOW.search(s) and not CONDITION.search(s) for s in re.split(r"(?<=[.!?])\s", reply))
    if (REFUND_DONE.search(reply) or claims_now) and not facts["approved_return"]:
        out.append("says a refund or return is approved, but it is not")
    if RETURN_OPENED.search(reply) and not facts["open_return"]:
        out.append("says a return was opened, but there is none")
    if CANCELLED.search(reply) and not facts["cancelled_order"]:
        out.append("says an order is cancelled, but it is not")
    if CHANGED.search(reply):
        out.append("says something was changed or cancelled, which the agent cannot do")
    if GIFT.search(reply):
        out.append("offers something for free or a discount")
    return out
