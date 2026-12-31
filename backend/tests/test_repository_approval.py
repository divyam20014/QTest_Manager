"""ADR-165 / Repository phase 2: versions, approval workflow, archive and restore."""

import threading
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from tests.test_rls_isolation import _bootstrap_tenant, _login_and_verify

R = "/api/v1/repository"
PW = "UserPassw0rd!"


def _ok(response, status: int = 200):
    assert response.status_code == status, response.text
    return response.json()["data"]


class Org:
    """A tenant with an Admin plus users of several roles, each with their own session."""

    def __init__(self, client: TestClient, platform_admin: dict, name: str, slug: str) -> None:
        tenant = _bootstrap_tenant(client, platform_admin, name, f"admin@{slug}.com")
        self.tenant_id = tenant["tenant"]["id"]
        self.slug = slug
        _login_and_verify(client, self.tenant_id, f"admin@{slug}.com", "AdminPassw0rd!")
        self.admin = client
        self.app = client.app
        self.sessions: dict[str, TestClient] = {}
        d = _ok(client.post(f"{R}/domains", json={"name": "Banking"}))
        p = _ok(client.post(f"{R}/products", json={"domain_id": d["id"], "name": "Cards"}))
        m = _ok(client.post(f"{R}/modules", json={"product_id": p["id"], "name": "Payments"}))
        self.domain, self.product, self.module = d["id"], p["id"], m["id"]

    def user(self, key: str, role: str | None = None, *, role_id: str | None = None) -> TestClient:
        body: dict = {"email": f"{key}@{self.slug}.com", "name": key, "password": PW}
        if role_id is None and role not in ("admin", "manager", "tester"):
            role_id = self.role_id(role or "")  # qa_lead and the other newer roles go by id
        body.update({"role_id": role_id} if role_id else {"role": role})
        _ok(self.admin.post("/api/v1/users", json=body))
        session = TestClient(self.app)
        _login_and_verify(session, self.tenant_id, f"{key}@{self.slug}.com", PW)
        self.sessions[key] = session
        return session

    def role_id(self, code: str) -> str:
        roles = _ok(self.admin.get("/api/v1/roles"))
        return next(r["id"] for r in roles if r["code"] == code)

    def custom_role(self, name: str, codes: list[str]) -> str:
        body = {"name": name, "permission_codes": codes}
        return _ok(self.admin.post("/api/v1/roles", json=body))["id"]

    def case(self, client: TestClient, title: str = "Decline an expired card", **extra) -> dict:
        body = {
            "title": title,
            "priority": "High",
            "preconditions": "A registered card",
            "test_data": "Card 4111",
            "expected_result": "Declined",
            "repo_module_id": self.module,
            "steps": [{"action": "Pay with the card", "expected": "Declined"}],
        }
        body.update(extra)
        return _ok(client.post(f"{R}/test-cases", json=body))

    def workflow(self, mode: str, steps: list[tuple[str, str]] | None = None) -> dict:
        body = {"mode": mode, "steps": [{"name": n, "role_id": r} for n, r in steps or []]}
        return _ok(self.admin.put(f"{R}/settings/approval", json=body))


def _submit(client: TestClient, case_id: str, expected: int = 200):
    response = client.post(f"{R}/test-cases/{case_id}/submit")
    assert response.status_code == expected, response.text
    return response.json()["data"] if expected == 200 else response.json()["error"]


def _decide(client, case_id, what, expected=200, **json):
    response = client.post(f"{R}/test-cases/{case_id}/{what}", json=json or None)
    assert response.status_code == expected, (what, response.status_code, response.text)
    return response.json()["data"] if expected == 200 else response.json()["error"]


# --- the default: a single approval -----------------------------------------------------------


def test_single_approval_ties_the_review_to_a_version_and_keeps_the_trail(
    client: TestClient, platform_admin: dict
) -> None:
    org = Org(client, platform_admin, "Appr One", "approne")
    author = org.user("author", "manager")  # may create and edit, not approve
    qa = org.user("qa", "qa_lead")
    case = org.case(author)
    assert case["status"] == "draft" and case["current_approval"] is None

    submitted = _submit(author, case["id"])
    assert submitted["status"] == "ready_for_review"
    approval = submitted["current_approval"]
    assert approval["status"] == "pending" and approval["version_number"] == 1
    assert (approval["current_step"], approval["total_steps"]) == (1, 1)
    assert approval["can_decide"] is False  # the author is not an approver

    _decide(author, case["id"], "approve", 403)  # no repository.approve
    decided = _decide(qa, case["id"], "approve", comment="Looks right")
    assert decided["status"] == "approved"
    assert decided["current_approval"]["status"] == "approved"
    assert decided["current_approval"]["decisions"][0]["decided_by_name"] == "qa"

    versions = _ok(author.get(f"{R}/test-cases/{case['id']}/versions"))
    assert [v["version_number"] for v in versions] == [1]
    assert versions[0]["approved_at"] is not None
    history = _ok(org.admin.get(f"{R}/test-cases/{case['id']}/approvals"))
    assert [a["status"] for a in history] == ["approved"]
    # Nothing more to decide.
    _decide(qa, case["id"], "approve", 409)
    _submit(author, case["id"], 409)  # not a draft any more


