import httpx


def test_api_health(api_client: httpx.Client) -> None:
    r = api_client.get("/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


def test_worker_health(worker_client: httpx.Client) -> None:
    assert worker_client.get("/health").json() == {"status": "ok"}
