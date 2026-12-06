"""ADR-164 / Repository phase 1C: hierarchy, cases, bulk, copy from the global library."""

import threading
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from tests.test_rls_isolation import _bootstrap_tenant, _login_and_verify

R = "/api/v1/repository"
GLOBAL = "/api/v1/platform/global-library/test-cases"


@pytest.fixture(autouse=True)
def _reset_plan_entitlement(owner_engine):
    yield
    with owner_engine.begin() as conn:
        conn.execute(text("update plans set global_library_enabled = false"))


def _tenant(client: TestClient, platform_admin: dict, name: str, email: str) -> str:
    tenant = _bootstrap_tenant(client, platform_admin, name, email)
    _login_and_verify(client, tenant["tenant"]["id"], email, "AdminPassw0rd!")
    return tenant["tenant"]["id"]


def _entitle(client: TestClient, platform_admin: dict) -> None:
    for plan in client.get("/api/v1/platform/plans", headers=platform_admin["headers"]).json()[
        "data"
    ]:
        client.patch(
            f"/api/v1/platform/plans/{plan['code']}",
            headers=platform_admin["headers"],
            json={"global_library_enabled": True},
        )


def _ok(response, status: int = 200):
    assert response.status_code == status, response.text
    return response.json()["data"] if status != 204 else None


def _domain(client, name="Banking"):
    return _ok(client.post(f"{R}/domains", json={"name": name}))


def _product(client, domain_id, name="Cards", parent_id=None):
    return _ok(
        client.post(
            f"{R}/products", json={"domain_id": domain_id, "name": name, "parent_id": parent_id}
        )
    )


def _module(client, product_id, name="Payments", parent_id=None):
    return _ok(
        client.post(
            f"{R}/modules", json={"product_id": product_id, "name": name, "parent_id": parent_id}
        )
    )


def _case_body(title="Decline an expired card", **extra) -> dict:
    body = {
        "title": title,
        "priority": "High",
        "description": "Expired cards must be refused",
        "preconditions": "A registered card",
        "test_data": "Card 4111, expiry 01/20",
        "expected_result": "Payment is declined",
        "test_type": "Functional",
        "steps": [
            {"action": "Open checkout", "expected": "The page loads"},
            {"action": "Pay with the expired card", "expected": "Declined"},
        ],
    }
    body.update(extra)
    return body


def _case(client, **extra) -> dict:
    return _ok(client.post(f"{R}/test-cases", json=_case_body(**extra)))


def _ids(client, **params) -> list[str]:
    data = _ok(client.get(f"{R}/test-cases", params=params))
    return [c["id"] for c in data["items"]]


def _publish_global(client, platform_admin, **extra) -> dict:
    headers = platform_admin["headers"]
    body = {
        "domain": "Insurance",
        "product": "Motor",
        "sub_product": "Fleet",
        "module": "Claims",
        "submodule": "Total loss",
        "title": "File a total loss claim",
        "priority": "High",
        "automation_status": "Manual",
        "test_type": "Functional",
        "prerequisite": "A policy exists",
        "test_data": "Policy P-1",
        "expected_result": "The claim is registered",
        "steps": [{"action": "Open the form", "expected": "Form opens", "test_data": "n/a"}],
    }
    body.update(extra)
    case = _ok(client.post(GLOBAL, headers=headers, json=body))
    return _ok(client.post(f"{GLOBAL}/{case['id']}/publish", headers=headers))


# --- hierarchy ---------------------------------------------------------------------------