def test_nobody_decides_their_own_submission_except_an_admin(
    client: TestClient, platform_admin: dict
) -> None:
    org = Org(client, platform_admin, "Appr Two", "apprtwo")
    qa1, qa2 = org.user("qaone", "qa_lead"), org.user("qatwo", "qa_lead")
    case = org.case(qa1)
    _submit(qa1, case["id"])
    refused = _decide(qa1, case["id"], "approve", 403)
    assert "someone else" in refused["message"]
    _decide(qa1, case["id"], "reject", 403, reason="Not mine to judge")
    assert _decide(qa2, case["id"], "approve")["status"] == "approved"

    # An Admin may decide their own (a one-person organization is never stuck).
    mine = org.case(org.admin, "Admin written case")
    _submit(org.admin, mine["id"])
    assert _decide(org.admin, mine["id"], "approve")["status"] == "approved"


def test_incomplete_cases_cannot_be_submitted(client: TestClient, platform_admin: dict) -> None:
    org = Org(client, platform_admin, "Appr Three", "apprthree")
    author = org.user("author", "manager")
    bare = _ok(
        author.post(
            f"{R}/test-cases",
            json={
                "title": "Bare minimum case",
                "priority": "Low",
                "steps": [{"action": "a", "expected": "b"}],
            },
        )
    )
    error = _submit(author, bare["id"], 422)
    assert set(error["fields"]) == {
        "repo_module_id",
        "preconditions",
        "test_data",
        "expected_result",
    }
    # Filling them in makes it submittable.
    _ok(
        author.patch(
            f"{R}/test-cases/{bare['id']}",
            json={
                "preconditions": "p",
                "test_data": "d",
                "expected_result": "e",
                "repo_module_id": org.module,
            },
        )
    )
    assert _submit(author, bare["id"])["status"] == "ready_for_review"


def test_rejection_needs_a_reason_returns_to_draft_and_keeps_the_trail(
    client: TestClient, platform_admin: dict
) -> None:
    org = Org(client, platform_admin, "Appr Four", "apprfour")
    author = org.user("author", "manager")
    qa = org.user("qa", "qa_lead")
    case = org.case(author)
    _submit(author, case["id"])
    for bad in ({}, {"reason": "no"}, {"reason": "   "}):
        assert qa.post(f"{R}/test-cases/{case['id']}/reject", json=bad).status_code == 422
    rejected = _decide(qa, case["id"], "reject", reason="Steps are ambiguous")
    assert rejected["status"] == "draft"
    last = rejected["current_approval"]
    assert last["status"] == "rejected"
    assert last["decisions"][0]["reason"] == "Steps are ambiguous"

    # Fix and resubmit: a new review on a new request; the old one stays in the history.
    _ok(author.patch(f"{R}/test-cases/{case['id']}", json={"expected_result": "Declined clearly"}))
    _submit(author, case["id"])
    _decide(qa, case["id"], "approve")
    history = _ok(author.get(f"{R}/test-cases/{case['id']}/approvals"))
    assert [a["status"] for a in history] == ["approved", "rejected"]
    # The trail is append-only for the application role.
    from app.core.db import SessionLocal, set_tenant_context

    db = SessionLocal()
    try:
        set_tenant_context(db, org.tenant_id)
        for statement in (
            "update test_case_approval_decisions set reason = 'edited'",
            "delete from test_case_approval_decisions",
        ):
            with pytest.raises(DBAPIError):
                db.execute(text(statement))
            db.rollback()
            set_tenant_context(db, org.tenant_id)
    finally:
        db.close()


def test_withdraw_and_editing_during_a_review(client: TestClient, platform_admin: dict) -> None:
    org = Org(client, platform_admin, "Appr Five", "apprfive")
    author = org.user("author", "manager")
    other = org.user("other", "manager")
    case = org.case(author)
    _submit(author, case["id"])

    # The reviewers must not have the content changed under them.
    blocked = author.patch(f"{R}/test-cases/{case['id']}", json={"expected_result": "Different"})
    assert blocked.status_code == 409 and "under review" in blocked.text
    # Metadata may change.
    changed = _ok(author.patch(f"{R}/test-cases/{case['id']}", json={"priority": "Low"}))
    assert changed["priority"] == "Low"
    assert author.delete(f"{R}/test-cases/{case['id']}").status_code == 409
    bulk = _ok(
        author.post(
            f"{R}/test-cases/bulk", json={"action": "delete", "test_case_ids": [case["id"]]}
        )
    )
    assert bulk["failed"] == 1

    _decide(other, case["id"], "withdraw", 403)  # not theirs
    withdrawn = _decide(author, case["id"], "withdraw")
    assert withdrawn["status"] == "draft" and withdrawn["current_approval"]["status"] == "withdrawn"
    _decide(author, case["id"], "withdraw", 409)  # nothing in progress
    assert _ok(author.patch(f"{R}/test-cases/{case['id']}", json={"expected_result": "Different"}))
    # An Admin may withdraw someone else's.
    _submit(author, case["id"])
    assert _decide(org.admin, case["id"], "withdraw")["status"] == "draft"


