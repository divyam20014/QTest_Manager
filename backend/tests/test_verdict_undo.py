"""Wave 3.2: undo a just-recorded step verdict.

The Execution Console shows "Marked Pass · Undo" for five seconds after a one-key verdict.
Undo clears the step back to "not recorded" (re-recording over an existing verdict never
could), with the same rights and run-state rules as recording one.
"""

from fastapi.testclient import TestClient
from sqlalchemy import text

from tests.test_execution import _setup_admin_project_and_case

API = "/api/v1"


def _run_with_steps(client: TestClient, platform_admin: dict, extra_case: bool = True):
    _, project, case = _setup_admin_project_and_case(client, platform_admin)
    ids = [case["id"]]
    if extra_case:
        # A second case keeps the run open when the first is fully recorded (ADR-070).
        from tests.test_execution import _create_approved_case

        ids.append(_create_approved_case(client, project["id"], "Second case")["id"])
    run = client.post(
        f"{API}/projects/{project['id']}/test-runs",
        json={"name": "Undo run", "run_type": "Smoke", "test_case_ids": ids},
    ).json()["data"]
    rc = next(c for c in run["cases"] if c["test_case_id"] == case["id"])
    steps = client.get(f"{API}/test-run-cases/{rc['id']}/steps").json()["data"]
    return run, rc["id"], steps


def _case(client: TestClient, run_id: str, rc_id: str) -> dict:
    run = client.get(f"{API}/test-runs/{run_id}").json()["data"]
    return next(c for c in run["cases"] if c["id"] == rc_id)


def _verdict(client: TestClient, step_id: str, verdict: str):
    return client.post(f"{API}/execution-steps/{step_id}/verdict", json={"verdict": verdict})


def _undo(client: TestClient, step_id: str):
    return client.post(f"{API}/execution-steps/{step_id}/verdict/undo")


def test_undo_clears_the_verdict_and_the_case_goes_back_to_pending(
    client: TestClient, platform_admin: dict
) -> None:
    run, rc_id, steps = _run_with_steps(client, platform_admin)
    assert _verdict(client, steps[0]["id"], "pass").status_code == 200
    assert _case(client, run["id"], rc_id)["status"] == "in_progress"

    got = _undo(client, steps[0]["id"])
    assert got.status_code == 200, got.text
    assert got.json()["data"]["verdict"] is None
    case = _case(client, run["id"], rc_id)
    assert case["status"] == "pending"
    assert case["passed_count"] == 0


def test_undo_of_one_of_several_keeps_the_case_in_progress(
    client: TestClient, platform_admin: dict
) -> None:
    run, rc_id, steps = _run_with_steps(client, platform_admin)
    _verdict(client, steps[0]["id"], "pass")
    _verdict(client, steps[1]["id"], "ignore")
    assert _undo(client, steps[1]["id"]).status_code == 200
    case = _case(client, run["id"], rc_id)
    assert case["status"] == "in_progress"
    assert (case["passed_count"], case["ignored_count"]) == (1, 0)


def test_undoing_the_last_step_of_a_passed_case_reopens_it(
    client: TestClient, platform_admin: dict
) -> None:
    run, rc_id, steps = _run_with_steps(client, platform_admin)
    for s in steps:
        _verdict(client, s["id"], "pass")
    done = _case(client, run["id"], rc_id)
    assert done["status"] == "passed" and done["completed_at"] is not None

    assert _undo(client, steps[-1]["id"]).status_code == 200
    case = _case(client, run["id"], rc_id)
    assert case["status"] == "in_progress"
    assert case["completed_at"] is None


def test_undo_on_a_step_with_no_verdict_is_harmless(
    client: TestClient, platform_admin: dict
) -> None:
    run, rc_id, steps = _run_with_steps(client, platform_admin)
    got = _undo(client, steps[0]["id"])
    assert got.status_code == 200, got.text
    assert got.json()["data"]["verdict"] is None
    assert _case(client, run["id"], rc_id)["status"] == "pending"


def test_undo_is_refused_once_the_run_is_finished_or_paused(
    client: TestClient, platform_admin: dict
) -> None:
    run, _, steps = _run_with_steps(client, platform_admin)
    _verdict(client, steps[0]["id"], "pass")
    assert client.post(f"{API}/test-runs/{run['id']}/pause").status_code == 200
    assert _undo(client, steps[0]["id"]).status_code == 409
    client.post(f"{API}/test-runs/{run['id']}/resume")
    assert client.post(f"{API}/test-runs/{run['id']}/finish").status_code == 200
    refused = _undo(client, steps[0]["id"])
    assert refused.status_code == 409
    assert "finished" in refused.json()["error"]["message"].lower()


def test_undo_is_audited_with_the_previous_verdict(
    client: TestClient, platform_admin: dict, owner_engine
) -> None:
    _, _, steps = _run_with_steps(client, platform_admin)
    _verdict(client, steps[0]["id"], "ignore")
    _undo(client, steps[0]["id"])
    with owner_engine.begin() as conn:
        rows = conn.execute(
            text(
                "SELECT metadata FROM audit_logs WHERE action = 'executionstep.verdict_cleared' "
                "AND entity_id = :s"
            ),
            {"s": steps[0]["id"]},
        ).all()
    assert len(rows) == 1
    assert rows[0][0]["changes"]["verdict"] == {"from": "ignore", "to": None}


def test_signed_out_undo_is_refused(client: TestClient) -> None:
    got = client.post(f"{API}/execution-steps/00000000-0000-0000-0000-000000000001/verdict/undo")
    assert got.status_code == 401
