"""Stage 2 (4.6): per-entity lists are capped, and listing comments or attachments does
not cost more queries per row.

Comments, attachments and the per-entity timelines grow with use; they used to return every
row.  They now return the newest `limit` rows (default 500, at most 2,000), still oldest
first, and the author/uploader names are loaded in one query rather than one per row.
"""

from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.engine import Engine

from tests.test_comments import _create_defect, _create_user, _setup_case


def _queries(action) -> int:
    seen: list[str] = []

    def count(conn, cursor, statement, *args) -> None:
        seen.append(statement)

    event.listen(Engine, "before_cursor_execute", count)
    try:
        action()
    finally:
        event.remove(Engine, "before_cursor_execute", count)
    return len(seen)


def _comment(client: TestClient, case_id: str, body: str, mention: str | None = None) -> None:
    payload: dict = {"body": body}
    if mention:
        payload["mentioned_user_ids"] = [mention]
    assert client.post(f"/api/v1/test-cases/{case_id}/comments", json=payload).status_code == 200


def test_comment_list_costs_the_same_queries_for_one_comment_or_many(
    client: TestClient, platform_admin: dict
) -> None:
    _, project_id, case_id = _setup_case(client, platform_admin)
    tester = _create_user(client, "t@horizon.com", "Tester One", "tester", "TesterPassw0rd!")
    client.post(f"/api/v1/projects/{project_id}/members", json={"user_id": tester})
    url = f"/api/v1/test-cases/{case_id}/comments"

    _comment(client, case_id, "first", tester)
    one = _queries(lambda: client.get(url))
    for i in range(7):
        _comment(client, case_id, f"more {i}", tester)
    many = _queries(lambda: client.get(url))

    assert len(client.get(url).json()["data"]) == 8
    assert many == one


def test_attachment_list_costs_the_same_queries_for_one_file_or_many(
    client: TestClient, platform_admin: dict
) -> None:
    _, _, case_id = _setup_case(client, platform_admin)
    url = f"/api/v1/test-cases/{case_id}/attachments"

    def upload(n: int) -> None:
        r = client.post(url, files={"file": (f"e{n}.txt", b"x", "text/plain")})
        assert r.status_code == 200, r.text

    upload(0)
    one = _queries(lambda: client.get(url))
    for n in range(1, 6):
        upload(n)
    many = _queries(lambda: client.get(url))

    assert len(client.get(url).json()["data"]) == 6
    assert many == one


def test_comment_list_returns_the_newest_rows_oldest_first(
    client: TestClient, platform_admin: dict
) -> None:
    _, _, case_id = _setup_case(client, platform_admin)
    for i in range(5):
        _comment(client, case_id, f"c{i}")
    url = f"/api/v1/test-cases/{case_id}/comments"

    assert [c["body"] for c in client.get(url).json()["data"]] == [f"c{i}" for i in range(5)]
    assert [c["body"] for c in client.get(f"{url}?limit=2").json()["data"]] == ["c3", "c4"]


def test_attachment_list_returns_the_newest_rows(client: TestClient, platform_admin: dict) -> None:
    _, _, case_id = _setup_case(client, platform_admin)
    url = f"/api/v1/test-cases/{case_id}/attachments"
    for n in range(4):
        client.post(url, files={"file": (f"f{n}.txt", b"x", "text/plain")})

    names = [a["file_name"] for a in client.get(f"{url}?limit=2").json()["data"]]
    assert names == ["f3.txt", "f2.txt"]  # attachments already list newest first


def test_test_case_history_is_capped_to_the_newest_events_oldest_first(
    client: TestClient, platform_admin: dict
) -> None:
    _, _, case_id = _setup_case(client, platform_admin)
    for i in range(4):
        _comment(client, case_id, f"c{i}")
    url = f"/api/v1/test-cases/{case_id}/history"

    full = client.get(url).json()["data"]
    assert len(full) >= 5
    capped = client.get(f"{url}?limit=3").json()["data"]
    assert [e["id"] for e in capped] == [e["id"] for e in full][-3:]


def test_defect_history_accepts_a_limit(client: TestClient, platform_admin: dict) -> None:
    _, project_id, _ = _setup_case(client, platform_admin)
    defect = _create_defect(client, project_id)
    for status in ("Assigned", "In Progress"):
        r = client.patch(f"/api/v1/defects/{defect['id']}/status", json={"status": status})
        assert r.status_code == 200, r.text
    url = f"/api/v1/defects/{defect['id']}/history"

    full = client.get(url).json()["data"]
    capped = client.get(f"{url}?limit=1").json()["data"]
    assert len(full) >= 2
    assert [e["id"] for e in capped] == [full[-1]["id"]]


def test_a_limit_outside_the_range_is_rejected(client: TestClient, platform_admin: dict) -> None:
    _, _, case_id = _setup_case(client, platform_admin)
    url = f"/api/v1/test-cases/{case_id}/comments"
    assert client.get(f"{url}?limit=0").status_code == 422
    assert client.get(f"{url}?limit=2001").status_code == 422