def test_hierarchy_create_rename_conflicts_and_delete(
    client: TestClient, platform_admin: dict
) -> None:
    _tenant(client, platform_admin, "Repo One", "admin@repoone.com")
    banking = _domain(client)
    cards = _product(client, banking["id"])
    gold = _product(client, banking["id"], "Gold", parent_id=cards["id"])
    payments = _module(client, cards["id"])
    sub = _module(client, cards["id"], "3-D Secure", parent_id=payments["id"])

    # Duplicates: same level, case-insensitive; elsewhere the name is free.
    assert client.post(f"{R}/domains", json={"name": "BANKING"}).status_code == 409
    assert (
        client.post(f"{R}/products", json={"domain_id": banking["id"], "name": "cards"}).status_code
        == 409
    )
    assert (
        client.post(
            f"{R}/products",
            json={"domain_id": banking["id"], "name": "gold", "parent_id": cards["id"]},
        ).status_code
        == 409
    )
    other = _domain(client, "Insurance")
    _product(client, other["id"], "Cards")  # same name under another domain is fine
    _product(client, banking["id"], "Cards2")

    # A sub-product must be in its product's domain.
    foreign = client.post(
        f"{R}/products",
        json={"domain_id": other["id"], "name": "Platinum", "parent_id": cards["id"]},
    )
    assert foreign.status_code == 422
    assert (
        client.post(
            f"{R}/modules",
            json={
                "product_id": _product(client, other["id"], "Home")["id"],
                "name": "X",
                "parent_id": payments["id"],
            },
        ).status_code
        == 422
    )
    assert client.post(f"{R}/domains", json={"name": "   "}).status_code == 422
    assert client.post(f"{R}/domains", json={"name": "x" * 121}).status_code == 422

    # Rename; a clash is refused.
    renamed = _ok(client.patch(f"{R}/domains/{banking['id']}", json={"name": "Retail banking"}))
    assert renamed["name"] == "Retail banking"
    assert (
        client.patch(f"{R}/domains/{banking['id']}", json={"name": "insurance"}).status_code == 409
    )
    assert (
        _ok(client.patch(f"{R}/modules/{sub['id']}", json={"description": "d"}))["description"]
        == "d"
    )

    # Deleting something that has content is refused; an empty leaf can go.
    assert client.delete(f"{R}/domains/{banking['id']}").status_code == 409
    assert client.delete(f"{R}/products/{cards['id']}").status_code == 409
    assert client.delete(f"{R}/modules/{payments['id']}").status_code == 409
    assert client.delete(f"{R}/modules/{sub['id']}").status_code == 200
    assert client.delete(f"{R}/products/{gold['id']}").status_code == 200
    assert client.delete(f"{R}/modules/{sub['id']}").status_code == 404  # already gone
    # A deleted name is free again.
    _module(client, cards["id"], "3-D Secure", parent_id=payments["id"])

    for path in ("domains", "products", "modules"):
        assert client.patch(f"{R}/{path}/{uuid.uuid4()}", json={"name": "Z"}).status_code == 404
        assert client.delete(f"{R}/{path}/{uuid.uuid4()}").status_code == 404


def test_cascade_delete_takes_everything_under_the_node(
    client: TestClient, platform_admin: dict
) -> None:
    _tenant(client, platform_admin, "Repo Cascade", "admin@repocascade.com")
    d = _domain(client)
    cards = _product(client, d["id"])
    gold = _product(client, d["id"], "Gold", parent_id=cards["id"])
    mod = _module(client, gold["id"])
    sub = _module(client, gold["id"], "Sub", parent_id=mod["id"])
    deep = _case(client, repo_product_id=gold["id"], repo_module_id=sub["id"])
    top = _case(client, title="Case in the module", repo_module_id=mod["id"])
    loose = _case(client, title="Loose case here")

    # A submodule goes with its case; the module above it stays.
    assert client.delete(f"{R}/modules/{sub['id']}").status_code == 409
    _ok(client.delete(f"{R}/modules/{sub['id']}", params={"cascade": "true"}))
    assert deep["id"] not in _ids(client)
    assert client.get(f"{R}/test-cases/{deep['id']}").status_code == 404

    # A case in review blocks the cascade and nothing is deleted.
    _ok(client.post(f"{R}/test-cases/{top['id']}/submit"))
    assert top["id"] in _ids(client)
    in_review = client.delete(f"{R}/domains/{d['id']}", params={"cascade": "true"})
    assert in_review.status_code == 409, in_review.text
    assert top["id"] in _ids(client)
    assert any(x["id"] == d["id"] for x in _ok(client.get(f"{R}/hierarchy"))["domains"])
    _ok(client.post(f"{R}/test-cases/{top['id']}/withdraw"))

    _ok(client.delete(f"{R}/domains/{d['id']}", params={"cascade": "true"}))
    tree = _ok(client.get(f"{R}/hierarchy"))
    assert not tree["domains"] and not tree["products"] and not tree["modules"]
    assert top["id"] not in _ids(client)
    assert loose["id"] in _ids(client)  # outside the domain, untouched


