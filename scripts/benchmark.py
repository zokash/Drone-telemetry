"""One commit per reading, against one commit per batch.

    python scripts/benchmark.py

Uses its own table, so it never touches real data. Both runs use one connection.
"""

import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import psycopg

sys.path.insert(0, str(Path(__file__).parent.parent))
from app.config import settings  # noqa: E402

COUNT = 10_000
BATCH = 2_500  # what 500 readings/sec produces in 5 seconds
INSERT = "INSERT INTO benchmark_readings VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING"


def fresh_table(conn):
    conn.execute("DROP TABLE IF EXISTS benchmark_readings")
    conn.execute("""CREATE TABLE benchmark_readings (
        drone_id BIGINT, recorded_at TIMESTAMPTZ,
        lat FLOAT8, lon FLOAT8, altitude_m FLOAT8, battery_pct FLOAT8,
        PRIMARY KEY (drone_id, recorded_at))""")
    conn.commit()


def main():
    start = datetime.now(timezone.utc)
    rows = [(i % 50, start + timedelta(milliseconds=i), 23.8, 70.2, 400.0, 90.0)
            for i in range(COUNT)]
    with psycopg.connect(settings.database_url) as conn:
        print("synchronous_commit =", conn.execute("SHOW synchronous_commit").fetchone()[0],
              "| fsync =", conn.execute("SHOW fsync").fetchone()[0])
        slow, fast = [], []
        for _ in range(3):
            fresh_table(conn)
            began = time.perf_counter()
            for row in rows:
                conn.execute(INSERT, row)
                conn.commit()
            slow.append(COUNT / (time.perf_counter() - began))

            fresh_table(conn)
            began = time.perf_counter()
            for i in range(0, COUNT, BATCH):
                conn.cursor().executemany(INSERT, rows[i:i + BATCH])
                conn.commit()
            fast.append(COUNT / (time.perf_counter() - began))
        conn.execute("DROP TABLE benchmark_readings")
    a, b = sorted(slow)[1], sorted(fast)[1]  # median of three runs
    print(f"One commit per reading: {a:>8,.0f} readings/sec")
    print(f"One commit per batch:   {b:>8,.0f} readings/sec")
    print(f"Batching is {b / a:.1f}x faster")


if __name__ == "__main__":
    main()
