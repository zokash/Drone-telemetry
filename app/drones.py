"""Register drones and read their history. Every route is protected."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Query
from psycopg.errors import UniqueViolation
from pydantic import AwareDatetime

from app.auth import CurrentUser
from app.db import pool
from app.models import DroneCreate, DroneOut, Reading

router = APIRouter(prefix="/drones", tags=["drones"])

DroneId = Annotated[int, Path(ge=1, le=2**63 - 1)]  # the range of a Postgres BIGINT


def find_owned_drone(drone_id: int, user_id: int) -> dict | None:
    """Ownership check: only finds the drone if it belongs to this user."""
    with pool.connection() as conn:
        return conn.execute(
            "SELECT id, name, created_at FROM drones WHERE id = %s AND owner_id = %s",
            (drone_id, user_id),
        ).fetchone()


def owned_drone_or_404(drone_id: int, user_id: int) -> dict:
    drone = find_owned_drone(drone_id, user_id)
    if drone is None:
        # 404 and not 403: a 403 would confirm that someone else's drone exists.
        raise HTTPException(404, "Drone not found")
    return drone


@router.post("", status_code=201, response_model=DroneOut)
def create_drone(body: DroneCreate, user: CurrentUser):
    # The owner comes from the token, never from the request body.
    try:
        with pool.connection() as conn:
            return conn.execute(
                "INSERT INTO drones (owner_id, name) VALUES (%s, %s) "
                "RETURNING id, name, created_at",
                (user["id"], body.name),
            ).fetchone()
    except UniqueViolation:
        raise HTTPException(409, "You already have a drone with that name")


@router.get("", response_model=list[DroneOut])
def list_drones(user: CurrentUser):
    with pool.connection() as conn:
        return conn.execute(
            "SELECT id, name, created_at FROM drones WHERE owner_id = %s ORDER BY id",
            (user["id"],),
        ).fetchall()


@router.get("/{drone_id}", response_model=DroneOut)
def get_drone(drone_id: DroneId, user: CurrentUser):
    return owned_drone_or_404(drone_id, user["id"])


@router.get("/{drone_id}/history", response_model=list[Reading])
def get_history(
    drone_id: DroneId,
    user: CurrentUser,
    start: AwareDatetime,
    end: AwareDatetime,
    limit: Annotated[int, Query(ge=1, le=10_000)] = 1000,
):
    """A drone's past route. The newest few seconds may still be in the crash log."""
    if start >= end:
        raise HTTPException(422, "start must be before end")
    owned_drone_or_404(drone_id, user["id"])
    with pool.connection() as conn:
        return conn.execute(
            """
            SELECT recorded_at, lat, lon, altitude_m, battery_pct
            FROM readings
            WHERE drone_id = %s AND recorded_at >= %s AND recorded_at < %s
            ORDER BY recorded_at
            LIMIT %s
            """,
            (drone_id, start, end, limit),
        ).fetchall()
