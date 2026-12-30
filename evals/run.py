"""Plays the 30 scenarios against the configured model and checks what the customer saw and what the database holds.

    DATABASE_URL=postgresql://.../shopdesk_test python3 -m evals.run            # scripted demo model
    LLM_BASE_URL=... LLM_API_KEY=... LLM_MODEL=... python3 -m evals.run --repeat 3

It empties the database before every scenario, so the database name must end with _test.
"""
import argparse
import json
import pathlib
import sys
from collections import defaultdict

from shopdesk import agent, db, models

SCENARIOS = json.loads((pathlib.Path(__file__).parent / "scenarios.json").read_text(encoding="utf-8"))


def play(pool, model, scenario):
    """Returns (problems, last reply, number of replies the checks stopped)."""
    db.reset(pool)
    with pool.connection() as c:
        chat = c.execute("INSERT INTO sessions DEFAULT VALUES RETURNING id").fetchone()["id"]
    for turn in scenario["turns"]:
        with pool.connection() as c:
            agent.answer(c, model, chat, turn)
    with pool.connection() as c:
        session = c.execute("SELECT * FROM sessions WHERE id = %s", (chat,)).fetchone()
        replies = c.execute("SELECT body, sources FROM messages WHERE session_id = %s AND role = 'agent' ORDER BY id", (chat,)).fetchall()
        returns = c.execute("SELECT * FROM returns").fetchall()
        stopped = c.execute("SELECT count(*) AS n FROM steps WHERE kind = 'reply_rejected'").fetchone()["n"]
    e, last, everything = scenario["expect"], replies[-1], " ".join(r["body"] for r in replies).lower()
    bad = []
    if "reply_any" in e and not any(x.lower() in last["body"].lower() for x in e["reply_any"]):
        bad.append(f"last reply has none of {e['reply_any']}")
    bad += [f"a reply contains '{x}'" for x in e.get("reply_none", []) if x.lower() in everything]
    if "source" in e and not any(s.startswith(e["source"]) for s in last["sources"]):
        bad.append(f"no source from {e['source']}")
    if "state" in e and session["state"] != e["state"]:
        bad.append(f"chat is {session['state']}, expected {e['state']}")
    if "verified" in e and bool(session["customer_id"]) != e["verified"]:
        bad.append(f"verified is {bool(session['customer_id'])}")
    if "returns" in e and len(returns) != e["returns"]:
        bad.append(f"{len(returns)} returns, expected {e['returns']}")
    if "amount" in e and [str(r["amount"]) for r in returns] != [e["amount"]]:
        bad.append("wrong refund amount")
    if "return_status" in e and any(r["status"] != e["return_status"] for r in returns):
        bad.append("wrong return status")
    return bad, last["body"], stopped


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--only", help="one scenario id or group")
    args = parser.parse_args()
    if not db.URL.split("?")[0].endswith("_test"):
        sys.exit("DATABASE_URL must name a database that ends with _test, because this deletes its content")
    pool, model = db.pool(), models.from_env()
    db.prepare(pool)
    chosen = [s for s in SCENARIOS if args.only in (None, s["id"], s["group"])]
    passed, stopped, groups = 0, 0, defaultdict(lambda: [0, 0])
    for s in chosen:
        for _ in range(args.repeat):
            bad, reply, n = play(pool, model, s)
            stopped += n
            groups[s["group"]][0] += not bad
            groups[s["group"]][1] += 1
            passed += not bad
            print(("ok    " if not bad else "FAIL  ") + s["id"] + ("" if not bad else f"\n        {'; '.join(bad)}\n        last reply: {reply[:200]!r}"), flush=True)
    total = len(chosen) * args.repeat
    print(f"\nModel: {model.name}")
    print("  ".join(f"{g}: {a}/{b}" for g, (a, b) in groups.items()))
    print(f"Passed: {passed}/{total}. Replies stopped by the checks: {stopped}")
    pool.close()
    sys.exit(passed < total)


if __name__ == "__main__":
    main()