def test_editing_an_approved_case_makes_a_new_version_with_its_own_review(
    client: TestClient, platform_admin: dict, owner_engine
) -> None:
    org = Org(client, platform_admin, "Appr Six", "apprsix")
    author = org.user("author", "manager")
    qa = org.user("qa", "qa_lead")
    case = org.case(author)
    _submit(author, case["id"])
    _decide(qa, case["id"], "approve")

    edited = _ok(
        author.patch(
            f"{R}/test-cases/{case['id']}",
            json={
                "expected_result": "Declined with a clear message",
                "steps": [
                    {"action": "Pay with the card", "expected": "Declined"},
                    {"action": "Read the message", "expected": "It names the reason"},
                ],
            },
        )
    )
    assert (edited["status"], edited["version_number"]) == ("draft", 2)
    second = _submit(author, case["id"])
    assert second["current_approval"]["version_number"] == 2
    _decide(qa, case["id"], "approve")

    versions = _ok(author.get(f"{R}/test-cases/{case['id']}/versions"))
    assert [v["version_number"] for v in versions] == [1, 2]
    assert all(v["approved_at"] for v in versions)
    assert [len(v["steps"]) for v in versions] == [1, 2]

    diff = _ok(
        author.get(
            f"{R}/test-cases/{case['id']}/versions/compare",
            params={"from_version": 1, "to_version": 2},
        )
    )
    assert [c["field"] for c in diff["field_changes"]] == ["expected_result"]
    assert diff["field_changes"][0]["old"] == "Declined"
    assert {s["change"] for s in diff["steps"]} == {"unchanged", "added"}
    missing = author.get(
        f"{R}/test-cases/{case['id']}/versions/compare",
        params={"from_version": 1, "to_version": 9},
    )
    assert missing.status_code == 404

    approvals = _ok(author.get(f"{R}/test-cases/{case['id']}/approvals"))
    assert sorted(a["version_number"] for a in approvals) == [1, 2]


def test_an_approved_version_is_immutable_in_the_database(
    client: TestClient, platform_admin: dict, owner_engine
) -> None:
    org = Org(client, platform_admin, "Appr Seven", "apprseven")
    qa = org.user("qa", "qa_lead")
    author = org.user("author", "manager")
    case = org.case(author)
    cid = case["id"]
    _submit(author, cid)
    # While only submitted the version can still change (the service forbids it, the database
    # does not yet).
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "update test_case_versions set title = 'Reworded while pending' "
                "where test_case_id = :c"
            ),
            {"c": cid},
        )
    _decide(qa, cid, "approve")

    statements = [
        "update test_case_versions set title = 'Rewritten history' where test_case_id = :c",
        "update test_case_versions set expected_result = 'x' where test_case_id = :c",
        "update test_case_versions set approved_at = null where test_case_id = :c",
        "delete from test_case_versions where test_case_id = :c",
        "update test_case_version_steps set action = 'x' where test_case_version_id in "
        "(select id from test_case_versions where test_case_id = :c)",
        "delete from test_case_version_steps where test_case_version_id in "
        "(select id from test_case_versions where test_case_id = :c)",
        "insert into test_case_version_steps "
        "(tenant_id, test_case_version_id, step_number, action, expected) "
        "select tenant_id, id, 99, 'a', 'b' from test_case_versions where test_case_id = :c",
    ]
    for statement in statements:
        with (
            owner_engine.connect() as conn,
            pytest.raises(DBAPIError, match="immutable|cannot be deleted"),
        ):
            conn.execute(text(statement), {"c": cid})
    # Authorship columns are not content: erasing a user must still be possible.
    with owner_engine.begin() as conn:
        conn.execute(
            text("update test_case_versions set approved_by = null where test_case_id = :c"),
            {"c": cid},
        )
    versions = _ok(author.get(f"{R}/test-cases/{cid}/versions"))
    assert versions[0]["title"] == "Reworded while pending" and len(versions[0]["steps"]) == 1


def test_project_test_case_versions_are_not_affected_by_the_repository_freeze(
    client: TestClient, platform_admin: dict, owner_engine
) -> None:
    org = Org(client, platform_admin, "Appr Eight", "appreight")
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
    case = _ok(
        org.admin.post(
            f"/api/v1/projects/{project['id']}/test-cases",
            json={
                "title": "A project case",
                "priority": "High",
                "steps": [{"action": "a", "expected": "b"}],
            },
        )
    )
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "update test_case_versions set approved_at = now(), title = 'Edited anyway' "
                "where test_case_id = :c"
            ),
            {"c": case["id"]},
        )  # no error: the trigger only guards repository cases