def test_hierarchy_counts_roll_up(client: TestClient, platform_admin: dict) -> None:
    _tenant(client, platform_admin, "Repo Two", "admin@repotwo.com")
    d = _domain(client)
    cards = _product(client, d["id"])
    gold = _product(client, d["id"], "Gold", parent_id=cards["id"])
    mod = _module(client, gold["id"])
    sub = _module(client, gold["id"], "Sub", parent_id=mod["id"])
    _case(client, repo_product_id=gold["id"], repo_module_id=sub["id"])
    _case(client, title="Another case here", repo_product_id=cards["id"])
    _case(client, title="Loose case here")  # unclassified

    tree = _ok(client.get(f"{R}/hierarchy"))
    count = {
        n["name"]: n["case_count"] for n in tree["products"] + tree["modules"] + tree["domains"]
    }
    assert count["Cards"] == 2  # its own case + the sub-product's
    assert count["Gold"] == 1
    assert count["Sub"] == 1
    assert count[mod["name"]] == 1  # rolls up from its submodule
    assert count["Banking"] == 2
    assert tree["unclassified_count"] == 1


# --- cases -------------------------------------------------------------------------------


def test_case_lifecycle_and_template_fields(client: TestClient, platform_admin: dict) -> None:
    _tenant(client, platform_admin, "Repo Three", "admin@repothree.com")
    d = _domain(client)
    p = _product(client, d["id"])
    m = _module(client, p["id"])

    created = _case(
        client,
        repo_module_id=m["id"],  # only the module: product and domain are filled in
        scenario_id="SC-1",
        scenario_description="Card checks",
        postconditions="No charge",
        environment="UAT",
        requirement_ref="REQ-9",
        severity=None,
        automation_status="Automated",
    )
    assert created["display_id"].startswith("TC_")
    assert created["status"] == "draft" and created["version_number"] == 1
    assert created["domain"]["name"] == "Banking"
    assert created["product"]["name"] == "Cards" and created["module"]["name"] == "Payments"
    for key, value in {
        "preconditions": "A registered card",
        "test_data": "Card 4111, expiry 01/20",
        "expected_result": "Payment is declined",
        "postconditions": "No charge",
        "scenario_id": "SC-1",
        "environment": "UAT",
        "requirement_ref": "REQ-9",
        "automation_status": "Automated",
    }.items():
        assert created[key] == value, key
    assert [s["step_number"] for s in created["steps"]] == [1, 2]
    assert created["source_global_case_id"] is None
    cid = created["id"]
    assert _ok(client.get(f"{R}/test-cases/{cid}"))["title"] == "Decline an expired card"

    # Content edit on a draft changes it in place; metadata edit leaves the version alone.
    edited = _ok(
        client.patch(
            f"{R}/test-cases/{cid}",
            json={
                "title": "Decline an expired card clearly",
                "expected_version": 1,
                "steps": [{"action": "Pay", "expected": "Declined"}],
            },
        )
    )
    assert edited["version_number"] == 1 and edited["row_version"] == 2
    assert len(edited["steps"]) == 1
    meta = _ok(client.patch(f"{R}/test-cases/{cid}", json={"priority": "Low"}))
    assert meta["priority"] == "Low" and meta["version_number"] == 1
    unchanged = _ok(client.patch(f"{R}/test-cases/{cid}", json={"priority": "Low"}))
    assert unchanged["row_version"] == meta["row_version"]  # nothing changed, nothing bumped

    # A stale copy is refused.
    stale = client.patch(f"{R}/test-cases/{cid}", json={"priority": "High", "expected_version": 1})
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "stale_write"

    # Position is replaced as a set: the domain alone clears product and module.
    moved = _ok(client.patch(f"{R}/test-cases/{cid}", json={"repo_domain_id": d["id"]}))
    assert moved["domain"]["id"] == d["id"] and moved["product"] is None and moved["module"] is None
    cleared = _ok(
        client.patch(
            f"{R}/test-cases/{cid}",
            json={"repo_domain_id": None, "repo_product_id": None, "repo_module_id": None},
        )
    )
    assert cleared["domain"] is None

    # Delete hides it everywhere.
    assert client.delete(f"{R}/test-cases/{cid}").status_code == 200
    assert client.get(f"{R}/test-cases/{cid}").status_code == 404
    assert cid not in _ids(client)
    assert client.delete(f"{R}/test-cases/{cid}").status_code == 404


