import os
import pathlib

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

HERE = pathlib.Path(__file__).resolve().parent
URL = os.environ.get("DATABASE_URL", "postgresql://shopdesk@localhost:5432/shopdesk")


def pool(url=URL):
    return ConnectionPool(url, min_size=1, max_size=10, kwargs={"row_factory": dict_row}, open=True)


def prepare(p):
    """Creates the tables, and the fictional shop if there is none yet."""
    with p.connection() as db:
        db.execute("SELECT pg_advisory_xact_lock(727001)")
        db.execute((HERE / "schema.sql").read_text())
        if not db.execute("SELECT 1 FROM products LIMIT 1").fetchone():
            db.execute((HERE / "seed.sql").read_text())


def reset(p):
    with p.connection() as db:
        db.execute((HERE / "seed.sql").read_text())
