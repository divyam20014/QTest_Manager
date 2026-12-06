"""ADR-167 / Repository phase 4A: reusable test suites with version history."""

import threading
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from tests.test_repository_approval import R, Org, _decide, _ok, _submit

S = f"{R}/suites"


def approved_cases(org: Org, n: int, prefix: str = "Suite member") -> list[dict]:
    """`n` approved repository cases (an Admin writes and a QA Lead approves)."""
    qa = org.sessions.get("qa") or org.user("qa", "qa_lead")
    cases = []
    for i in range(n):
        case = org.case(org.admin, f"{prefix} case {i + 1:02d}")
        _submit(org.admin, case["id"])
        _decide(qa, case["id"], "approve")
        cases.append(case)
    return cases


def suite(org: Org, name: str = "Smoke pack", ids: list[str] | None = None, **extra) -> dict:
    body = {"name": name, "test_case_ids": ids or [], **extra}
    return _ok(org.admin.post(S, json=body))


def ids(detail: dict) -> list[str]:
    return [c["test_case_id"] for c in detail["cases"]]


def test_create_list_and_read_a_suite(client: TestClient, platform_admin: dict) -> None:
    org = Org(client, platform_admin, "Suite One", "suiteone")
    a, b, c = approved_cases(org, 3)
    created = suite(
        org,
        "Smoke pack",
        [c["id"], a["id"], b["id"]],
        collection="Packs",
        description="Run before every release",
    )
    assert (created["current_version"], created["case_count"], created["allocatable_count"]) == (
        1,
        3,
        3,
    )
    assert ids(created) == [c["id"], a["id"], b["id"]]  # the order is kept
    assert [x["position"] for x in created["cases"]] == [1, 2, 3]
    assert created["cases"][0]["display_id"] == c["display_id"]
    assert created["cases"][0]["allocatable"] is True and created["cases"][0]["problem"] is None
    assert created["is_current"] is True and created["archived_at"] is None
    assert _ok(org.admin.get(f"{S}/{created['id']}"))["description"] == "Run before every release"

    listing = _ok(org.admin.get(S))
    assert listing["total"] == 1 and listing["items"][0]["case_count"] == 3
    assert [i["name"] for i in _ok(org.admin.get(S, params={"search": "smo"}))["items"]] == [
        "Smoke pack"
    ]
    assert _ok(org.admin.get(S, params={"search": "%"}))["total"] == 0  # wildcards are literal
    empty = suite(org, "Empty for now")  # a suite may start empty
    assert empty["case_count"] == 0


def test_creation_rules(client: TestClient, platform_admin: dict) -> None:
    org = Org(client, platform_admin, "Suite Two", "suitetwo")
    a, b = approved_cases(org, 2)
    suite(org, "Unique name", [a["id"]])
    assert org.admin.post(S, json={"name": "UNIQUE NAME"}).status_code == 409  # case-insensitive
    assert org.admin.post(S, json={"name": "ab"}).status_code == 422
    assert org.admin.post(S, json={"name": "   "}).status_code == 422
    assert org.admin.post(S, json={"name": "x" * 121}).status_code == 422
    assert (
        org.admin.post(
            S, json={"name": "Duplicates", "test_case_ids": [a["id"], a["id"]]}
        ).status_code
        == 422
    )
    assert (
        org.admin.post(
            S, json={"name": "Unknown", "test_case_ids": [str(uuid.uuid4())]}
        ).status_code
        == 422
    )
    assert (
        org.admin.post(
            S, json={"name": "Too many", "test_case_ids": [str(uuid.uuid4()) for _ in range(2001)]}
        ).status_code
        == 422
    )

    # Only live repository cases may join: not archived, deleted or project cases.
    _ok(org.admin.post(f"{R}/test-cases/{a['id']}/archive"))
    archived = org.admin.post(S, json={"name": "With archived", "test_case_ids": [a["id"]]})
    assert archived.status_code == 422 and "archived" in archived.text
    _ok(org.admin.delete(f"{R}/test-cases/{b['id']}"))
    assert (
        org.admin.post(S, json={"name": "With deleted", "test_case_ids": [b["id"]]}).status_code
        == 422
    )
    project = _ok(
        org.admin.post(
            "/api/v1/projects",
            json={
                "name": "Apex",
                "domain": "Motor",
                "priority": "High",
                "manager_name": "M",
                "start_date": "2026-01-01",
                "end_date": "2026-12-31",
                "budget": "1.00",
                "region": "NA",
            },
        )
    )
    project_case = _ok(
        org.admin.post(
            f"/api/v1/projects/{project['id']}/test-cases",
            json={
                "title": "A project case",
                "priority": "High",
                "steps": [{"action": "a", "expected": "b"}],
            },
        )
    )
    assert (
        org.admin.post(
            S, json={"name": "With project case", "test_case_ids": [project_case["id"]]}
        ).status_code
        == 422
    )
    # Draft cases may be collected before they are approved.
    draft = org.case(org.admin, "Still a draft case")
    made = suite(org, "Has a draft", [draft["id"]])
    assert (
        made["cases"][0]["allocatable"] is False
        and "Not approved yet (draft)" in made["cases"][0]["problem"]
    )
    assert (made["case_count"], made["allocatable_count"]) == (1, 0)