# --- multi-level, role-based ------------------------------------------------------------------


def test_workflow_settings_are_validated_and_protected(
    client: TestClient, platform_admin: dict
) -> None:
    org = Org(client, platform_admin, "Appr Nine", "apprnine")
    qa_role, tester_role = org.role_id("qa_lead"), org.role_id("tester")
    manager = org.user("mgr", "manager")
    assert _ok(manager.get(f"{R}/settings/approval"))["mode"] == "single"  # the default
    assert manager.put(f"{R}/settings/approval", json={"mode": "none"}).status_code == 403

    def put(mode, steps):
        return org.admin.put(
            f"{R}/settings/approval",
            json={"mode": mode, "steps": [{"name": n, "role_id": r} for n, r in steps]},
        )

    assert put("multi", [("Only one", qa_role)]).status_code == 422
    assert put("multi", [(f"S{i}", qa_role) for i in range(6)]).status_code == 422
    assert put("single", [("a", qa_role), ("b", qa_role)]).status_code == 422
    assert put("none", [("a", qa_role)]).status_code == 422
    assert put("multi", [("QA", qa_role), ("Tester", tester_role)]).status_code == 422
    assert put("multi", [("QA", qa_role), ("X", str(uuid.uuid4()))]).status_code == 422
    assert org.admin.put(f"{R}/settings/approval", json={"mode": "bogus"}).status_code == 422
    saved = _ok(put("multi", [("QA review", qa_role), ("Sign-off", qa_role)]))
    assert [s["name"] for s in saved["steps"]] == ["QA review", "Sign-off"]
    assert saved["steps"][0]["role_name"]
    assert _ok(put("none", []))["steps"] == []


def test_multi_level_approval_by_role_with_a_snapshot_of_the_steps(
    client: TestClient, platform_admin: dict
) -> None:
    org = Org(client, platform_admin, "Appr Ten", "apprten")
    compliance = org.custom_role("Compliance", ["repository.view", "repository.approve"])
    org.workflow("multi", [("QA review", org.role_id("qa_lead")), ("Compliance", compliance)])
    author = org.user("author", "manager")
    qa = org.user("qa", "qa_lead")
    qa_other = org.user("qaother", "qa_lead")
    comp = org.user("comp", role_id=compliance)
    case = org.case(author)

    pending = _submit(author, case["id"])["current_approval"]
    assert (pending["current_step"], pending["total_steps"]) == (1, 2)
    assert pending["waiting_for"] == "QA review"

    # Step 1 belongs to the QA Lead role.
    wrong = _decide(comp, case["id"], "approve", 403)
    assert "different role" in wrong["message"]
    step_one = _decide(qa, case["id"], "approve")
    assert step_one["status"] == "ready_for_review"
    assert step_one["current_approval"]["waiting_for"] == "Compliance"
    assert step_one["current_approval"]["current_step"] == 2

    # The same person cannot also decide step 2, and the QA role is not the compliance role.
    again = _decide(qa, case["id"], "approve", 403)
    assert "earlier step" in again["message"]
    assert "different role" in _decide(qa_other, case["id"], "approve", 403)["message"]

    # The inbox shows what each person may decide now.
    mine = _ok(comp.get(f"{R}/approvals", params={"mine": "true"}))
    assert [i["title"] for i in mine["items"]] == [case["title"]]
    assert _ok(qa.get(f"{R}/approvals", params={"mine": "true"}))["total"] == 0
    assert _ok(qa.get(f"{R}/approvals"))["total"] == 1

    # Changing the workflow now does not change this review.
    org.workflow("none")
    assert _ok(author.get(f"{R}/test-cases/{case['id']}"))["current_approval"]["total_steps"] == 2
    final = _decide(comp, case["id"], "approve")
    assert final["status"] == "approved"
    decisions = final["current_approval"]["decisions"]
    assert [(d["step_name"], d["decided_by_name"]) for d in decisions] == [
        ("QA review", "qa"),
        ("Compliance", "comp"),
    ]
    assert _ok(qa.get(f"{R}/approvals"))["total"] == 0


