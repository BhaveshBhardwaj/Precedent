import asyncio

INCIDENT = {
    "symptom": "Login takes 10 seconds, timeouts everywhere",
    "alert": "Redis connection count maxed out",
    "service": "cache-service",
}


def log(client, fix="Raised the pool limit", **changes):
    incident = client.post("/incidents", json=INCIDENT | changes).json()
    if fix:
        path = f"/incidents/{incident['id']}/root_cause"
        assert client.patch(path, json={"root_cause_and_fix": fix}).status_code == 200
    return incident


def check(client, **changes):
    return client.post("/check-precedent", json=INCIDENT | changes).json()


def test_similar_incident_is_a_precedent(client):
    log(client)
    result = check(client, symptom="Slow login", alert="Redis connection refused")
    assert result["precedent_found"]
    assert result["match_count"] == 1
    assert "Raised the pool limit" in result["past_incidents"][0]


def test_unrelated_failure_on_the_same_service_is_not(client):
    log(client)
    result = check(client, symptom="Certificate expired", alert="TLS handshake on cache-service")
    assert not result["precedent_found"]


def test_other_services_and_unsolved_incidents_are_not(client):
    log(client, fix=None)
    assert not check(client)["precedent_found"]
    log(client)
    assert not check(client, service="billing")["precedent_found"]


def test_confidence_grows_with_repeats(client):
    for _ in range(3):
        log(client)
    assert check(client)["confidence"] == "recurring"


def test_incidents_are_counted_and_sent_to_cognee(client, cognee_calls):
    log(client)
    log(client)
    services = client.get("/services").json()
    assert [(s["service"], s["incident_count"]) for s in services] == [("cache-service", 2)]
    assert [name for name, _, _ in cognee_calls].count("remember") == 4


def test_decommissioning_hides_the_service_and_keeps_history(client, cognee_calls):
    log(client)
    pattern = client.get("/services").json()[0]
    path = f"/services/{pattern['id']}/decommission"
    assert client.post(path).json()["status"] == "decommissioned"
    assert client.post(path).status_code == 400
    assert client.get("/incidents").json() == []
    assert len(client.get("/incidents", params={"include_decommissioned": True}).json()) == 1
    assert not check(client)["precedent_found"]
    assert "forget" not in [name for name, _, _ in cognee_calls]


def test_graph_links_incidents_to_fixes(client):
    log(client)
    graph = client.get("/graph").json()
    keys = {node["id"] for node in graph["nodes"]}
    assert all(e["source"] in keys and e["target"] in keys for e in graph["edges"])
    assert "resolved_by" in {e["relationship"] for e in graph["edges"]}


def test_invalid_input(client):
    assert client.post("/incidents", json=INCIDENT | {"symptom": ""}).status_code == 422
    assert client.get("/incidents/nope").status_code == 404


def test_the_readme_demo_finds_a_precedent(client):
    from seed.seed_data import seed

    asyncio.run(seed())
    before = len(client.get("/incidents").json())
    asyncio.run(seed())
    assert len(client.get("/incidents").json()) == before
    result = check(
        client,
        symptom="High latency on login",
        alert="auth-service latency > 5s for /login",
        service="auth-service",
    )
    assert result["precedent_found"]