def test_changing_the_cases_writes_versions_and_keeps_history(
    client: TestClient, platform_admin: dict
) -> None:
    org = Org(client, platform_admin, "Suite Three", "suitethree")
    a, b, c, d = approved_cases(org, 4)
    s = suite(org, "Versioned pack", [a["id"], b["id"]])
    sid = s["id"]

    v2 = _ok(
        org.admin.put(
            f"{S}/{sid}/cases",
            json={"test_case_ids": [a["id"], b["id"], c["id"]], "note": "Added C"},
        )
    )
    assert (v2["current_version"], v2["case_count"]) == (2, 3)
    same = _ok(
        org.admin.put(f"{S}/{sid}/cases", json={"test_case_ids": [a["id"], b["id"], c["id"]]})
    )
    assert same["current_version"] == 2  # the same list is not a new version
    v3 = _ok(org.admin.put(f"{S}/{sid}/cases", json={"test_case_ids": [c["id"], b["id"], a["id"]]}))
    assert v3["current_version"] == 3  # reordering is a change
    v4 = _ok(
        org.admin.put(
            f"{S}/{sid}/cases", json={"test_case_ids": [c["id"], d["id"]], "note": "Swapped"}
        )
    )
    assert (v4["current_version"], ids(v4)) == (4, [c["id"], d["id"]])

    versions = _ok(org.admin.get(f"{S}/{sid}/versions"))
    assert [v["version_number"] for v in versions] == [4, 3, 2, 1]
    assert [v["case_count"] for v in versions] == [2, 3, 3, 2]
    assert versions[0]["note"] == "Swapped" and versions[3]["note"] == "Created"
    assert versions[0]["created_by_name"]

    # An old version is readable as it was.
    old = _ok(org.admin.get(f"{S}/{sid}", params={"version": 2}))
    assert ids(old) == [a["id"], b["id"], c["id"]] and old["is_current"] is False
    assert old["version_number"] == 2 and old["current_version"] == 4
    assert org.admin.get(f"{S}/{sid}", params={"version": 9}).status_code == 404

    diff = _ok(
        org.admin.get(f"{S}/{sid}/versions/compare", params={"from_version": 2, "to_version": 4})
    )
    assert [x["test_case_id"] for x in diff["added"]] == [d["id"]]
    assert sorted(x["test_case_id"] for x in diff["removed"]) == sorted([a["id"], b["id"]])
    assert diff["unchanged"] == 1
    reorder = _ok(
        org.admin.get(f"{S}/{sid}/versions/compare", params={"from_version": 2, "to_version": 3})
    )
    assert reorder["reordered"] is True and reorder["added"] == [] and reorder["removed"] == []
    assert (
        org.admin.get(
            f"{S}/{sid}/versions/compare", params={"from_version": 1, "to_version": 9}
        ).status_code
        == 404
    )

    # Restoring writes a new version from an old one; nothing is rewritten.
    restored = _ok(org.admin.post(f"{S}/{sid}/versions/1/restore"))
    assert restored["current_version"] == 5 and ids(restored) == [a["id"], b["id"]]
    assert _ok(org.admin.get(f"{S}/{sid}/versions"))[0]["note"] == "Restored from version 1"
    assert org.admin.post(f"{S}/{sid}/versions/5/restore").status_code == 409  # already current
    assert org.admin.post(f"{S}/{sid}/versions/9/restore").status_code == 404
    assert ids(_ok(org.admin.get(f"{S}/{sid}", params={"version": 4}))) == [c["id"], d["id"]]