def test_approved_content_change_forks_a_version_and_reverts_to_draft(
    client: TestClient, platform_admin: dict, owner_engine
) -> None:
    _tenant(client, platform_admin, "Repo Four", "admin@repofour.com")
    case = _case(client)
    with owner_engine.begin() as conn:
        conn.execute(
            text("update test_cases set status = 'approved' where id = :i"), {"i": case["id"]}
        )
    # Metadata only: stays approved, same version.
    meta = _ok(client.patch(f"{R}/test-cases/{case['id']}", json={"priority": "Low"}))
    assert (meta["status"], meta["version_number"]) == ("approved", 1)
    # Content: new version, back to draft; the first version is untouched.
    forked = _ok(
        client.patch(
            f"{R}/test-cases/{case['id']}", json={"expected_result": "Declined with a reason"}
        )
    )
    assert (forked["status"], forked["version_number"]) == ("draft", 2)
    with owner_engine.connect() as conn:
        rows = conn.execute(
            text(
                "select version_number, expected_result from test_case_versions "
                "where test_case_id = :i order by 1"
            ),
            {"i": case["id"]},
        ).all()
    assert [tuple(r) for r in rows] == [(1, "Payment is declined"), (2, "Declined with a reason")]

    with owner_engine.begin() as conn:
        conn.execute(
            text("update test_cases set status = 'deprecated' where id = :i"), {"i": case["id"]}
        )
    blocked = client.patch(f"{R}/test-cases/{case['id']}", json={"title": "Changed title here"})
    assert blocked.status_code == 409


def test_validation_and_position_rules(client: TestClient, platform_admin: dict) -> None:
    _tenant(client, platform_admin, "Repo Five", "admin@repofive.com")
    d1, d2 = _domain(client, "One"), _domain(client, "Two")
    p1 = _product(client, d1["id"])
    for body, label in [
        (_case_body(title="abc"), "short title"),
        (_case_body(steps=[]), "no steps"),
        (_case_body(priority="Nope"), "unknown priority"),
        (_case_body(test_type="Not configured"), "unknown test type"),
        (_case_body(repo_product_id=p1["id"], repo_domain_id=d2["id"]), "product/domain mismatch"),
        (_case_body(repo_module_id=str(uuid.uuid4())), "unknown module"),
        (_case_body(automation_status="Sometimes"), "bad automation"),
    ]:
        response = client.post(f"{R}/test-cases", json=body)
        assert response.status_code in (404, 422), (label, response.status_code)
    # Early drafts may leave the template's other mandatory fields blank.
    minimal = _ok(
        client.post(
            f"{R}/test-cases",
            json={
                "title": "Minimal draft case",
                "priority": "Low",
                "steps": [{"action": "a", "expected": "b"}],
            },
        )
    )
    assert minimal["preconditions"] is None
    cid = minimal["id"]
    assert client.patch(f"{R}/test-cases/{cid}", json={"title": None}).status_code == 422
    assert client.patch(f"{R}/test-cases/{cid}", json={"steps": []}).status_code == 422
    assert (
        client.patch(f"{R}/test-cases/{uuid.uuid4()}", json={"priority": "Low"}).status_code == 404
    )


