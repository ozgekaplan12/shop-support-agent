"""The shop's rules: Markdown files, split by heading and searched with BM25. No index server, no embeddings."""
import math
import pathlib
import re
from collections import Counter
from dataclasses import dataclass

FOLDER = pathlib.Path(__file__).resolve().parent.parent / "policies"
STOP = set("a an and any are as at be by can could do does for from get how i if in is it item items long many me my of on "
           "or our something have has had after before please the there this to we what when which will with you your".split())
# Words customers use for the words in the rules.
SAME = {"refunds": "refund", "money": "refund", "back": "refund", "returning": "return", "returned": "return", "returns": "return",
        "ship": "delivery", "shipping": "delivery", "deliver": "delivery", "delivered": "delivery", "delivering": "delivery",
        "broken": "damaged", "defective": "damaged", "guarantee": "warranty", "pay": "payment", "paypal": "payment",
        "swap": "exchange", "exchanges": "exchange", "coupon": "discount", "voucher": "discount", "washing": "dishwasher",
        "cancelled": "cancel", "cancelling": "cancel", "costs": "cost", "fee": "cost", "price": "cost", "sale": "clearance",
        "countries": "country", "mugs": "mug", "rugs": "rug", "lamps": "lamp", "days": "day", "codes": "code",
        **dict.fromkeys("france belgium spain italy poland switzerland sweden denmark uk england usa turkey abroad".split(), "country")}


@dataclass(frozen=True)
class Section:
    id: str
    title: str
    text: str


def words(text):
    return [SAME.get(w, w) for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOP]


def load(folder=FOLDER):
    sections = []
    for file in sorted(folder.glob("*.md")):
        for part in re.split(r"^## ", file.read_text(encoding="utf-8"), flags=re.M)[1:]:
            title, _, text = part.partition("\n")
            slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
            sections.append(Section(f"{file.stem}#{slug}", title.strip(), text.strip()))
    return sections


class Search:
    def __init__(self, sections=None):
        self.sections = sections if sections is not None else load()
        self.bags = [Counter(words(s.title) * 2 + words(s.text)) for s in self.sections]  # a title word counts double
        self.average = sum(sum(b.values()) for b in self.bags) / max(len(self.bags), 1)
        self.frequency = Counter(w for b in self.bags for w in b)

    def find(self, query, limit=3):
        scored = []
        for section, bag in zip(self.sections, self.bags):
            score, size = 0.0, sum(bag.values())
            for w in set(words(query)):
                if w in bag:
                    rare = math.log(1 + (len(self.bags) - self.frequency[w] + 0.5) / (self.frequency[w] + 0.5))
                    score += rare * bag[w] * 2.2 / (bag[w] + 1.2 * (0.25 + 0.75 * size / self.average))
            if score > 0:
                scored.append((score, section))
        scored.sort(key=lambda x: (-x[0], x[1].id))
        return [s for score, s in scored[:limit] if score >= scored[0][0] * 0.35]
