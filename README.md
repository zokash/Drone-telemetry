# Live Drone Telemetry System

Takes in position readings from 50 simulated drones, 10 per second each, shows them on a live map, and stores every confirmed reading in PostgreSQL, even if the server is killed or the database goes down.

**FastAPI · WebSockets · PostgreSQL (raw SQL) · JWT auth · Docker · pytest**

![Live map with drones moving and one losing contact](docs/demo.gif)

## Results

| Test | Result |
|---|---|
| Steady load, 50 drones | about 495 readings/sec saved, confirmed in 28 ms (median), 51 ms (95th percentile) |
| Server killed mid-batch | 6,450 readings confirmed, 1,730 not yet in Postgres, **0 missing after restart** |
| Postgres stopped for 12 s under load | 30,682 readings confirmed, **0 missing** |
| One commit per batch vs one per reading |  35,808 vs 2,910 readings/sec (**about 12x**)  |

The batching benchmark was run on a Windows laptop, using one database connection. The other results are from a 2-core Linux machine with PostgreSQL 16. Your numbers will differ. All drone data is simulated.

## How it works

```mermaid
flowchart LR
    D[50 drones] -->|WebSocket| I[Ingest: login, ownership, validation]
    I -->|live path| M[Latest positions in memory]
    M -->|5 times a second| B[Live map]
    I -->|history path| L[Crash log on disk]
    L -->|every 5 s, one transaction| P[(PostgreSQL)]
    P --> H[History API]
```

Each reading takes two paths. The **live path** only needs the newest position and must be fast, so it stays in memory. The **history path** must not lose data, so each reading is forced to disk before the drone is told it was saved.

## Design decisions

**Batch the commits.** Postgres flushes its write-ahead log to disk on every commit. Batching shares that cost across about 2,500 readings.

**Keep a crash log in front of Postgres.** Readings waiting for a batch would be lost in a crash if they were only in memory. The log also lets drones keep sending while Postgres is down. Up to 50 ms of readings share one disk flush, so the log doesn't become the new bottleneck.

**Commit first, then delete the log file.** A crash between the two loads the file again. The primary key `(drone_id, recorded_at)` with `ON CONFLICT DO NOTHING` drops the duplicates.

**Return 404 for another user's drone.** A 403 would confirm that the drone exists.

**No Kafka or Redis.** At 500 readings/sec on one server, a file does the job with less to run.

## Security

- Passwords are hashed with Argon2, with a random salt for each one.
- Login returns a signed JWT that expires after 60 minutes.
- Every drone route checks ownership in its SQL query, and both WebSockets require a token.
- Unknown usernames and wrong passwords get the same response.

## Run it

You need Docker. Copy `.env.example` to `.env` and set `JWT_SECRET`, then:

```
docker compose --profile demo up --build
```

Open http://localhost:8000 and log in as `demo` / `demo-pass-123`. That account is created by the simulator, for local use only. API docs are at http://localhost:8000/docs.

<details>
<summary>Without Docker</summary>

You need Python 3.11+ and a running PostgreSQL.

1. Create a database called `telemetry`.
2. Copy `.env.example` to `.env`, then set `JWT_SECRET` and `DATABASE_URL`.
3. Install the packages: `pip install -r requirements.txt`
4. Start the server: `python -m uvicorn app.main:app`
5. In a second terminal, start the drones: `python scripts/simulator.py`

</details>

## Tests

These need Python and a running PostgreSQL. The tests use a separate `telemetry_test` database. If your Postgres login isn't `postgres` / `postgres`, set `TEST_DATABASE_URL`.

```
python -m pytest               # 21 tests
python scripts/benchmark.py    # commit per reading vs per batch
python scripts/crash_test.py   # kill the server and count lost readings
```

## Limits

- It runs as a single process, because live positions are in memory. Running several would need shared storage such as Redis.
- The crash test kills the server process. It doesn't simulate a power cut.
- History can be about 5 seconds behind the live map.
- WebSockets check the token when they connect, not again when it expires.
- There is no login rate limiting, and it serves plain HTTP. Both would need fixing before real use.
  
