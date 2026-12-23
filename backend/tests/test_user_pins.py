"""Wave 2.5 (N12): favourites and recents stored per user on the server.

Any signed-in user reads and replaces only their own two lists. The server checks the same
rules the browser does (known record type, an in-app path, a size cap) because the browser
copy can be tampered with.
"""

from fastapi.testclient import TestClient

from tests.test_rbac_matrix import ROLES, become, mx  # noqa: F401  (mx is a fixture)

API = "/api/v1"


def _item(i: int, **over) -> dict:
    base = {
        "type": "defect",
        "id": f"00000000-0000-0000-0000-{i:012d}",
        "title": f"Defect {i}",
        "url": f"/defects/00000000-0000-0000-0000-{i:012d}",
        "at": 1_700_000_000_000 + i,
    }
    base.update(over)
    return base


def test_lists_start_empty(client: TestClient, mx: dict) -> None:  # noqa: F811
    become(client, mx, "tester")
    r = client.get(f"{API}/me/pins")
    assert r.status_code == 200, r.text
    assert r.json()["data"] == {"favourites": [], "recents": []}


def test_saved_lists_come_back_in_order(client: TestClient, mx: dict) -> None:  # noqa: F811
    become(client, mx, "tester")
    items = [_item(2), _item(1)]
    r = client.put(f"{API}/me/pins/favourites", json={"items": items})
    assert r.status_code == 200, r.text
    got = client.get(f"{API}/me/pins").json()["data"]
    assert got["favourites"] == items
    assert got["recents"] == []


def test_a_second_save_replaces_the_first(client: TestClient, mx: dict) -> None:  # noqa: F811
    become(client, mx, "tester")
    client.put(f"{API}/me/pins/recents", json={"items": [_item(1), _item(2)]})
    client.put(f"{API}/me/pins/recents", json={"items": [_item(3)]})
    assert client.get(f"{API}/me/pins").json()["data"]["recents"] == [_item(3)]


def test_every_role_sees_only_their_own_lists(client: TestClient, mx: dict) -> None:  # noqa: F811
    for n, who in enumerate(ROLES):
        become(client, mx, who)
        r = client.put(f"{API}/me/pins/favourites", json={"items": [_item(n)]})
        assert r.status_code == 200, (who, r.text)
    for n, who in enumerate(ROLES):
        become(client, mx, who)
        assert client.get(f"{API}/me/pins").json()["data"]["favourites"] == [_item(n)], who


def test_a_tampered_list_is_refused(client: TestClient, mx: dict) -> None:  # noqa: F811
    become(client, mx, "tester")
    bad_items = [
        _item(1, url="https://evil.example.com/x"),
        _item(1, url="//evil.example.com/x"),
        _item(1, type="user"),
        _item(1, title=""),
        _item(1, title="x" * 301),
    ]
    for bad in bad_items:
        r = client.put(f"{API}/me/pins/favourites", json={"items": [bad]})
        assert r.status_code == 422, (bad, r.status_code)
    assert client.get(f"{API}/me/pins").json()["data"]["favourites"] == []


def test_an_unknown_list_name_or_an_oversize_list_is_refused(
    client: TestClient,
    mx: dict,  # noqa: F811
) -> None:
    become(client, mx, "tester")
    assert client.put(f"{API}/me/pins/starred", json={"items": []}).status_code == 422
    too_many = [_item(i) for i in range(31)]
    assert client.put(f"{API}/me/pins/favourites", json={"items": too_many}).status_code == 422
    assert client.put(f"{API}/me/pins/recents", json={"items": too_many[:9]}).status_code == 422
    assert client.put(f"{API}/me/pins/recents", json={"items": too_many[:8]}).status_code == 200


def test_duplicate_records_in_one_list_are_refused(client: TestClient, mx: dict) -> None:  # noqa: F811
    become(client, mx, "tester")
    r = client.put(f"{API}/me/pins/favourites", json={"items": [_item(1), _item(1)]})
    assert r.status_code == 422


def test_signed_out_requests_are_refused(client: TestClient) -> None:
    assert client.get(f"{API}/me/pins").status_code == 401
    assert client.put(f"{API}/me/pins/favourites", json={"items": []}).status_code == 401
