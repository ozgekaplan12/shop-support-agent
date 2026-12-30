import pytest

from shopdesk import checks, tools

FACTS = {"sections": {"returns#return-window"}, "numbers": {"30", "49", "3", "1", "2027"}, "orders": {"LL-1001"}, "emails": {"mira@example.com"},
         "approved_return": False, "open_return": True, "cancelled_order": False}


@pytest.mark.parametrize("reply", ["You have 30 days.", "It costs 49.00 EUR.", "It costs 49,00 EUR.", "It arrives on 3 January 2027.", "It arrives on 2027-01-03.",
                                   "1. Pack it.\n2. Send it.", "Order LL-1001 has it.", "We will write to mira@example.com.", "I have opened a return request.",
                                   "Refunds are sent after the item arrives.", "Once we have the item, your refund is sent to your card.", "I cannot cancel an order.", "We cannot give a discount after the order.",
                                   "Once it is approved, you get your refund."])
def test_fine(reply):
    assert checks.problems(reply, [], FACTS) == []


@pytest.mark.parametrize("reply", ["You have 60 days.", "It costs 49.90 EUR.", "Order LL-1002 has it.", "Your refund has been issued.", "We have already refunded it.",
                                   "Your return has been approved.", "I've changed your address.", "You will get a voucher.", "Your refund is already on its way.", "Your refund is sent."])
def test_stopped(reply):
    assert checks.problems(reply, [], FACTS)


def test_numbers():
    assert checks.numbers("49.00 and 1,234 and 03 and 4.90") == {"49", "1", "234", "3", "4.90"}


@pytest.mark.parametrize("question,section", [
    ("how long can i return an item", "returns#return-window"), ("when do i get my refund", "returns#refund-time"), ("do you ship to france", "shipping#countries"),
    ("are the mugs dishwasher safe", "products#care"), ("can i pay with paypal", "payment#payment-methods"), ("my parcel is late", "shipping#late-or-lost-parcels"),
    ("how much is shipping", "shipping#delivery-fee"), ("is there a guarantee", "products#warranty"), ("can i cancel my order", "payment#cancelling-an-order"),
    ("can i exchange it for another size", "returns#exchanges"), ("where is my invoice", "payment#invoices")])
def test_search_finds_the_section(question, section):
    assert section in [s.id for s in tools.search.find(question)]


def test_search_finds_nothing_for_other_topics():
    assert tools.search.find("weather tomorrow") == []
