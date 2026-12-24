PERIOD = {"start": "2026-01-01T00:00:00Z", "end": "2026-01-02T00:00:00Z"}


def test_create_and_list_drones(client, new_user):
    user = new_user("kashish")
    created = client.post("/drones", json={"name": "UAV-01"}, headers=user)
    assert created.status_code == 201
    assert [d["name"] for d in client.get("/drones", headers=user).json()] == ["UAV-01"]
    assert client.post("/drones", json={"name": "UAV-01"}, headers=user).status_code == 409


def test_drone_routes_need_a_login(client):
    assert client.get("/drones").status_code == 401
    assert client.post("/drones", json={"name": "UAV-01"}).status_code == 401
    assert client.get("/drones/1/history", params=PERIOD).status_code == 401


def test_users_cannot_see_each_others_drones(client, new_user):
    owner, stranger = new_user("owner"), new_user("stranger")
    drone_id = client.post("/drones", json={"name": "UAV-01"}, headers=owner).json()["id"]

    assert client.get(f"/drones/{drone_id}", headers=owner).status_code == 200
    assert client.get(f"/drones/{drone_id}", headers=stranger).status_code == 404
    history = f"/drones/{drone_id}/history"
    assert client.get(history, params=PERIOD, headers=owner).status_code == 200
    assert client.get(history, params=PERIOD, headers=stranger).status_code == 404
    assert client.get("/drones", headers=stranger).json() == []


def test_history_rejects_a_backwards_period(client, new_user):
    user = new_user("kashish")
    drone_id = client.post("/drones", json={"name": "UAV-01"}, headers=user).json()["id"]
    backwards = {"start": PERIOD["end"], "end": PERIOD["start"]}
    assert client.get(f"/drones/{drone_id}/history", params=backwards, headers=user).status_code == 422
