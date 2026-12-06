"""ADR-170 / Repository phase 6: repository analytics."""

from fastapi.testclient import TestClient

from tests.test_repository_allocation import (  # noqa: F401
    API,
    World,
    _enough_seats,
    rr,
)
from tests.test_repository_approval import R, _ok

URL = f"{R}/analytics"


def test_analytics_summarise_the_repository_and_the_allocated_work(
    client: TestClient, platform_admin: dict
) -> None:
    w = World(client, platform_admin, "Ana One", "anaone")
    cases = w.cases(4)  # four approved cases, filed under the org's default module
    w.org.case(w.admin, "Still a draft")  # a draft
    empty = _ok(w.admin.get(URL))
    assert empty["repository"]["total"] == 5
    assert empty["repository"]["by_status"]["approved"] == 4
    assert empty["repository"]["by_status"]["draft"] == 1
    assert empty["repository"]["pending_approvals"] == 0
    assert empty["repository"]["reuse"]["never_allocated"] == 4
    assert empty["allocation"]["cases"] == 0 and empty["allocation"]["pass_rate"] is None
    assert sum(d["count"] for d in empty["repository"]["domains"]) == 5
    assert empty["repository"]["health"]["score"] == 100

    detail = w.allocate(
        test_case_ids=[c["id"] for c in cases[:3]], assignment=rr("t1", "t2", world=w)
    )
    t1 = w.testers["t1"][0]
    rc = detail["items"][0]["run_case_id"]
    for s in _ok(t1.get(f"{API}/test-run-cases/{rc}/steps")):
        _ok(t1.post(f"{API}/execution-steps/{s['id']}/verdict", json={"verdict": "pass"}))

    data = _ok(w.admin.get(URL))
    alloc = data["allocation"]
    assert alloc["allocations"] == {"active": 1, "completed": 0, "cancelled": 0}
    assert alloc["cases"] == 3 and alloc["progress"]["passed"] == 1
    assert alloc["executed"] == 1 and alloc["execution_percent"] == 33
    assert alloc["pass_rate"] == 100 and alloc["unassigned"] == 0
    assert alloc["requirement_coverage"]["total"] == 3
    assert alloc["projects"][0]["cases"] == 3 and alloc["projects"][0]["passed"] == 1
    reuse = data["repository"]["reuse"]
    assert reuse["allocated_cases"] == 3 and reuse["never_allocated"] == 1
    assert reuse["reuse_rate"] == 75 and reuse["top"][0]["allocations"] == 1


def test_analytics_access_and_isolation(client: TestClient, platform_admin: dict) -> None:
    w = World(client, platform_admin, "Ana Two", "anatwo")
    w.cases(1)
    w.allocate(test_case_ids=[w.cases(1)[0]["id"]], assignment=rr("t1", world=w))
    # ADR-182: analytics are closed to a tester, who sees only their own allocations.
    assert w.testers["t1"][0].get(URL).status_code == 403
    # Another organization sees none of it.
    other = World(client, platform_admin, "Ana Three", "anathree")
    mine = _ok(other.admin.get(URL))
    assert mine["repository"]["total"] == 0 and mine["allocation"]["cases"] == 0
    # A QA Lead holds allocation.view, so the allocation half is present for them too.
    assert _ok(w.qa.get(URL))["allocation"] is not None


def test_analytics_are_cached_and_a_write_drops_the_cache_at_once(
    client: TestClient, platform_admin: dict, monkeypatch
) -> None:
    """ADR-186: a repeat is served from the cache; a new case or a new allocation shows at once."""
    from app.core import ttl_cache
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "report_cache_ttl_seconds", 30.0)
    ttl_cache.invalidate_all()
    try:
        w = World(client, platform_admin, "Ana Cache", "anacache")
        w.cases(2)
        first = _ok(w.admin.get(URL))
        assert first["repository"]["total"] == 2
        assert _ok(w.admin.get(URL)) == first  # served from the cache

        w.org.case(w.admin, "A new draft")
        assert _ok(w.admin.get(URL))["repository"]["total"] == 3  # dropped by the write

        w.allocate(test_case_ids=[w.cases(1)[0]["id"]], assignment=rr("t1", world=w))
        assert _ok(w.admin.get(URL))["allocation"]["cases"] >= 1

        other = World(client, platform_admin, "Ana Cache Two", "anacache2")
        assert _ok(other.admin.get(URL))["repository"]["total"] == 0  # never crosses tenants
    finally:
        ttl_cache.invalidate_all()
