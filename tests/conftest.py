import os

import pytest

URL = os.environ.get("DATABASE_URL", "postgresql://shopdesk@localhost:5432/shopdesk_test")
if not URL.split("?")[0].endswith("_test"):
    raise SystemExit("DATABASE_URL must name a database that ends with _test, the tests delete its content")
os.environ["DATABASE_URL"] = URL
os.environ["STAFF_KEY"] = "test-key"
os.environ.pop("LLM_BASE_URL", None)

from shopdesk import db  # noqa: E402


@pytest.fixture(scope="session")
def shared_pool():
    p = db.pool()
    db.prepare(p)
    yield p
    p.close()


@pytest.fixture
def pool(shared_pool):
    db.reset(shared_pool)
    return shared_pool
