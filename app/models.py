"""Shapes of the data coming in and going out."""

from datetime import datetime

from pydantic import AwareDatetime, BaseModel, Field


class UserCreate(BaseModel):
    username: str = Field(pattern=r"^[a-z0-9_]{3,30}$")
    password: str = Field(min_length=8, max_length=128)


class UserOut(BaseModel):
    id: int
    username: str


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class DroneCreate(BaseModel):
    name: str = Field(min_length=1, max_length=50, pattern=r"^[A-Za-z0-9 _-]+$")


class DroneOut(BaseModel):
    id: int
    name: str
    created_at: datetime


class Reading(BaseModel):
    recorded_at: AwareDatetime  # must include a timezone
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    altitude_m: float = Field(ge=-500, le=20_000)
    battery_pct: float = Field(ge=0, le=100)
