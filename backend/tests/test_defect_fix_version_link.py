"""The defect form's "Fix Version / Target Milestone" lets a person pick a release by name.
Release readiness looks only at the structured target release, so a picked release name
must link the release, or the defect never counts toward that release."""

from tests.test_defect_fix_loop import _release, _world
from tests.test_defect_standard import get_defect, make_defect
from tests.test_task_planning import _ok

API = "/api/v1"


def test_a_fix_version_that_names_a_release_links_that_release(client, platform_admin) -> None:
    env = _world(client, platform_admin)
    release = _release(client, env, "Release 2.0")

    made = make_defect(client, env, fix_version="release 2.0 ")  # as typed: case and spaces differ

    assert made["target_release_id"] == release["id"]
    assert made["fix_version"] == "release 2.0"


def test_a_free_text_version_links_nothing(client, platform_admin) -> None:
    env = _world(client, platform_admin)
    _release(client, env, "Release 2.0")

    made = make_defect(client, env, fix_version="9.9.9-hotfix")

    assert made["target_release_id"] is None


def test_an_explicit_release_is_never_replaced_by_the_typed_name(client, platform_admin) -> None:
    env = _world(client, platform_admin)
    first = _release(client, env, "Release 1.0")
    _release(client, env, "Release 2.0")

    made = make_defect(client, env, target_release_id=first["id"], fix_version="Release 2.0")

    assert made["target_release_id"] == first["id"]


def test_changing_the_fix_version_to_a_release_name_links_it(client, platform_admin) -> None:
    env = _world(client, platform_admin)
    release = _release(client, env, "Release 3.0")
    made = make_defect(client, env)
    assert made["target_release_id"] is None

    changed = _ok(
        client.patch(
            f"{API}/defects/{made['id']}",
            json={"fix_version": "Release 3.0", "expected_version": made["row_version"]},
        )
    )

    assert changed["target_release_id"] == release["id"]
    assert get_defect(client, made["id"])["target_release_id"] == release["id"]
