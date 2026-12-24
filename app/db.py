"""Postgres connection pool and table setup."""

from pathlib import Path

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.config import settings

# "with pool.connection() as conn" commits at the end of the block,
# or rolls back if an exception is raised inside it.
pool = ConnectionPool(
    settings.database_url,
    min_size=1,
    max_size=10,
    timeout=5,
    open=False,
    kwargs={"row_factory": dict_row, "connect_timeout": 5},
    check=ConnectionPool.check_connection,  # replace connections Postgres has dropped
)


def create_tables() -> None:
    schema = (Path(__file__).parent / "schema.sql").read_text()
    with pool.connection() as conn:
        conn.execute(schema)