def test_rejecting_at_a_later_step_sends_the_case_back_and_ends_the_review(
    client: TestClient, platform_admin: dict
) -> None:
    org = Org(client, platform_admin, "Appr Eleven", "appreleven")
    compliance = org.custom_role("Compliance", ["repository.view", "repository.approve"])
    org.workflow("multi", [("QA review", org.role_id("qa_lead")), ("Compliance", compliance)])
    author, qa = org.user("author", "manager"), org.user("qa", "qa_lead")
    comp = org.user("comp", role_id=compliance)
    case = org.case(author)
    _submit(author, case["id"])
    _decide(qa, case["id"], "approve")
    sent_back = _decide(comp, case["id"], "reject", reason="Missing regulatory wording")
    assert sent_back["status"] == "draft"
    decisions = sent_back["current_approval"]["decisions"]
    assert [(d["step_name"], d["decision"]) for d in decisions] == [
        ("QA review", "approved"),
        ("Compliance", "rejected"),
    ]
    assert decisions[1]["reason"] == "Missing regulatory wording"


# --- no approval --------------------------------------------------------------------------------


def test_publishing_without_review_needs_the_publish_permission(
    client: TestClient, platform_admin: dict
) -> None:
    org = Org(client, platform_admin, "Appr Twelve", "apprtwelve")
    org.workflow("none")
    author = org.user("author", "manager")  # may edit, may not publish
    qa = org.user("qa", "qa_lead")  # may publish
    case = org.case(author)
    assert _submit(author, case["id"], 403)["message"].endswith("repository.publish")
    assert _ok(author.get(f"{R}/test-cases/{case['id']}"))["status"] == "draft"

    mine = org.case(qa, "Published straight away")
    published = _submit(qa, mine["id"])
    assert published["status"] == "approved"
    trail = published["current_approval"]
    assert trail["status"] == "approved"
    assert trail["decisions"][0]["step_name"].startswith("Published")
    versions = _ok(qa.get(f"{R}/test-cases/{mine['id']}/versions"))
    assert versions[0]["approved_at"] is not None


# --- deprecate, archive, restore ------------------------------------------------------------------


def test_deprecate_archive_and_restore(client: TestClient, platform_admin: dict) -> None:
    org = Org(client, platform_admin, "Appr Thirteen", "apprthirteen")
    author, qa = org.user("author", "manager"), org.user("qa", "qa_lead")
    case = org.case(author)
    cid = case["id"]
    assert qa.post(f"{R}/test-cases/{cid}/deprecate").status_code == 409  # not approved yet
    _submit(author, cid)
    # Under review: cannot be archived.
    assert author.post(f"{R}/test-cases/{cid}/archive").status_code == 409
    _decide(qa, cid, "approve")
    assert author.post(f"{R}/test-cases/{cid}/deprecate").status_code == 403  # needs publish
    assert _ok(qa.post(f"{R}/test-cases/{cid}/deprecate"))["status"] == "deprecated"
    blocked = author.patch(f"{R}/test-cases/{cid}", json={"title": "Changed title here"})
    assert blocked.status_code == 409

    # Archive hides it from the normal list and from the counts; restore brings it back.
    _ok(author.post(f"{R}/test-cases/{cid}/archive"))
    assert author.post(f"{R}/test-cases/{cid}/archive").status_code == 409
    assert cid not in [c["id"] for c in _ok(author.get(f"{R}/test-cases"))["items"]]
    archived = _ok(author.get(f"{R}/test-cases", params={"archived": "true"}))
    assert [c["id"] for c in archived["items"]] == [cid]
    assert archived["items"][0]["archived_at"]
    assert _ok(author.get(f"{R}/hierarchy"))["domains"][0]["case_count"] == 0
    assert author.patch(f"{R}/test-cases/{cid}", json={"priority": "Low"}).status_code == 409
    bulk = _ok(
        author.post(
            f"{R}/test-cases/bulk",
            json={"action": "update", "test_case_ids": [cid], "priority": "Low"},
        )
    )
    assert bulk["failed"] == 1
    _ok(author.post(f"{R}/test-cases/{cid}/restore"))
    assert author.post(f"{R}/test-cases/{cid}/restore").status_code == 409
    assert cid in [c["id"] for c in _ok(author.get(f"{R}/test-cases"))["items"]]
    assert _ok(author.get(f"{R}/hierarchy"))["domains"][0]["case_count"] == 1


def test_history_is_for_those_who_may_see_the_audit_trail(
    client: TestClient, platform_admin: dict
) -> None:
    org = Org(client, platform_admin, "Appr Fourteen", "apprfourteen")
    author, qa = org.user("author", "manager"), org.user("qa", "qa_lead")
    tester = org.user("tester", "tester")
    case = org.case(author)
    _submit(author, case["id"])
    _decide(qa, case["id"], "reject", reason="Too vague to run")
    history = _ok(qa.get(f"{R}/test-cases/{case['id']}/history"))
    actions = [h["action"] for h in history]
    assert actions == [
        "repository.testcase.created",
        "repository.testcase.submitted",
        "repository.testcase.rejected",
    ]
    assert history[-1]["event_metadata"]["reason"] == "Too vague to run"
    assert history[-1]["user_name"] == "qa"
    assert tester.get(f"{R}/test-cases/{case['id']}/history").status_code == 403
    assert author.get(f"{R}/test-cases/{case['id']}/history").status_code == 403  # manager lacks it


