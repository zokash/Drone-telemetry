"""Latest position of every drone, kept in memory for the live map."""

import time

from app.models import Reading


class LivePositions:
    def __init__(self, lost_after_seconds: float):
        self.lost_after_seconds = lost_after_seconds
        self._fleets: dict[int, dict[int, dict]] = {}  # owner id -> drone id -> latest

    def update(self, owner_id: int, drone: dict, reading: Reading) -> None:
        self._fleets.setdefault(owner_id, {})[drone["id"]] = {
            "id": drone["id"],
            "name": drone["name"],
            "lat": reading.lat,
            "lon": reading.lon,
            "altitude_m": reading.altitude_m,
            "battery_pct": reading.battery_pct,
            # Our own clock, because a drone's clock may be wrong.
            "seen": time.monotonic(),
        }

    def snapshot(self, owner_id: int) -> list[dict]:
        """One owner's drones, each marked lost if it has gone silent."""
        now = time.monotonic()
        result = []
        for drone in self._fleets.get(owner_id, {}).values():
            silent_for = now - drone["seen"]
            item = {key: value for key, value in drone.items() if key != "seen"}
            item["silent_seconds"] = round(silent_for, 1)
            item["lost"] = silent_for > self.lost_after_seconds
            result.append(item)
        return result