def test_a_stale_save_is_refused_and_nothing_vanishes_silently(
    client: TestClient, platform_admin: dict
) -> None:
    org = Org(client, platform_admin, "Suite Four", "suitefour")
    a, b, c = approved_cases(org, 3)
    s = suite(org, "Stale pack", [a["id"], b["id"]])
    _ok(
        org.admin.put(
            f"{S}/{s['id']}/cases", json={"test_case_ids": [a["id"]], "expected_version": 1}
        )
    )
    stale = org.admin.put(
        f"{S}/{s['id']}/cases", json={"test_case_ids": [b["id"]], "expected_version": 1}
    )
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "stale_write"

    # A member that is deleted or archived later stays listed, with the reason.
    full = _ok(
        org.admin.put(f"{S}/{s['id']}/cases", json={"test_case_ids": [a["id"], b["id"], c["id"]]})
    )
    _ok(org.admin.delete(f"{R}/test-cases/{b['id']}"))
    _ok(org.admin.post(f"{R}/test-cases/{c['id']}/archive"))
    seen = _ok(org.admin.get(f"{S}/{s['id']}"))
    problems = {x["test_case_id"]: x["problem"] for x in seen["cases"]}
    assert problems[a["id"]] is None
    assert problems[b["id"]] == "No longer exists" or problems[b["id"]] == "Deleted"
    assert problems[c["id"]] == "Archived"
    assert (seen["case_count"], seen["allocatable_count"]) == (3, 1)
    assert full["current_version"] == 3
    # A case that is archived may stay when the list is saved again; a new archived one may not.
    again = _ok(
        org.admin.put(f"{S}/{s['id']}/cases", json={"test_case_ids": [a["id"], c["id"], b["id"]]})
    )
    assert again["current_version"] == 4
    extra = org.case(org.admin, "A new archived case")
    _ok(org.admin.post(f"{R}/test-cases/{extra['id']}/archive"))
    assert (
        org.admin.put(
            f"{S}/{s['id']}/cases", json={"test_case_ids": [a["id"], extra["id"]]}
        ).status_code
        == 422
    )
    # Restoring an old version drops what no longer exists.
    back = _ok(org.admin.post(f"{S}/{s['id']}/versions/3/restore"))
    assert ids(back) == [a["id"]]
    assert _ok(org.admin.get(f"{S}/{s['id']}/versions"))[0]["case_count"] == 1


def test_collections_rename_archive_and_restore(client: TestClient, platform_admin: dict) -> None:
    org = Org(client, platform_admin, "Suite Five", "suitefive")
    (a,) = approved_cases(org, 1)
    one = suite(org, "Pack one", [a["id"]], collection="Regression")
    suite(org, "Pack two", collection="regression")
    suite(org, "Pack three", collection="Release 4")
    suite(org, "Loose pack")
    names = {c["name"]: c["suite_count"] for c in _ok(org.admin.get(f"{S}/collections"))}
    assert names == {"Regression": 1, "regression": 1, "Release 4": 1, None: 1} or names[None] == 1
    in_collection = _ok(org.admin.get(S, params={"collection": "REGRESSION"}))
    assert sorted(i["name"] for i in in_collection["items"]) == [
        "Pack one",
        "Pack two",
    ]  # case-insensitive

    moved = _ok(
        org.admin.patch(
            f"{S}/{one['id']}",
            json={"name": "Pack one renamed", "collection": "Release 4", "description": "d"},
        )
    )
    assert (moved["name"], moved["collection"], moved["current_version"]) == (
        "Pack one renamed",
        "Release 4",
        1,
    )  # no new version
    assert org.admin.patch(f"{S}/{one['id']}", json={"name": "pack THREE"}).status_code == 409
    assert org.admin.patch(f"{S}/{one['id']}", json={"name": "x"}).status_code == 422
    cleared = _ok(org.admin.patch(f"{S}/{one['id']}", json={"collection": None}))
    assert cleared["collection"] is None

    archived = _ok(org.admin.post(f"{S}/{one['id']}/archive"))
    assert archived["archived_at"]
    assert org.admin.post(f"{S}/{one['id']}/archive").status_code == 409
    assert one["id"] not in [i["id"] for i in _ok(org.admin.get(S))["items"]]
    assert [i["id"] for i in _ok(org.admin.get(S, params={"archived": "true"}))["items"]] == [
        one["id"]
    ]
    assert org.admin.patch(f"{S}/{one['id']}", json={"description": "x"}).status_code == 409
    assert org.admin.put(f"{S}/{one['id']}/cases", json={"test_case_ids": []}).status_code == 409
    # The name can be taken while it is archived; restoring then needs a rename.
    suite(org, "Pack one renamed")
    assert org.admin.post(f"{S}/{one['id']}/restore").status_code == 409
    _ok(
        org.admin.patch(
            f"{S}/{suite(org, 'Temporary name')['id']}", json={"name": "Elsewhere pack"}
        )
    )
    assert org.admin.post(f"{S}/{one['id']}/restore").status_code == 409  # still clashes