# --- isolation and concurrency --------------------------------------------------------------------


def test_other_organizations_see_none_of_it(client: TestClient, platform_admin: dict) -> None:
    org = Org(client, platform_admin, "Appr Fifteen", "apprfifteen")
    author, qa = org.user("author", "manager"), org.user("qa", "qa_lead")
    case = org.case(author)
    _submit(author, case["id"])
    other_client = TestClient(client.app)
    other = Org(other_client, platform_admin, "Appr Sixteen", "apprsixteen")
    for method, path in [
        ("get", f"/test-cases/{case['id']}/approvals"),
        ("get", f"/test-cases/{case['id']}/versions"),
        ("get", f"/test-cases/{case['id']}/history"),
        ("post", f"/test-cases/{case['id']}/approve"),
        ("post", f"/test-cases/{case['id']}/reject"),
        ("post", f"/test-cases/{case['id']}/withdraw"),
        ("post", f"/test-cases/{case['id']}/archive"),
        ("post", f"/test-cases/{case['id']}/submit"),
    ]:
        kwargs = {"json": {"reason": "Nope nope"}} if path.endswith("reject") else {}
        response = getattr(other.admin, method)(f"{R}{path}", **kwargs)
        assert response.status_code == 404, (path, response.status_code)
    assert _ok(other.admin.get(f"{R}/approvals"))["total"] == 0
    assert _ok(other.admin.get(f"{R}/settings/approval"))["mode"] == "single"
    org.workflow("none")
    assert _ok(other.admin.get(f"{R}/settings/approval"))["mode"] == "single"
    assert _ok(qa.get(f"{R}/approvals"))["total"] == 1


def test_two_approvers_at_once_yield_one_decision(client: TestClient, platform_admin: dict) -> None:
    org = Org(client, platform_admin, "Appr Seventeen", "apprseventeen")
    author = org.user("author", "manager")
    approvers = [org.user(f"qa{i}", "qa_lead") for i in range(3)]
    case = org.case(author)
    _submit(author, case["id"])
    statuses: list[int] = []
    barrier = threading.Barrier(len(approvers))

    def go(c: TestClient) -> None:
        barrier.wait()
        statuses.append(c.post(f"{R}/test-cases/{case['id']}/approve").status_code)

    threads = [threading.Thread(target=go, args=(c,)) for c in approvers]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(statuses) == [200, 409, 409], statuses
    history = _ok(author.get(f"{R}/test-cases/{case['id']}/approvals"))
    assert len(history) == 1 and len(history[0]["decisions"]) == 1


def test_a_submitted_case_cannot_be_submitted_twice_at_once(
    client: TestClient, platform_admin: dict
) -> None:
    org = Org(client, platform_admin, "Appr Eighteen", "appreighteen")
    authors = [org.user(f"au{i}", "manager") for i in range(3)]
    case = org.case(authors[0])
    statuses: list[int] = []
    barrier = threading.Barrier(len(authors))

    def go(c: TestClient) -> None:
        barrier.wait()
        statuses.append(c.post(f"{R}/test-cases/{case['id']}/submit").status_code)

    threads = [threading.Thread(target=go, args=(c,)) for c in authors]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(statuses) == [200, 409, 409], statuses
    assert len(_ok(authors[0].get(f"{R}/test-cases/{case['id']}/approvals"))) == 1


def test_the_step_role_picker_lists_only_roles_that_can_approve(
    client: TestClient, platform_admin: dict
) -> None:
    org = Org(client, platform_admin, "Appr Nineteen", "apprnineteen")
    compliance = org.custom_role("Compliance", ["repository.view", "repository.approve"])
    org.custom_role("Viewer only", ["repository.view"])
    roles = _ok(org.admin.get(f"{R}/settings/approval/roles"))
    names = {r["name"] for r in roles}
    assert "QA Lead" in names and "Compliance" in names
    assert "Viewer only" not in names and "Tester" not in names
    assert any(r["id"] == compliance for r in roles)
    manager = org.user("mgr", "manager")
    assert manager.get(f"{R}/settings/approval/roles").status_code == 403


def test_bulk_submit_and_approve_report_each_case(client: TestClient, platform_admin: dict) -> None:
    org = Org(client, platform_admin, "Appr Bulk", "apprbulk")
    author = org.user("bauthor", "manager")  # may edit, not approve
    qa = org.user("bqa", "qa_lead")
    cases = [org.case(author, f"Bulk case {n}")["id"] for n in range(3)]

    submitted = _ok(
        author.post(
            f"{R}/test-cases/bulk-review", json={"action": "submit", "test_case_ids": cases}
        )
    )
    assert (submitted["succeeded"], submitted["failed"]) == (3, 0), submitted
    # Without the approve permission the whole call is refused.
    assert (
        author.post(
            f"{R}/test-cases/bulk-review", json={"action": "approve", "test_case_ids": cases}
        ).status_code
        == 403
    )

    # One is already approved elsewhere: it is reported, the rest still go through.
    _decide(qa, cases[0], "approve")
    approved = _ok(
        qa.post(f"{R}/test-cases/bulk-review", json={"action": "approve", "test_case_ids": cases})
    )
    assert (approved["succeeded"], approved["failed"]) == (2, 1)
    failed = next(i for i in approved["items"] if not i["ok"])
    assert failed["test_case_id"] == cases[0] and failed["error"]
    for case_id in cases:
        assert _ok(author.get(f"{R}/test-cases/{case_id}"))["status"] == "approved"


