"""ADR-156 (Phase 5): target release, fixed-in build, verify-before-close and who may verify."""

import pytest

from tests.test_defect_standard import change_status, get_defect, make_defect, set_status
from tests.test_task_planning import _ok, _sign_in
from tests.test_test_case_standard import setup_env

API = "/api/v1"


def _world(client, platform_admin) -> dict:
    env = setup_env(client, platform_admin)
    return {**env, "project": env["project_id"]}


def _release(client, env, name="Release 1.0") -> dict:
    return _ok(client.post(f"{API}/projects/{env['project_id']}/releases", json={"name": name}))


def _build(client, env, name="build-7", **extra) -> dict:
    return _ok(
        client.post(f"{API}/projects/{env['project_id']}/builds", json={"name": name, **extra})
    )


def _fixed(client, owner_engine, defect: dict, **extra) -> None:
    set_status(owner_engine, defect["id"], "In Progress")
    response = change_status(client, defect["id"], "Fixed", resolution="Fixed", **extra)
    assert response.status_code == 200, response.text


def _require(client, on=True) -> None:
    _ok(client.patch(f"{API}/settings", json={"require_verify_before_close": on}))


def test_a_defect_records_its_target_release_and_the_build_with_the_fix(
    client, platform_admin
) -> None:
    env = _world(client, platform_admin)
    release = _release(client, env)
    build = _build(client, env, release_id=release["id"])

    made = make_defect(client, env, target_release_id=release["id"])
    assert (made["target_release_name"], made["fixed_in_build_id"]) == ("Release 1.0", None)

    changed = _ok(
        client.patch(
            f"{API}/defects/{made['id']}",
            json={"fixed_in_build_id": build["id"], "expected_version": made["row_version"]},
        )
    )
    assert changed["fixed_in_build_name"] == "build-7"
    again = get_defect(client, made["id"])
    assert (again["target_release_name"], again["fixed_in_build_name"]) == (
        "Release 1.0",
        "build-7",
    )
    cleared = _ok(client.patch(f"{API}/defects/{made['id']}", json={"target_release_id": None}))
    assert cleared["target_release_id"] is None and cleared["fixed_in_build_name"] == "build-7"


def test_wrong_releases_and_builds_are_refused(client, platform_admin) -> None:
    env = _world(client, platform_admin)
    other = _ok(client.post(f"{API}/projects", json={"name": "Other", "priority": "High"}))
    elsewhere_release = _ok(
        client.post(f"{API}/projects/{other['id']}/releases", json={"name": "Elsewhere"})
    )
    elsewhere_build = _ok(
        client.post(f"{API}/projects/{other['id']}/builds", json={"name": "elsewhere-1"})
    )
    release = _release(client, env)
    other_release = _release(client, env, "Release 2.0")
    build = _build(client, env, release_id=release["id"])
    made = make_defect(client, env)

    for changes, field in (
        ({"target_release_id": elsewhere_release["id"]}, "target_release_id"),
        ({"fixed_in_build_id": elsewhere_build["id"]}, "fixed_in_build_id"),
        (
            {"fixed_in_build_id": build["id"], "fixed_in_release_id": other_release["id"]},
            "fixed_in_build_id",
        ),
    ):
        response = client.patch(f"{API}/defects/{made['id']}", json=changes)
        assert response.status_code == 422, response.text
        assert field in response.json()["error"]["fields"]
    assert get_defect(client, made["id"])["fixed_in_build_id"] is None


def test_the_organization_can_require_a_fix_to_be_verified_before_it_is_closed(
    client, platform_admin, owner_engine
) -> None:
    env = _world(client, platform_admin)
    _require(client)
    defect = make_defect(client, env)
    _fixed(client, owner_engine, defect)
    _ok(change_status(client, defect["id"], "Retest"))

    refused = change_status(client, defect["id"], "Closed", verification_confirmed=True)
    assert refused.status_code == 409, refused.text
    assert "Verified" in refused.json()["error"]["message"]
    _ok(change_status(client, defect["id"], "Verified"))
    _ok(change_status(client, defect["id"], "Closed", verification_confirmed=True))


def test_without_the_setting_a_retested_fix_can_still_be_closed_directly(
    client, platform_admin, owner_engine
) -> None:
    env = _world(client, platform_admin)
    defect = make_defect(client, env)
    _fixed(client, owner_engine, defect)
    _ok(change_status(client, defect["id"], "Retest"))

    _ok(change_status(client, defect["id"], "Closed", verification_confirmed=True))


@pytest.mark.parametrize("target", ["Verified", "Closed"])
def test_nobody_but_an_admin_verifies_or_closes_their_own_fix(
    client, platform_admin, owner_engine, target: str
) -> None:
    env = _world(client, platform_admin)
    lead = _sign_in(client, env, "lead", "qa_lead")
    second = _sign_in(client, env, "second", "qa_lead")
    defect = make_defect(client, env)
    set_status(owner_engine, defect["id"], "In Progress")
    fixed = change_status(lead, defect["id"], "Fixed", resolution="Fixed")
    assert fixed.status_code == 200, fixed.text
    if target == "Closed":  # a fix is closed from Retest, not straight from Fixed
        assert change_status(lead, defect["id"], "Retest").status_code == 200
    extra = {"verification_confirmed": True} if target == "Closed" else {}

    own = change_status(lead, defect["id"], target, **extra)
    assert own.status_code == 403, own.text
    assert "someone else" in own.json()["error"]["message"]
    assert change_status(second, defect["id"], target, **extra).status_code == 200


def test_an_admin_may_verify_a_fix_they_marked(client, platform_admin, owner_engine) -> None:
    env = _world(client, platform_admin)
    defect = make_defect(client, env)
    _fixed(client, owner_engine, defect)

    _ok(change_status(client, defect["id"], "Verified"))


def test_the_setting_is_read_and_changed_with_the_other_settings(client, platform_admin) -> None:
    env = _world(client, platform_admin)
    assert _ok(client.get(f"{API}/settings"))["require_verify_before_close"] is False
    _require(client)
    assert _ok(client.get(f"{API}/settings"))["require_verify_before_close"] is True
    assert env
