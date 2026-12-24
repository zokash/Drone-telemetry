"""WebSockets: drones send readings in, dashboards get live positions out.

Browsers can't set an Authorization header on a WebSocket, so the client sends
its token as the first message. Putting it in the URL would leak it into logs.
"""

import asyncio
import json

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from pydantic import ValidationError

from app.auth import user_from_token
from app.drones import find_owned_drone
from app.models import Reading

router = APIRouter()

LOGIN_TIMEOUT = 5
NOT_ALLOWED = 1008  # WebSocket close code for "policy violation"
MAP_INTERVAL = 0.2  # five updates a second looks smooth enough


async def log_in(ws: WebSocket) -> tuple[dict, dict] | None:
    """Read the first message. Returns (user, message), or closes the socket."""
    try:
        message = json.loads(await asyncio.wait_for(ws.receive_text(), LOGIN_TIMEOUT))
        token = message["token"]
        user = await run_in_threadpool(user_from_token, token)
    except (asyncio.TimeoutError, ValueError, KeyError, TypeError):
        user = None
    if user is None:
        await ws.close(NOT_ALLOWED, "Log in first")
        return None
    return user, message


@router.websocket("/ws/ingest")
async def ingest(ws: WebSocket):
    """One connection per drone. First message: {"token": ..., "drone_id": ...}"""
    await ws.accept()
    try:
        login = await log_in(ws)
        if login is None:
            return
        user, message = login

        # Same ownership check as the REST routes.
        drone_id = message.get("drone_id")
        drone = None
        if type(drone_id) is int and 0 < drone_id < 2**63:
            drone = await run_in_threadpool(find_owned_drone, drone_id, user["id"])
        if drone is None:
            await ws.close(NOT_ALLOWED, "Drone not found")
            return
        await ws.send_json({"type": "ready"})

        while True:
            text = await ws.receive_text()
            try:
                reading = Reading.model_validate_json(text)
            except ValidationError:
                await ws.send_json({"type": "error", "detail": "Invalid reading"})
                continue

            # Live path: straight to memory, no waiting for disk or database.
            ws.app.state.live.update(user["id"], drone, reading)

            # History path: wait until it is on disk, then confirm to the drone.
            row = {"drone_id": drone["id"], **reading.model_dump(mode="json")}
            await ws.app.state.crash_log.append(json.dumps(row))
            await ws.send_json({"type": "saved"})
    except WebSocketDisconnect:
        pass


@router.websocket("/ws/live")
async def live(ws: WebSocket):
    """Sends the user's own drones, five times a second. First message: {"token": ...}"""
    await ws.accept()
    try:
        login = await log_in(ws)
        if login is None:
            return
        user, _ = login
        # Each dashboard has its own loop, so a slow one only slows itself.
        while True:
            await ws.send_json(ws.app.state.live.snapshot(user["id"]))
            await asyncio.sleep(MAP_INTERVAL)
    except WebSocketDisconnect:
        pass
