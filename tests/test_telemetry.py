import time

import pytest
from starlette.websockets import WebSocketDisconnect

READING = {"recorded_at": "2026-01-01T10:00:00Z", "lat": 23.8, "lon": 70.2,
           "altitude_m": 400, "battery_pct": 90}
PERIOD = {"start": "2026-01-01T00:00:00Z", "end": "2026-01-02T00:00:00Z"}


def token_of(headers):
    return headers["Authorization"].removeprefix("Bearer ")


@pytest.fixture
def owner(new_user):
    return new_user("owner")


@pytest.fixture
def drone_id(client, owner):
    return client.post("/drones", json={"name": "UAV-01"}, headers=owner).json()["id"]


def send(client, owner, drone_id, *readings):
    replies = []
    with client.websocket_connect("/ws/ingest") as ws:
        ws.send_json({"token": token_of(owner), "drone_id": drone_id})
        assert ws.receive_json() == {"type": "ready"}
        for reading in readings:
            ws.send_json(reading)
            replies.append(ws.receive_json()["type"])
    return replies


def history(client, owner, drone_id):
    time.sleep(0.6)  # tests run a batch every 0.2 s
    return client.get(f"/drones/{drone_id}/history", params=PERIOD, headers=owner).json()


def test_reading_reaches_the_database(client, owner, drone_id):
    assert send(client, owner, drone_id, READING) == ["saved"]
    assert history(client, owner, drone_id) == [READING]


def test_sending_a_reading_twice_stores_it_once(client, owner, drone_id):
    assert send(client, owner, drone_id, READING, READING) == ["saved", "saved"]
    assert len(history(client, owner, drone_id)) == 1


def test_bad_reading_is_rejected_but_the_drone_stays_connected(client, owner, drone_id):
    bad = {**READING, "lat": 999}
    assert send(client, owner, drone_id, bad, READING) == ["error", "saved"]


@pytest.mark.parametrize("case", ["bad token", "someone else's drone"])
def test_ingest_refuses(client, new_user, owner, drone_id, case):
    token = "junk" if case == "bad token" else token_of(new_user("stranger"))
    with client.websocket_connect("/ws/ingest") as ws:
        ws.send_json({"token": token, "drone_id": drone_id})
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_json()
    assert closed.value.code == 1008


def live_view(client, headers):
    with client.websocket_connect("/ws/live") as ws:
        ws.send_json({"token": token_of(headers)})
        return ws.receive_json()


def test_live_map_shows_only_your_drones_and_marks_lost_ones(client, new_user, owner, drone_id):
    send(client, owner, drone_id, READING)
    [drone] = live_view(client, owner)
    assert (drone["name"], drone["lost"]) == ("UAV-01", False)
    assert live_view(client, new_user("stranger")) == []

    time.sleep(0.7)  # tests treat 0.5 s of silence as lost
    [drone] = live_view(client, owner)
    assert drone["lost"] is True