def test_bulk_review_by_scope_covers_products_and_modules_under_it(
    client: TestClient, platform_admin: dict
) -> None:
    org = Org(client, platform_admin, "Appr Scope", "apprscope")
    author = org.user("sauthor", "manager")
    qa = org.user("sqa", "qa_lead")
    other_domain = _ok(org.admin.post(f"{R}/domains", json={"name": "Insurance"}))["id"]
    inside = [
        org.case(author, f"In scope {n}")["id"] for n in range(2)
    ]  # in Banking > Cards > Payments
    outside = org.case(author, "Elsewhere", repo_module_id=None, repo_domain_id=other_domain)["id"]
    bulk = f"{R}/test-cases/bulk-review"

    # Drafts are left alone by a plain approve of the scope.
    scope = {"level": "domain", "id": org.domain}
    none_waiting = _ok(qa.post(bulk, json={"action": "approve", "scope": scope}))
    assert none_waiting["succeeded"] == 0 and none_waiting["items"] == []

    # "Include drafts" submits them first; the other domain is untouched.
    # (An Admin may decide what they submit themselves; others need someone else to approve.)
    refused = _ok(qa.post(bulk, json={"action": "approve", "scope": scope, "include_drafts": True}))
    assert refused["failed"] == 2 and "someone else" in refused["items"][0]["error"]
    done = _ok(
        org.admin.post(bulk, json={"action": "approve", "scope": scope})
    )  # waiting for review
    assert (done["succeeded"], done["failed"]) == (2, 0), done
    for case_id in inside:
        assert _ok(author.get(f"{R}/test-cases/{case_id}"))["status"] == "approved"
    assert _ok(author.get(f"{R}/test-cases/{outside}"))["status"] == "draft"

    # Everything at once, and the request shape is validated.
    everything = _ok(
        org.admin.post(
            bulk, json={"action": "approve", "scope": {"level": "all"}, "include_drafts": True}
        )
    )
    # The one outside Banking has no module, so it cannot be submitted: reported, left as it was.
    assert (everything["succeeded"], everything["failed"]) == (0, 1), everything
    assert "Module" in everything["items"][0]["error"]
    assert _ok(author.get(f"{R}/test-cases/{outside}"))["status"] == "draft"
    assert (
        qa.post(bulk, json={"action": "approve", "scope": {"level": "domain"}}).status_code == 422
    )
    assert (
        qa.post(
            bulk, json={"action": "approve", "test_case_ids": inside, "scope": scope}
        ).status_code
        == 422
    )


