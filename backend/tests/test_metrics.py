"""Stage 2 (5.1): a Prometheus metrics endpoint, off unless configured.

`GET /api/v1/ops/metrics` answers 404 until METRICS_TOKEN is set, then needs that token as a
bearer credential.  It reports request counts and latency by route *template* (never the raw
path, which would put ids into the label), requests in flight, and the database pool.
"""

import uuid

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings

URL = "/api/v1/ops/metrics"
TOKEN = "metrics-token-for-tests-0123456789"


@pytest.fixture
def enabled(monkeypatch: pytest.MonkeyPatch) -> dict:
    monkeypatch.setattr(get_settings(), "metrics_token", TOKEN)
    return {"Authorization": f"Bearer {TOKEN}"}


def _text(client: TestClient, headers: dict) -> str:
    response = client.get(URL, headers=headers)
    assert response.status_code == 200, response.text
    return response.text


def test_metrics_are_off_when_no_token_is_configured(client: TestClient) -> None:
    assert client.get(URL).status_code == 404
    assert client.get(URL, headers={"Authorization": f"Bearer {TOKEN}"}).status_code == 404


def test_metrics_need_the_token(client: TestClient, enabled: dict) -> None:
    assert client.get(URL).status_code == 401
    assert client.get(URL, headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get(URL, headers={"Authorization": TOKEN}).status_code == 401  # no scheme


def test_metrics_are_in_the_prometheus_text_format(client: TestClient, enabled: dict) -> None:
    response = client.get(URL, headers=enabled)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    assert "# TYPE qtesthub_http_requests_total counter" in response.text


def test_a_request_is_counted_by_method_route_and_status(client: TestClient, enabled: dict) -> None:
    client.get("/api/v1/health")
    text = _text(client, enabled)
    line = next(
        (
            ln
            for ln in text.splitlines()
            if ln.startswith("qtesthub_http_requests_total{")
            and 'route="/api/v1/health"' in ln
            and 'method="GET"' in ln
            and 'status="200"' in ln
        ),
        None,
    )
    assert line is not None, text
    assert float(line.rsplit(" ", 1)[1]) >= 1
    assert "qtesthub_http_request_duration_seconds_bucket{" in text


def test_the_route_label_is_the_template_not_the_raw_path(
    client: TestClient, enabled: dict
) -> None:
    some_id = str(uuid.uuid4())
    client.get(f"/api/v1/test-cases/{some_id}/history")  # 401: not signed in, still counted
    text = _text(client, enabled)
    assert 'route="/api/v1/test-cases/{test_case_id}/history"' in text
    assert some_id not in text


def test_an_unknown_path_gets_one_shared_label(client: TestClient, enabled: dict) -> None:
    client.get(f"/api/v1/no-such-thing-{uuid.uuid4()}")
    text = _text(client, enabled)
    assert 'route="unmatched"' in text
    assert "no-such-thing" not in text


def test_pool_and_in_flight_gauges_are_reported(client: TestClient, enabled: dict) -> None:
    client.get("/api/v1/health")
    text = _text(client, enabled)
    for name in (
        "qtesthub_db_pool_size",
        "qtesthub_db_pool_checked_out",
        "qtesthub_db_pool_overflow",
        "qtesthub_http_requests_in_flight",
    ):
        assert f"# TYPE {name} gauge" in text, name


def test_scraping_does_not_count_itself(client: TestClient, enabled: dict) -> None:
    _text(client, enabled)
    assert 'route="/api/v1/ops/metrics"' not in _text(client, enabled)


def test_a_starting_worker_removes_the_gauge_files_of_workers_that_are_gone(tmp_path) -> None:
    from app.core import ops_metrics

    for name in (
        "gauge_livesum_111.db",  # a worker that died
        "gauge_livesum_222.db",  # a worker that is still running
        "counter_111.db",  # counters are history, kept even for a dead worker
    ):
        (tmp_path / name).write_text("x")

    removed = ops_metrics.prune_dead_workers(str(tmp_path), is_alive=lambda pid: pid == 222)

    assert removed == ["gauge_livesum_111.db"]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["counter_111.db", "gauge_livesum_222.db"]


def test_pruning_without_a_shared_directory_does_nothing() -> None:
    from app.core import ops_metrics

    assert ops_metrics.prune_dead_workers(None) == []
    assert ops_metrics.prune_dead_workers("/no/such/directory/anywhere") == []
