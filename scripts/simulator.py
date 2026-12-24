"""Pretends to be a fleet of drones.

    python scripts/simulator.py                      # 50 drones, 10 readings/sec each
    python scripts/simulator.py --drones 5 --seconds 30
"""

import argparse
import asyncio
import json
import math
import random
import time
from datetime import datetime, timezone

import httpx
import websockets

CENTRE = (23.85, 70.20)  # empty salt desert in Kutch
GROUPS = 5


class Fleet:
    def __init__(self, url, username, password, count, rate, dropouts=False):
        self.url = url.rstrip("/")
        self.username, self.password = username, password
        self.count, self.rate, self.dropouts = count, rate, dropouts
        self.saved: list[tuple[int, str]] = []  # (drone id, time) the server confirmed
        self.waits: list[float] = []            # seconds from send to "saved"
        self.silent: set[int] = set()
        self.running = True

    def set_up(self):
        """Register or log in, and create any drones that don't exist yet."""
        with httpx.Client(base_url=self.url, timeout=30) as http:
            account = {"username": self.username, "password": self.password}
            http.post("/auth/register", json=account)  # 409 if it already exists
            reply = http.post("/auth/login", data=account)
            reply.raise_for_status()
            self.token = reply.json()["access_token"]
            http.headers["Authorization"] = f"Bearer {self.token}"

            existing = {d["name"]: d["id"] for d in http.get("/drones").json()}
            self.drone_ids = []
            for n in range(1, self.count + 1):
                name = f"UAV-{n:02d}"
                if name not in existing:
                    reply = http.post("/drones", json={"name": name})
                    reply.raise_for_status()
                    existing[name] = reply.json()["id"]
                self.drone_ids.append(existing[name])

    def reading(self, index, started):
        """Each group circles its own centre, with its drones spread around it."""
        t = time.time() - started
        group, place = index % GROUPS, index // GROUPS
        around = 2 * math.pi * group / GROUPS
        lat = CENTRE[0] + 0.10 * math.sin(around) + 0.03 * math.sin(t / 25 + group)
        lon = CENTRE[1] + 0.16 * math.cos(around) + 0.04 * math.cos(t / 25 + group)
        lat += 0.012 * math.sin(place * 0.65) + random.gauss(0, 0.0001)
        lon += 0.012 * math.cos(place * 0.65) + random.gauss(0, 0.0001)
        return {
            "recorded_at": datetime.now(timezone.utc).isoformat(),
            "lat": lat,
            "lon": lon,
            "altitude_m": 400 + 40 * group + 10 * math.sin(t / 6 + index),
            "battery_pct": max(0, 100 - t / 60 - index * 0.7),
        }

    async def fly(self, index):
        drone_id, started = self.drone_ids[index], time.time()
        await asyncio.sleep(random.random() / self.rate)  # don't all send at once
        unconfirmed = None
        while self.running:
            try:
                socket_url = self.url.replace("http", "ws", 1) + "/ws/ingest"
                async with websockets.connect(socket_url) as ws:
                    await ws.send(json.dumps({"token": self.token, "drone_id": drone_id}))
                    await ws.recv()  # "ready"
                    next_send = time.perf_counter()
                    while self.running:
                        if index in self.silent:
                            await asyncio.sleep(0.2)
                            next_send = time.perf_counter()
                            continue
                        # After a reconnect, resend the reading that was never
                        # confirmed. If it did arrive, the server drops the copy.
                        unconfirmed = unconfirmed or self.reading(index, started)
                        sent = time.perf_counter()
                        await ws.send(json.dumps(unconfirmed))
                        if json.loads(await ws.recv())["type"] != "saved":
                            raise RuntimeError("Server rejected a reading")
                        self.waits.append(time.perf_counter() - sent)
                        self.saved.append((drone_id, unconfirmed["recorded_at"]))
                        unconfirmed = None
                        next_send += 1 / self.rate
                        await asyncio.sleep(max(0, next_send - time.perf_counter()))
            except websockets.ConnectionClosed as error:
                if error.rcvd and error.rcvd.code == 1008:
                    raise SystemExit(f"Refused by server: {error.rcvd.reason}")
                await asyncio.sleep(1)
            except (OSError, websockets.InvalidHandshake, asyncio.TimeoutError):
                await asyncio.sleep(1)

    async def lose_contact_sometimes(self):
        while self.running:
            await asyncio.sleep(8)
            index = random.randrange(self.count)
            self.silent.add(index)
            await asyncio.sleep(8)
            self.silent.discard(index)

    async def report(self):
        before = 0
        while self.running:
            await asyncio.sleep(5)
            print(f"{(len(self.saved) - before) / 5:.0f} readings/sec saved", flush=True)
            before = len(self.saved)

    async def run(self, seconds=None, report=True):
        jobs = [asyncio.create_task(self.fly(i)) for i in range(self.count)]
        extra = []
        if self.dropouts:
            extra.append(asyncio.create_task(self.lose_contact_sometimes()))
        if report:
            extra.append(asyncio.create_task(self.report()))
        if seconds:
            await asyncio.sleep(seconds)
            self.running = False
        await asyncio.gather(*jobs)
        for task in extra:
            task.cancel()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--username", default="demo")
    parser.add_argument("--password", default="demo-pass-123", help="local demo only")
    parser.add_argument("--drones", type=int, default=50)
    parser.add_argument("--rate", type=float, default=10, help="readings/sec per drone")
    parser.add_argument("--seconds", type=float, help="stop after this long")
    args = parser.parse_args()

    fleet = Fleet(args.url, args.username, args.password, args.drones, args.rate, True)
    for attempt in range(20):  # the server may still be starting
        try:
            fleet.set_up()
            break
        except httpx.TransportError:
            time.sleep(1)
    else:
        raise SystemExit(f"No server at {args.url}")
    print(f"Flying {args.drones} drones. Press Ctrl+C to stop.", flush=True)
    try:
        asyncio.run(fleet.run(args.seconds))
    except KeyboardInterrupt:
        pass
    waits = sorted(fleet.waits)
    if waits:
        print(f"{len(fleet.saved)} readings saved. Time to confirm: "
              f"median {waits[len(waits) // 2] * 1000:.0f} ms, "
              f"95th percentile {waits[int(len(waits) * 0.95)] * 1000:.0f} ms")


if __name__ == "__main__":
    main()