def test_list_filters_search_sort_pagination(client: TestClient, platform_admin: dict) -> None:
    _tenant(client, platform_admin, "Repo Six", "admin@reposix.com")
    d = _domain(client)
    cards = _product(client, d["id"])
    gold = _product(client, d["id"], "Gold", parent_id=cards["id"])
    loans = _product(client, d["id"], "Loans")
    pay = _module(client, gold["id"])
    sub = _module(client, gold["id"], "Sub", parent_id=pay["id"])
    a = _case(client, title="Alpha case here", repo_product_id=gold["id"], repo_module_id=sub["id"])
    b = _case(client, title="Bravo case here", priority="Low", repo_product_id=cards["id"])
    c = _case(
        client,
        title="Charlie 100% case",
        repo_product_id=loans["id"],
        test_type="Security",
        requirement_ref="REQ-77",
    )
    e = _case(client, title="Echo loose case")

    assert set(_ids(client)) == {a["id"], b["id"], c["id"], e["id"]}
    assert set(_ids(client, product_id=cards["id"])) == {a["id"], b["id"]}  # includes sub-product
    assert _ids(client, product_id=gold["id"]) == [a["id"]]
    assert set(_ids(client, module_id=pay["id"])) == {a["id"]}  # includes submodule
    assert set(_ids(client, domain_id=d["id"])) == {a["id"], b["id"], c["id"]}
    assert _ids(client, unclassified="true") == [e["id"]]
    assert _ids(client, priority="Low") == [b["id"]]
    assert _ids(client, test_type="Security") == [c["id"]]
    assert _ids(client, search="req-77") == [c["id"]]
    assert _ids(client, search="Bravo") == [b["id"]]
    assert _ids(client, search="100%") == [c["id"]]  # wildcards are literal
    assert _ids(client, search="%") == [c["id"]]
    assert _ids(client, status="approved") == []
    assert _ids(client, source="global") == []
    assert len(_ids(client, source="own")) == 4
    assert _ids(client, sort="title") == [a["id"], b["id"], c["id"], e["id"]]
    ordered = _ids(client, sort="id")
    assert ordered == [a["id"], b["id"], c["id"], e["id"]]
    page = _ok(client.get(f"{R}/test-cases", params={"sort": "id", "page": 2, "page_size": 3}))
    assert (page["total"], len(page["items"])) == (4, 1)
    assert page["items"][0]["id"] == e["id"]
    for bad in ({"page_size": 1000}, {"sort": "drop"}, {"status": "bogus"}, {"source": "x"}):
        assert client.get(f"{R}/test-cases", params=bad).status_code == 422