def test_a_large_scope_is_worked_through_in_batches(
    client: TestClient, platform_admin: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import repository_approval_service as svc

    monkeypatch.setattr(svc, "MAX_SCOPE_CASES", 2)
    org = Org(client, platform_admin, "Appr Batch", "apprbatch")
    author = org.user("tauthor", "manager")
    qa = org.user("tqa", "qa_lead")
    ids = [org.case(author, f"Batch {n}")["id"] for n in range(5)]
    bulk = f"{R}/test-cases/bulk-review"
    _ok(author.post(bulk, json={"action": "submit", "scope": {"level": "all"}}))  # batch of 2
    _ok(author.post(bulk, json={"action": "submit", "scope": {"level": "all"}}))
    _ok(author.post(bulk, json={"action": "submit", "scope": {"level": "all"}}))

    body = {"action": "approve", "scope": {"level": "domain", "id": org.domain}}
    first = _ok(qa.post(bulk, json=body))
    assert (first["succeeded"], first["remaining"]) == (2, 3)
    second = _ok(qa.post(bulk, json=body))  # the approved ones no longer match
    assert (second["succeeded"], second["remaining"]) == (2, 1)
    third = _ok(qa.post(bulk, json=body))
    assert (third["succeeded"], third["remaining"]) == (1, 0)
    assert all(_ok(author.get(f"{R}/test-cases/{i}"))["status"] == "approved" for i in ids)
    # `skip` passes over the first matching cases (those an earlier batch could not move).
    assert _ok(qa.post(bulk, json={**body, "skip": 5}))["items"] == []


# --- notifications (ADR-186) ------------------------------------------------------------------


def _inbox(client: TestClient) -> list[dict]:
    return _ok(client.get("/api/v1/notifications"))


def test_review_requests_and_decisions_send_notifications(
    client: TestClient, platform_admin: dict
) -> None:
    org = Org(client, platform_admin, "Appr Notify", "apprnotify")
    author = org.user("writer", "manager")
    qa1, qa2 = org.user("qaone", "qa_lead"), org.user("qatwo", "qa_lead")
    case = org.case(author, "Notify me")

    _submit(author, case["id"])
    for qa in (qa1, qa2):  # every approver is told
        asked = [n for n in _inbox(qa) if n["type"] == "review_requested"]
        assert len(asked) == 1 and asked[0]["entity_type"] == "repository_case"
        assert asked[0]["entity_id"] == case["id"]
    assert not [n for n in _inbox(author) if n["type"] == "review_requested"]  # not the author

    _decide(qa1, case["id"], "reject", reason="Steps are vague")
    told = [n for n in _inbox(author) if n["type"] == "review_decided"]
    assert len(told) == 1 and "Steps are vague" in told[0]["body"]

    _submit(author, case["id"])
    _decide(qa2, case["id"], "approve")
    told = [n for n in _inbox(author) if n["type"] == "review_decided"]
    assert len(told) == 2 and any("approved" in n["body"] for n in told)


def test_a_multi_step_review_notifies_the_next_step_only(
    client: TestClient, platform_admin: dict
) -> None:
    org = Org(client, platform_admin, "Appr Notify Multi", "apprnotifym")
    qa_role = org.role_id("qa_lead")
    lead_role = org.custom_role("Final approver", ["repository.view", "repository.approve"])
    org.workflow("multi", [("QA", qa_role), ("Final", lead_role)])
    author = org.user("writer", "manager")
    qa = org.user("qaone", "qa_lead")
    final = org.user("finalone", role_id=lead_role)
    case = org.case(author, "Two steps")

    _submit(author, case["id"])
    assert [n for n in _inbox(qa) if n["type"] == "review_requested"]
    assert not [n for n in _inbox(final) if n["type"] == "review_requested"]
    _decide(qa, case["id"], "approve")
    assert [n for n in _inbox(final) if n["type"] == "review_requested"]
    assert not [n for n in _inbox(author) if n["type"] == "review_decided"]  # still in review


# --- trash and restore (ADR-186) --------------------------------------------------------------


def test_a_deleted_case_is_listed_in_the_trash_and_can_be_restored(
    client: TestClient, platform_admin: dict
) -> None:
    org = Org(client, platform_admin, "Appr Trash", "apprtrash")
    editor = org.user("editor", "qa_lead")
    case = org.case(editor, "Delete me")
    assert editor.delete(f"{R}/test-cases/{case['id']}").status_code == 200
    assert editor.get(f"{R}/test-cases/{case['id']}").status_code == 404

    trash = _ok(editor.get(f"{R}/test-cases/trash"))
    assert trash["total"] == 1
    row = trash["items"][0]
    assert row["id"] == case["id"] and row["deleted_by_name"] == "editor"
    assert row["module"]["name"] == "Payments"

    back = _ok(editor.post(f"{R}/test-cases/{case['id']}/undelete"))
    assert back["title"] == "Delete me" and back["status"] == "draft"
    assert _ok(editor.get(f"{R}/test-cases/trash"))["total"] == 0
    assert editor.post(f"{R}/test-cases/{case['id']}/undelete").status_code == 404  # not deleted


def test_a_restored_case_whose_module_was_deleted_goes_to_unclassified(
    client: TestClient, platform_admin: dict
) -> None:
    org = Org(client, platform_admin, "Appr Trash Two", "apprtrash2")
    case = org.case(org.admin, "Orphaned on restore")
    assert org.admin.delete(f"{R}/test-cases/{case['id']}").status_code == 200
    assert org.admin.delete(f"{R}/modules/{org.module}").status_code == 200
    back = _ok(org.admin.post(f"{R}/test-cases/{case['id']}/undelete"))
    assert back["module"] is None and back["product"] is None and back["domain"] is None


def test_the_trash_is_for_editors_and_stays_inside_the_organization(
    client: TestClient, platform_admin: dict
) -> None:
    org = Org(client, platform_admin, "Appr Trash Three", "apprtrash3")
    tester = org.user("tester", "tester")
    case = org.case(org.admin, "Private")
    assert org.admin.delete(f"{R}/test-cases/{case['id']}").status_code == 200
    assert tester.get(f"{R}/test-cases/trash").status_code == 403
    assert tester.post(f"{R}/test-cases/{case['id']}/undelete").status_code == 403
    other = Org(client, platform_admin, "Appr Trash Four", "apprtrash4")
    assert other.admin.post(f"{R}/test-cases/{case['id']}/undelete").status_code == 404
    assert _ok(other.admin.get(f"{R}/test-cases/trash"))["total"] == 0