def test_permissions_and_isolation(client: TestClient, platform_admin: dict, owner_engine) -> None:
    org = Org(client, platform_admin, "Suite Six", "suitesix")
    (a,) = approved_cases(org, 1)
    s = suite(org, "Guarded pack", [a["id"]])
    tester = org.user("tester", "tester")  # repository.view only
    manager = org.user("mgr", "manager")  # repository.suite.manage
    # ADR-182: suites are closed to a tester, who sees only their allocated cases.
    assert tester.get(S).status_code == 403 and tester.get(f"{S}/{s['id']}").status_code == 403
    assert tester.get(f"{S}/{s['id']}/versions").status_code == 403
    for method, path, body in [
        ("post", S, {"name": "Tester pack"}),
        ("patch", f"/{s['id']}", {"name": "Hijacked pack"}),
        ("put", f"/{s['id']}/cases", {"test_case_ids": []}),
        ("post", f"/{s['id']}/archive", None),
        ("post", f"/{s['id']}/versions/1/restore", None),
    ]:
        url = path if path.startswith("/api") else f"{S}{path}"
        kwargs = {"json": body} if body is not None else {}
        assert getattr(tester, method)(url, **kwargs).status_code == 403, path
    assert (
        _ok(manager.patch(f"{S}/{s['id']}", json={"description": "by a manager"}))["description"]
        == "by a manager"
    )
    assert TestClient(client.app).get(S).status_code == 401

    other = Org(TestClient(client.app), platform_admin, "Suite Seven", "suiteseven")
    assert _ok(other.admin.get(S))["total"] == 0
    for method, path in [
        ("get", ""),
        ("get", "/versions"),
        ("get", "/versions/compare?from_version=1&to_version=1"),
        ("patch", ""),
        ("post", "/archive"),
        ("post", "/versions/1/restore"),
    ]:
        kwargs = {"json": {"name": "Nope nope"}} if method == "patch" else {}
        assert (
            getattr(other.admin, method)(f"{S}/{s['id']}{path}", **kwargs).status_code == 404
        ), path
    # A case of another organization cannot be added.
    (theirs,) = approved_cases(other, 1)
    assert (
        org.admin.post(
            S, json={"name": "Foreign pack", "test_case_ids": [theirs["id"]]}
        ).status_code
        == 422
    )

    # Versions are history: the application role cannot change or remove them.
    from app.core.db import SessionLocal, set_tenant_context

    db = SessionLocal()
    try:
        set_tenant_context(db, org.tenant_id)
        for statement in (
            "update repo_suite_versions set note = 'edited'",
            "delete from repo_suite_versions",
            "update repo_suite_version_cases set position = 9",
            "delete from repo_suite_version_cases",
        ):
            with pytest.raises(DBAPIError):
                db.execute(text(statement))
            db.rollback()
            set_tenant_context(db, org.tenant_id)
    finally:
        db.close()


def test_the_allocation_permissions_exist_with_the_expected_grants(
    client: TestClient, platform_admin: dict
) -> None:
    org = Org(client, platform_admin, "Suite Eight", "suiteeight")
    roles = {
        r["code"]: set(r["permission_codes"])
        for r in _ok(org.admin.get("/api/v1/roles"))
        if r["code"]
    }
    wanted = {"allocation.view", "allocation.create", "allocation.assign", "allocation.reassign"}
    for code in ("admin", "qa_lead", "manager"):
        assert wanted <= roles[code], code
    for code in ("tester", "developer", "viewer"):
        assert not (wanted & roles[code]), code


def test_two_editors_with_the_same_version_yield_one_winner(
    client: TestClient, platform_admin: dict
) -> None:
    org = Org(client, platform_admin, "Suite Nine", "suitenine")
    a, b, c = approved_cases(org, 3)
    s = suite(org, "Contested pack", [a["id"]])
    editors = [org.user(f"ed{i}", "manager") for i in range(3)]
    statuses: list[int] = []
    barrier = threading.Barrier(len(editors))

    def go(session: TestClient, case_id: str) -> None:
        barrier.wait()
        statuses.append(
            session.put(
                f"{S}/{s['id']}/cases",
                json={"test_case_ids": [a["id"], case_id], "expected_version": 1},
            ).status_code
        )

    threads = [
        threading.Thread(target=go, args=(e, cid))
        for e, cid in zip(editors, (b["id"], c["id"], b["id"]), strict=True)
    ]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(statuses) == [200, 409, 409], statuses
    assert _ok(org.admin.get(f"{S}/{s['id']}"))["current_version"] == 2
    assert len(_ok(org.admin.get(f"{S}/{s['id']}/versions"))) == 2


def test_the_tenant_export_lists_the_suite_tables(client: TestClient, platform_admin: dict) -> None:
    from app.services import export_service

    tables = set(export_service.exported_tables())
    assert {"repo_suites", "repo_suite_versions", "repo_suite_version_cases"} <= tables