def test_bulk_update_and_delete(client: TestClient, platform_admin: dict) -> None:
    _tenant(client, platform_admin, "Repo Seven", "admin@reposeven.com")
    d = _domain(client)
    p = _product(client, d["id"])
    cases = [_case(client, title=f"Bulk case number {i}") for i in range(3)]
    ids = [c["id"] for c in cases]
    ghost = str(uuid.uuid4())

    result = _ok(
        client.post(
            f"{R}/test-cases/bulk",
            json={
                "action": "update",
                "test_case_ids": ids + [ids[0], ghost],
                "priority": "Critical",
                "repo_product_id": p["id"],
            },
        )
    )
    assert (result["succeeded"], result["failed"]) == (3, 1)  # duplicate id counted once
    assert [i["ok"] for i in result["items"]] == [True, True, True, False]
    for case_id in ids:
        got = _ok(client.get(f"{R}/test-cases/{case_id}"))
        assert got["priority"] == "Critical" and got["domain"]["id"] == d["id"]
        assert got["product"]["id"] == p["id"]
        assert got["version_number"] == 1  # bulk never touches content

    assert (
        client.post(
            f"{R}/test-cases/bulk", json={"action": "update", "test_case_ids": ids}
        ).status_code
        == 422
    )  # nothing to change
    assert (
        client.post(
            f"{R}/test-cases/bulk",
            json={"action": "update", "test_case_ids": ids, "priority": "Nope"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"{R}/test-cases/bulk", json={"action": "delete", "test_case_ids": []}
        ).status_code
        == 422
    )

    done = _ok(
        client.post(f"{R}/test-cases/bulk", json={"action": "delete", "test_case_ids": ids[:2]})
    )
    assert done["succeeded"] == 2
    assert _ids(client) == [ids[2]]


# --- copy from the global library --------------------------------------------------------------


def test_copy_from_global_creates_an_independent_copy(
    client: TestClient, platform_admin: dict
) -> None:
    _tenant(client, platform_admin, "Repo Eight", "admin@repoeight.com")
    live = _publish_global(client, platform_admin)
    draft = _ok(
        client.post(
            GLOBAL,
            headers=platform_admin["headers"],
            json={
                "domain": "Insurance",
                "title": "Not yet published",
                "priority": "Low",
                "steps": [{"action": "a", "expected": "b"}],
            },
        )
    )

    # Not entitled yet.
    denied = client.post(f"{R}/copy-from-global", json={"global_case_ids": [live["id"]]})
    assert denied.status_code == 403
    assert _ids(client) == []
    _entitle(client, platform_admin)

    result = _ok(
        client.post(
            f"{R}/copy-from-global",
            json={"global_case_ids": [live["id"], draft["id"], str(uuid.uuid4()), live["id"]]},
        )
    )
    assert (result["copied"], result["skipped"]) == (1, 2)
    by_id = {i["global_case_id"]: i for i in result["items"]}
    assert by_id[live["id"]]["result"] == "copied"
    assert by_id[draft["id"]]["result"] == "unavailable"
    copy = _ok(client.get(f"{R}/test-cases/{by_id[live['id']]['test_case_id']}"))
    assert copy["status"] == "draft" and copy["title"] == "File a total loss claim"
    assert copy["source_global_case_id"] == live["id"] and copy["source_global_version"] == 1
    assert copy["source_global_display_id"] == live["display_id"]
    assert copy["preconditions"] == "A policy exists"
    assert copy["steps"][0]["test_data"] == "n/a"
    # The library's text position became the tenant's own nodes (sub-product is the deepest).
    assert [copy["domain"]["name"], copy["product"]["name"], copy["module"]["name"]] == [
        "Insurance",
        "Fleet",
        "Total loss",
    ]
    tree = _ok(client.get(f"{R}/hierarchy"))
    assert {p["name"] for p in tree["products"]} == {"Motor", "Fleet"}
    assert {m["name"] for m in tree["modules"]} == {"Claims", "Total loss"}

    # Copying again is skipped unless asked for; the second copy is its own case.
    again = _ok(client.post(f"{R}/copy-from-global", json={"global_case_ids": [live["id"]]}))
    assert again["items"][0]["result"] == "already_copied"
    assert again["items"][0]["test_case_id"] == copy["id"]
    twice = _ok(
        client.post(
            f"{R}/copy-from-global", json={"global_case_ids": [live["id"]], "copy_again": True}
        )
    )
    assert twice["copied"] == 1 and twice["items"][0]["test_case_id"] != copy["id"]
    assert len(_ids(client, source="global")) == 2
    # Nodes were reused, not duplicated.
    assert len(_ok(client.get(f"{R}/hierarchy"))["domains"]) == 1

    # Independence: editing the copy leaves the library alone; retiring the library case
    # leaves the copy.
    _ok(client.patch(f"{R}/test-cases/{copy['id']}", json={"title": "My own wording here"}))
    lib = _ok(client.get(f"{GLOBAL}/{live['id']}", headers=platform_admin["headers"]))
    assert lib["current_version"]["title"] == "File a total loss claim"
    _ok(client.post(f"{GLOBAL}/{live['id']}/retire", headers=platform_admin["headers"]))
    assert _ok(client.get(f"{R}/test-cases/{copy['id']}"))["title"] == "My own wording here"
    gone = _ok(
        client.post(
            f"{R}/copy-from-global", json={"global_case_ids": [live["id"]], "copy_again": True}
        )
    )
    assert gone["items"][0]["result"] == "unavailable"


def test_a_copy_reports_the_librarys_newer_version(
    client: TestClient, platform_admin: dict
) -> None:
    _tenant(client, platform_admin, "Repo Newer", "admin@reponewer.com")
    live = _publish_global(client, platform_admin)
    _entitle(client, platform_admin)
    copied = _ok(client.post(f"{R}/copy-from-global", json={"global_case_ids": [live["id"]]}))
    case_id = copied["items"][0]["test_case_id"]

    def shown() -> tuple[int | None, int | None]:
        row = next(i for i in _ok(client.get(f"{R}/test-cases"))["items"] if i["id"] == case_id)
        detail = _ok(client.get(f"{R}/test-cases/{case_id}"))
        assert detail["library_current_version"] == row["library_current_version"]
        return row["source_global_version"], row["library_current_version"]

    assert shown() == (1, 1)

    # The library publishes version 2: the copy stays on 1 and says 2 is available.
    _ok(
        client.patch(
            f"{GLOBAL}/{live['id']}",
            headers=platform_admin["headers"],
            json={"title": "File a total loss claim, revised"},
        )
    )
    _ok(client.post(f"{GLOBAL}/{live['id']}/publish", headers=platform_admin["headers"]))
    assert shown() == (1, 2)

    # A retired library case has nothing to compare against.
    _ok(client.post(f"{GLOBAL}/{live['id']}/retire", headers=platform_admin["headers"]))
    assert shown() == (1, None)


def test_copy_creates_a_general_product_when_a_module_has_none(
    client: TestClient, platform_admin: dict
) -> None:
    _tenant(client, platform_admin, "Repo Nine", "admin@reponine.com")
    _entitle(client, platform_admin)
    only_domain = _publish_global(
        client,
        platform_admin,
        product=None,
        sub_product=None,
        module=None,
        submodule=None,
        title="Domain only case",
    )
    with_module = _publish_global(
        client,
        platform_admin,
        product=None,
        sub_product=None,
        submodule=None,
        title="Module without product",
    )
    out = _ok(
        client.post(
            f"{R}/copy-from-global",
            json={"global_case_ids": [only_domain["id"], with_module["id"]]},
        )
    )
    first = _ok(client.get(f"{R}/test-cases/{out['items'][0]['test_case_id']}"))
    second = _ok(client.get(f"{R}/test-cases/{out['items'][1]['test_case_id']}"))
    assert first["domain"]["name"] == "Insurance" and first["product"] is None
    assert second["product"]["name"] == "General" and second["module"]["name"] == "Claims"


# --- access and isolation ----------------------------------------------------------------------


def test_permissions_per_role(client: TestClient, platform_admin: dict) -> None:
    tenant_id = _tenant(client, platform_admin, "Repo Ten", "admin@repoten.com")
    _entitle(client, platform_admin)
    case = _case(client)
    live = _publish_global(client, platform_admin)

    def user(email: str, role: str) -> TestClient:
        _ok(
            client.post(
                "/api/v1/users",
                json={"email": email, "name": role, "role": role, "password": "UserPassw0rd!"},
            )
        )
        other = TestClient(client.app)
        _login_and_verify(other, tenant_id, email, "UserPassw0rd!")
        return other

    tester = user("tester@repoten.com", "tester")
    assert tester.get(f"{R}/test-cases").status_code == 200  # repository.view
    # ADR-182: a tester sees only the cases allocated to them; this one is not.
    assert tester.get(f"{R}/test-cases/{case['id']}").status_code == 404
    assert tester.get(f"{R}/hierarchy").status_code == 200
    for method, path, body in [
        ("post", "/test-cases", _case_body()),
        ("patch", f"/test-cases/{case['id']}", {"priority": "Low"}),
        ("delete", f"/test-cases/{case['id']}", None),
        ("post", "/test-cases/bulk", {"action": "delete", "test_case_ids": [case["id"]]}),
        ("post", "/domains", {"name": "Nope"}),
        ("post", "/copy-from-global", {"global_case_ids": [live["id"]]}),
    ]:
        kwargs = {"json": body} if body is not None else {}
        assert getattr(tester, method)(f"{R}{path}", **kwargs).status_code == 403, path
    assert _ok(client.get(f"{R}/test-cases/{case['id']}"))["priority"] == "High"  # untouched

    # A custom role without any repository permission is refused everywhere.
    role = _ok(
        client.post("/api/v1/roles", json={"name": "Reporter", "permission_codes": ["report.view"]})
    )
    _ok(
        client.post(
            "/api/v1/users",
            json={
                "email": "rep@repoten.com",
                "name": "Rep",
                "role_id": role["id"],
                "password": "UserPassw0rd!",
            },
        )
    )
    reporter = TestClient(client.app)
    _login_and_verify(reporter, tenant_id, "rep@repoten.com", "UserPassw0rd!")
    assert reporter.get(f"{R}/test-cases").status_code == 403
    assert reporter.get(f"{R}/hierarchy").status_code == 403

    # Signed out: refused.
    assert TestClient(client.app).get(f"{R}/test-cases").status_code == 401


def test_tenants_cannot_see_or_change_each_others_repository(
    client: TestClient, platform_admin: dict
) -> None:
    _tenant(client, platform_admin, "Repo Eleven", "admin@repoeleven.com")
    d = _domain(client)
    p = _product(client, d["id"])
    m = _module(client, p["id"])
    case = _case(client, repo_module_id=m["id"])

    other = TestClient(client.app)
    _tenant(other, platform_admin, "Repo Twelve", "admin@repotwelve.com")
    assert _ids(other) == []
    assert _ok(other.get(f"{R}/hierarchy"))["domains"] == []
    cid = case["id"]
    assert other.get(f"{R}/test-cases/{cid}").status_code == 404
    assert other.patch(f"{R}/test-cases/{cid}", json={"priority": "Low"}).status_code == 404
    assert other.delete(f"{R}/test-cases/{cid}").status_code == 404
    bulk = _ok(
        other.post(f"{R}/test-cases/bulk", json={"action": "delete", "test_case_ids": [cid]})
    )
    assert bulk["failed"] == 1
    assert other.patch(f"{R}/domains/{d['id']}", json={"name": "Hijacked"}).status_code == 404
    assert other.delete(f"{R}/products/{p['id']}").status_code == 404
    assert other.post(f"{R}/products", json={"domain_id": d["id"], "name": "X"}).status_code == 404
    # Cannot file a case under the other tenant's node either.
    cross = other.post(f"{R}/test-cases", json=_case_body(repo_module_id=m["id"]))
    assert cross.status_code == 404
    assert _ok(client.get(f"{R}/test-cases/{cid}"))["title"] == "Decline an expired card"


def test_project_endpoints_do_not_see_repository_cases(
    client: TestClient, platform_admin: dict
) -> None:
    _tenant(client, platform_admin, "Repo Thirteen", "admin@repothirteen.com")
    case = _case(client)
    assert client.get(f"/api/v1/test-cases/{case['id']}").status_code == 404
    listing = _ok(client.get("/api/v1/test-cases"))
    rows = listing["items"] if isinstance(listing, dict) else listing
    assert case["id"] not in [r["id"] for r in rows]
    assert (
        client.patch(f"/api/v1/test-cases/{case['id']}", json={"priority": "Low"}).status_code
        == 404
    )


def test_concurrent_creates_of_the_same_name_yield_one_winner(
    client: TestClient, platform_admin: dict
) -> None:
    tenant_id = _tenant(client, platform_admin, "Repo Fourteen", "admin@repofourteen.com")
    clients = [client]
    for _ in range(3):
        extra = TestClient(client.app)
        _login_and_verify(extra, tenant_id, "admin@repofourteen.com", "AdminPassw0rd!")
        clients.append(extra)
    statuses: list[int] = []
    barrier = threading.Barrier(len(clients))

    def go(c: TestClient) -> None:
        barrier.wait()
        statuses.append(c.post(f"{R}/domains", json={"name": "Racing"}).status_code)

    threads = [threading.Thread(target=go, args=(c,)) for c in clients]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(statuses) == [200, 409, 409, 409], statuses
    domains = _ok(client.get(f"{R}/hierarchy"))["domains"]
    assert [d["name"] for d in domains] == ["Racing"]


def test_concurrent_edits_with_the_same_version_yield_one_winner(
    client: TestClient, platform_admin: dict
) -> None:
    tenant_id = _tenant(client, platform_admin, "Repo Fifteen", "admin@repofifteen.com")
    case = _case(client)
    clients = [client]
    for _ in range(2):
        extra = TestClient(client.app)
        _login_and_verify(extra, tenant_id, "admin@repofifteen.com", "AdminPassw0rd!")
        clients.append(extra)
    statuses: list[int] = []
    barrier = threading.Barrier(len(clients))

    def go(c: TestClient, n: int) -> None:
        barrier.wait()
        statuses.append(
            c.patch(
                f"{R}/test-cases/{case['id']}",
                json={"title": f"Edited by writer {n} here", "expected_version": 1},
            ).status_code
        )

    threads = [threading.Thread(target=go, args=(c, i)) for i, c in enumerate(clients)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(statuses) == [200, 409, 409], statuses
    assert _ok(client.get(f"{R}/test-cases/{case['id']}"))["row_version"] == 2


def test_repository_actions_are_audited(
    client: TestClient, platform_admin: dict, owner_engine
) -> None:
    tenant_id = _tenant(client, platform_admin, "Repo Sixteen", "admin@reposixteen.com")
    case = _case(client)
    _ok(client.patch(f"{R}/test-cases/{case['id']}", json={"priority": "Low"}))
    client.delete(f"{R}/test-cases/{case['id']}")
    with owner_engine.connect() as conn:
        actions = [
            r[0]
            for r in conn.execute(
                text("select action from audit_logs where tenant_id = :t order by created_at"),
                {"t": tenant_id},
            )
        ]
    for expected in (
        "repository.testcase.created",
        "repository.testcase.updated",
        "repository.testcase.deleted",
    ):
        assert expected in actions
