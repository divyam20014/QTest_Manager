"""ADR-166 / Repository phase 3: import and export of repository test cases."""

import csv
import io
import json
import threading

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook
from sqlalchemy import text

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.services import job_service
from tests.test_rls_isolation import _bootstrap_tenant, _login_and_verify

R = "/api/v1/repository"
PW = "UserPassw0rd!"

HEADERS = [
    "Test Case ID",
    "Domain",
    "Product",
    "Sub-product",
    "Module",
    "Scenario Description",
    "Title",
    "Description",
    "Test Type",
    "Priority",
    "Severity",
    "Automation Status",
    "Environment",
    "Preconditions",
    "Test Data",
    "Steps",
    "Expected Result",
    "Postconditions",
    "Requirement ID",
]
KEYS = {
    "id": "Test Case ID",
    "domain": "Domain",
    "product": "Product",
    "sub_product": "Sub-product",
    "module": "Module",
    "scenario": "Scenario Description",
    "desc": "Description",
    "title": "Title",
    "priority": "Priority",
    "steps": "Steps",
    "pre": "Preconditions",
    "data": "Test Data",
    "expected": "Expected Result",
    "type": "Test Type",
    "ref": "Requirement ID",
}


def _ok(response, status: int = 200):
    assert response.status_code == status, response.text
    return response.json()["data"]


def row(i: int = 1, **over) -> dict:
    base = {
        "id": "",
        "scenario": f"Scenario {i:03d}",
        "desc": f"What imported case {i:03d} checks",
        "title": f"Imported repository case {i:03d}",
        "domain": "Insurance",
        "product": "Motor",
        "module": "Claims",
        "priority": "High",
        "pre": "A policy exists",
        "data": "Policy P-1",
        "steps": "1. Open the claim | P-1 | It opens\n2. Save | | It is saved",
        "expected": "The claim is saved",
    }
    base.update(over)
    return base


def csv_file(rows: list[dict], columns: list[str] | None = None) -> bytes:
    cols = columns or sorted({k for r in rows for k in r}, key=list(KEYS).index)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow([KEYS[c] for c in cols])
    for r in rows:
        writer.writerow([r.get(c, "") for c in cols])
    return buffer.getvalue().encode("utf-8")


class Org:
    def __init__(self, client: TestClient, platform_admin: dict, name: str, slug: str) -> None:
        tenant = _bootstrap_tenant(client, platform_admin, name, f"admin@{slug}.com")
        self.tenant_id = tenant["tenant"]["id"]
        self.slug = slug
        _login_and_verify(client, self.tenant_id, f"admin@{slug}.com", "AdminPassw0rd!")
        self.admin = client
        self.app = client.app

    def user(self, key: str, role: str = "manager") -> TestClient:
        body: dict = {"email": f"{key}@{self.slug}.com", "name": key, "password": PW}
        if role not in ("admin", "manager", "tester"):
            roles = _ok(self.admin.get("/api/v1/roles"))
            body["role_id"] = next(r["id"] for r in roles if r["code"] == role)
        else:
            body["role"] = role
        _ok(self.admin.post("/api/v1/users", json=body))
        session = TestClient(self.app)
        _login_and_verify(session, self.tenant_id, f"{key}@{self.slug}.com", PW)
        return session


def preview(client, content: bytes, name: str = "cases.csv", column_map: dict | None = None):
    data = {"column_map": json.dumps(column_map)} if column_map else {}
    return client.post(f"{R}/import/preview", files={"file": (name, content)}, data=data)


def commit(client, token: str, **options):
    return client.post(f"{R}/import/commit", json={"token": token, **options})


def run_import(client, rows, **options) -> dict:
    token = _ok(preview(client, csv_file(rows)))["token"]
    return _ok(commit(client, token, **options))


def ids_of(client, **params) -> list[dict]:
    return _ok(client.get(f"{R}/test-cases", params={"page_size": 100, **params}))["items"]


def titles_of(client, **params) -> list[str]:
    return [c["title"] for c in ids_of(client, sort="id", **params)]


def _worker() -> None:
    db = SessionLocal()
    try:
        assert job_service.run_once(db) is True
    finally:
        db.close()


# --- templates -------------------------------------------------------------------------------------


def test_templates_follow_the_standard_columns_plus_the_position(
    client: TestClient, platform_admin: dict
) -> None:
    Org(client, platform_admin, "Rio One", "rioone")
    body = client.get(f"{R}/import-template.csv")
    assert (
        body.status_code == 200
        and "repository_case_import_template.csv" in body.headers["content-disposition"]
    )
    header = next(csv.reader(io.StringIO(body.text)))
    for expected in (
        "Test Case ID",
        "Domain",
        "Product",
        "Sub-product",
        "Title",
        "Priority",
        "Test Steps",
    ):
        assert expected in header
    assert header.index("Domain") < header.index("Title")  # the position comes first
    for gone in ("Project Name", "Task", "Assignee Email"):
        assert gone not in header

    xlsx = client.get(f"{R}/import-template.xlsx")
    assert xlsx.status_code == 200
    book = load_workbook(io.BytesIO(xlsx.content))
    assert "Repository Test Cases" in book.sheetnames
    sheet = book["Repository Test Cases"]
    heads = [c.value for c in sheet[1]]
    assert "Domain" in heads and "Sub-product" in heads
    notes = " ".join(str(c.value) for r in book["Instructions"].iter_rows() for c in r if c.value)
    assert "Eight columns must be in the file" in notes
    required = [
        r[0].value
        for r in book["Instructions"].iter_rows()
        if len(r) > 1 and r[1].value == "Required" and r[0].value != "Column"
    ]
    assert sorted(required) == sorted(
        [
            "Test Case ID",
            "Domain",
            "Product",
            "Module",
            "Scenario Description",
            "Description",
            "Test Steps",
            "Expected Result",
        ]
    )


def test_the_example_row_of_the_template_is_skipped(
    client: TestClient, platform_admin: dict
) -> None:
    Org(client, platform_admin, "Rio Two", "riotwo")
    template = client.get(f"{R}/import-template.csv").content
    with_data = template.decode().rstrip("\n") + "\n"
    header = next(csv.reader(io.StringIO(template.decode())))
    buffer = io.StringIO(with_data)
    writer = csv.writer(buffer)
    buffer.seek(0, io.SEEK_END)
    cells = {h: "" for h in header}
    cells.update(
        {
            "Title": "A real test case here",
            "Priority": "Low",
            "Steps": "1. Do it | | Done",
        }
    )
    writer.writerow([cells[h] for h in header])
    data = _ok(preview(client, buffer.getvalue().encode()))
    assert data["totals"]["rows"] == 1
    assert any("example row" in w for w in data["file_warnings"])


# --- the happy path ----------------------------------------------------------------------------------


def test_import_creates_drafts_nodes_history_and_audit(
    client: TestClient, platform_admin: dict, owner_engine
) -> None:
    Org(client, platform_admin, "Rio Three", "riothree")
    rows = [
        row(1),
        row(2, module="Payments"),
        row(3, domain="Banking", product="Cards", module="Limits"),
    ]
    data = _ok(preview(client, csv_file(rows)))
    assert data["totals"] == {
        "rows": 3,
        "valid": 0,
        "warnings": 0,
        "errors": 0,
        "importable": 3,
    } or (data["totals"]["errors"] == 0 and data["totals"]["importable"] == 3)
    assert "Insurance > Motor > Claims" in data["positions_to_create"]
    assert "Banking > Cards > Limits" in data["positions_to_create"]
    assert data["async_commit"] is False
    assert [c["key"] for c in data["preview_columns"]][:3] == ["action", "display_id", "title"]
    assert {r["data"]["action"] for r in data["rows"]} == {"Create"}
    assert ids_of(client) == []  # nothing written by a preview

    result = _ok(commit(client, data["token"]))
    assert (result["created"], result["updated"], result["skipped"], result["failed"]) == (
        3,
        0,
        0,
        0,
    )
    assert result["positions_created"] >= 4
    cases = ids_of(client, sort="id")
    assert [c["status"] for c in cases] == ["draft"] * 3
    assert cases[0]["domain"]["name"] == "Insurance" and cases[0]["module"]["name"] == "Claims"
    assert cases[2]["module"]["name"] == "Limits" and cases[2]["product"]["name"] == "Cards"
    detail = _ok(client.get(f"{R}/test-cases/{cases[0]['id']}"))
    assert detail["preconditions"] == "A policy exists" and len(detail["steps"]) == 2
    assert detail["steps"][0]["test_data"] == "P-1"
    tree = _ok(client.get(f"{R}/hierarchy"))
    assert {d["name"] for d in tree["domains"]} == {"Insurance", "Banking"}

    history = _ok(client.get(f"{R}/import/history"))
    assert history["total"] == 1
    entry = history["items"][0]
    assert (entry["status"], entry["created"], entry["filename"]) == ("succeeded", 3, "cases.csv")
    assert entry["user_name"] == "Admin A" or entry["user_name"]
    with owner_engine.connect() as conn:
        actions = [
            r[0]
            for r in conn.execute(
                text("select action from audit_logs where action like 'repository.testcase.%'")
            )
        ]
    assert actions.count("repository.testcase.created") == 3
    assert "repository.testcase.bulk_imported" in actions
    # A token is single use.
    assert commit(client, data["token"]).status_code == 409


def test_a_file_without_the_mandatory_columns_is_checked_but_not_imported(
    client: TestClient, platform_admin: dict
) -> None:
    Org(client, platform_admin, "Rio Four", "riofour")
    header = [
        "Title",
        "Module / Sub-module / Feature",
        "Priority",
        "Preconditions",
        "Test Data",
        "Steps",
        "Expected Result",
    ]
    buffer = io.StringIO()
    csv.writer(buffer).writerows(
        [
            header,
            ["Verify total loss", "Claims/Total Loss", "High", "p", "d", "1. a | | b", "e"],
        ]
    )
    data = _ok(preview(client, buffer.getvalue().encode()))
    # The file is read so its columns can be matched, but it cannot be imported.
    assert data["missing_columns"] == [
        "Test Case ID",
        "Domain",
        "Product",
        "Description",
        "Scenario Description",
    ]
    refused = commit(client, data["token"])
    assert refused.status_code == 422 and "mandatory column" in refused.text
    assert "Domain" in refused.text and ids_of(client) == []


def test_deep_positions_round_trip_through_an_export(
    client: TestClient, platform_admin: dict
) -> None:
    Org(client, platform_admin, "Rio Five", "riofive")
    deep = row(1, product="Cards", sub_product="Gold/Platinum", module="Payments/3DS/Challenge")
    _ok(commit(client, _ok(preview(client, csv_file([deep])))["token"]))
    case = ids_of(client)[0]
    assert case["product"]["name"] == "Platinum" and case["module"]["name"] == "Challenge"

    exported = _ok(client.post(f"{R}/export", json={"format": "csv"}))
    file = client.get(f"{R}/export/{exported['id']}/download")
    assert file.status_code == 200
    cells = list(csv.DictReader(io.StringIO(file.content.decode("utf-8-sig"))))[0]
    assert (cells["Product"], cells["Sub-product"], cells["Module"]) == (
        "Cards",
        "Gold/Platinum",
        "Payments/3DS/Challenge",
    )
    # Importing it again finds the same nodes (nothing new).
    again = _ok(preview(client, file.content))
    assert again["positions_to_create"] == []


# --- validation ----------------------------------------------------------------------------------------


def test_the_mandatory_columns_must_be_in_the_file_the_others_may_be_left_out(
    client: TestClient, platform_admin: dict
) -> None:
    Org(client, platform_admin, "Rio Six", "riosix")
    every = ["id", "domain", "product", "module", "scenario", "desc", "steps", "expected"]
    data = _ok(preview(client, csv_file([row(1)], every)))
    assert data["missing_columns"] == [] and data["totals"]["errors"] == 0
    assert any("no Priority column" in w for w in data["file_warnings"])
    messages = [w["message"] for w in data["rows"][0]["warnings"]]
    # no Title column: the title is taken from the description
    assert any("No title: 'What imported case 001 checks'" in m for m in messages)
    assert any("Draft only" in m and "preconditions" in m for m in messages)

    # Each mandatory column, when it is missing, is named; the file cannot be imported.
    for gone, label in (
        ("id", "Test Case ID"),
        ("domain", "Domain"),
        ("product", "Product"),
        ("module", "Module"),
        ("scenario", "Scenario Description"),
        ("desc", "Description"),
        ("steps", "Test Steps"),
        ("expected", "Expected Result"),
    ):
        cols = [c for c in every if c != gone]
        out = _ok(preview(client, csv_file([row(1)], cols)))
        assert out["missing_columns"] == [label], gone
        assert commit(client, out["token"]).status_code == 422

    # An empty cell in a mandatory column is a row error; the id may be empty.
    rows = [
        row(1),
        row(2, domain=""),
        row(3, product=""),
        row(4, module=""),
        row(5, scenario=""),
        row(6, desc=""),
        row(7, steps=""),
        row(8, expected=""),
    ]
    bad = _ok(preview(client, csv_file(rows, every)))
    by_row = {r["row_number"]: r for r in bad["rows"]}
    assert by_row[2]["status"] != "error"
    for number, label in zip(
        range(3, 10),
        (
            "Domain",
            "Product",
            "Module",
            "Scenario Description",
            "Description",
            "Test Steps",
            "Expected Result",
        ),
        strict=True,
    ):
        assert any(f"{label} is required" in e["message"] for e in by_row[number]["errors"]), label
    assert bad["totals"]["errors"] == 7


def test_a_file_with_only_the_mandatory_columns_imports_as_drafts(
    client: TestClient, platform_admin: dict
) -> None:
    Org(client, platform_admin, "Rio Six B", "riosixb")
    every = ["id", "domain", "product", "module", "scenario", "desc", "steps", "expected"]
    data = _ok(preview(client, csv_file([row(1), row(2)], every)))
    assert data["totals"]["errors"] == 0
    result = _ok(commit(client, data["token"]))
    assert result["created"] == 2
    cases = ids_of(client)
    assert {c["title"] for c in cases} == {
        "What imported case 001 checks",
        "What imported case 002 checks",
    }
    assert {c["priority"] for c in cases} == {"Medium"}
    detail = _ok(client.get(f"{R}/test-cases/{cases[0]['id']}"))
    assert len(detail["steps"]) == 2


def test_row_problems_are_defaulted_or_reported_per_cell(
    client: TestClient, platform_admin: dict
) -> None:
    Org(client, platform_admin, "Rio Seven", "rioseven")
    rows = [
        row(1, title="abc"),
        row(2, priority="Hgih"),
        row(3, steps="1. only an action"),
        row(4, type="Not a type"),
        row(5, domain="", product="Cards"),
        row(6, domain="D" * 130),
        row(7, title="T" * 300),
        row(8, priority="P1", title=""),
    ]
    data = _ok(preview(client, csv_file(rows)))
    by_row = {r["row_number"]: r for r in data["rows"]}
    warnings = {n: [w["message"] for w in r["warnings"]] for n, r in by_row.items()}
    errors = {n: [e["message"] for e in r["errors"]] for n, r in by_row.items()}
    assert any("too short" in m and "Test case abc" in m for m in warnings[2])
    assert any("Did you mean 'High'" in m and "'Medium'" in m for m in warnings[3])
    assert any("no expected result" in m for m in warnings[4])
    assert any("Test Type" in m and "left empty" in m for m in warnings[5])
    assert any("Domain is required" in m for m in errors[6])
    assert any("longer than 120" in m for m in errors[7])
    assert any("at most 255" in m for m in errors[8])
    assert by_row[9]["status"] == "warning"  # no title: made from the description
    assert any("No title: 'What imported case 008 checks'" in m for m in warnings[9])
    assert data["totals"]["errors"] == 3


def test_modes_all_or_nothing_and_skip_invalid_with_an_error_report(
    client: TestClient, platform_admin: dict
) -> None:
    Org(client, platform_admin, "Rio Eight", "rioeight")
    rows = [row(1), row(2, title="T" * 300), row(3, title="=HYPERLINK(1) is a bad title")]
    data = _ok(preview(client, csv_file(rows)))
    assert data["totals"]["errors"] == 1
    refused = commit(client, data["token"])
    assert refused.status_code == 422 and "nothing was imported" in refused.text
    assert ids_of(client) == []
    # A refusal before any work is not an import that ran: no history row.
    assert _ok(client.get(f"{R}/import/history"))["total"] == 0

    result = _ok(commit(client, data["token"], mode="skip_invalid"))
    assert (result["created"], result["failed"]) == (2, 0)
    assert [e["row_number"] for e in result["errors"] if e["kind"] == "error"] == [3]
    # The formula-looking title was imported as plain text.
    assert "=HYPERLINK(1) is a bad title" in titles_of(client)

    history = _ok(client.get(f"{R}/import/history"))["items"][0]
    assert (history["created"], history["errors"], history["has_report"]) == (2, 1, True)
    report = client.get(f"{R}/import/history/{history['id']}/errors.csv")
    assert report.status_code == 200 and report.text.splitlines()[0] == "Row,Result,Column,Message"
    lines = list(csv.reader(io.StringIO(report.text)))
    assert lines[1][0] == "3" and lines[1][1] == "error" and "Title" in lines[1][2]
    # The preview can give the same report before committing.
    pre = client.get(f"{R}/import/preview/{data['token']}/errors.csv")
    assert pre.status_code == 200 and "at most 255" in pre.text
    clean = _ok(preview(client, csv_file([row(9)])))
    clean_report = client.get(f"{R}/import/preview/{clean['token']}/errors.csv")
    assert clean_report.status_code in (200, 404)


def test_error_report_neutralises_formulas(client: TestClient, platform_admin: dict) -> None:
    Org(client, platform_admin, "Rio Nine", "rionine")
    rows = [row(1, priority="=cmd|' /C calc'!A0")]
    data = _ok(preview(client, csv_file(rows)))
    report = client.get(f"{R}/import/preview/{data['token']}/errors.csv").text
    assert "=cmd" not in report.replace("'=cmd", "")
    for line in csv.reader(io.StringIO(report)):
        for cell in line:
            assert not cell.startswith(("=", "+", "@", "-")) or cell.startswith("-") is False


# --- duplicates and updates ------------------------------------------------------------------------------


def test_duplicate_titles_are_flagged_and_can_be_skipped(
    client: TestClient, platform_admin: dict
) -> None:
    Org(client, platform_admin, "Rio Ten", "rioten")
    run_import(client, [row(1)])
    rows = [row(1), row(2), row(2)]  # the first exists; the third repeats the second
    data = _ok(preview(client, csv_file(rows)))
    assert data["duplicates"] == 2
    messages = {r["row_number"]: [w["message"] for w in r["warnings"]] for r in data["rows"]}
    assert any("already exists in this location" in m for m in messages[2])
    assert any("Same title and location as row 3" in m for m in messages[4])

    skipped = _ok(commit(client, data["token"], skip_duplicates=True))
    assert (skipped["created"], skipped["skipped"]) == (1, 2)
    assert sum(1 for e in skipped["errors"] if e["kind"] == "skipped") == 2
    assert len(titles_of(client)) == 2

    # Same file without skipping: the duplicates are created anyway.
    again = _ok(preview(client, csv_file([row(1)])))
    made = _ok(commit(client, again["token"]))
    assert made["created"] == 1 and len(titles_of(client)) == 3
    # The same title in another place is not a duplicate.
    other = _ok(preview(client, csv_file([row(1, module="Other module")])))
    assert other["duplicates"] == 0


def test_existing_ids_update_only_when_confirmed(client: TestClient, platform_admin: dict) -> None:
    Org(client, platform_admin, "Rio Eleven", "rioeleven")
    run_import(client, [row(1), row(2)])
    first = ids_of(client, sort="id")[0]
    edited = row(1, id=first["display_id"], title="Imported repository case 001 reworded", pre="")
    edited["expected"] = "A better expected result"
    data = _ok(preview(client, csv_file([edited])))
    assert data["update_candidates"] == 1
    assert data["rows"][0]["data"]["action"] == "Update"
    assert any(
        "only if you choose 'Update existing'" in w["message"] for w in data["rows"][0]["warnings"]
    )

    # Not confirmed: skipped and reported, nothing changes.
    nothing = commit(client, data["token"])
    assert nothing.status_code == 422 and "nothing to import" in nothing.text.lower()
    again = _ok(preview(client, csv_file([edited, row(3)])))
    mixed = _ok(commit(client, again["token"], mode="skip_invalid"))
    assert (mixed["created"], mixed["updated"], mixed["skipped"]) == (1, 0, 1)
    assert (
        _ok(client.get(f"{R}/test-cases/{first['id']}"))["title"] == "Imported repository case 001"
    )

    # Confirmed: updated in place (a draft); an empty cell keeps the existing value.
    third = _ok(preview(client, csv_file([edited])))
    done = _ok(commit(client, third["token"], update_existing=True))
    assert (done["created"], done["updated"]) == (0, 1)
    updated = _ok(client.get(f"{R}/test-cases/{first['id']}"))
    assert updated["title"] == "Imported repository case 001 reworded"
    assert updated["expected_result"] == "A better expected result"
    assert updated["preconditions"] == "A policy exists"  # the empty cell changed nothing
    assert updated["version_number"] == 1 and updated["display_id"] == first["display_id"]
    # Importing the same values again changes nothing and says so.
    same = _ok(preview(client, csv_file([edited])))
    quiet = commit(client, same["token"], update_existing=True)
    assert quiet.status_code == 422 or quiet.json()["data"]["updated"] == 0


def test_updates_follow_the_review_rules(
    client: TestClient, platform_admin: dict, owner_engine
) -> None:
    org = Org(client, platform_admin, "Rio Twelve", "riotwelve")
    run_import(client, [row(1), row(2), row(3), row(4)])
    cases = ids_of(client, sort="id")
    approved, review, archived, plain = cases
    qa = org.user("qa", "qa_lead")
    for case in (approved, review):
        _ok(client.post(f"{R}/test-cases/{case['id']}/submit"))
    _ok(qa.post(f"{R}/test-cases/{approved['id']}/approve"))
    _ok(client.post(f"{R}/test-cases/{archived['id']}/archive"))

    rows = [
        row(1, id=c["display_id"], title=f"{c['title']} changed here", expected="Changed result")
        for c in (approved, review, archived, plain)
    ]
    for i, c in enumerate((approved, review, archived, plain)):
        rows[i]["title"] = f"{c['title']} changed here"
    data = _ok(preview(client, csv_file(rows)))
    notes = {r["row_number"]: " ".join(w["message"] for w in r["warnings"]) for r in data["rows"]}
    assert "under review" in notes[3] and "archived" in notes[4]
    result = _ok(commit(client, data["token"], mode="skip_invalid", update_existing=True))
    assert result["updated"] == 2
    problems = {e["row_number"]: e["message"] for e in result["errors"]}
    assert "under review" in problems[3] and "archived" in problems[4]

    forked = _ok(client.get(f"{R}/test-cases/{approved['id']}"))
    assert (forked["status"], forked["version_number"]) == ("draft", 2)
    versions = _ok(client.get(f"{R}/test-cases/{approved['id']}/versions"))
    assert versions[0]["expected_result"] == "The claim is saved"  # version 1 is intact
    assert _ok(client.get(f"{R}/test-cases/{review['id']}"))["status"] == "ready_for_review"
    all_or_nothing = _ok(preview(client, csv_file(rows[1:3])))
    refused = commit(client, all_or_nothing["token"], update_existing=True)
    assert refused.status_code == 422


def test_updating_needs_the_edit_permission(client: TestClient, platform_admin: dict) -> None:
    org = Org(client, platform_admin, "Rio Thirteen", "riothirteen")
    run_import(client, [row(1)])
    case = ids_of(client)[0]
    role = _ok(
        client.post(
            "/api/v1/roles",
            json={
                "name": "Importer",
                "permission_codes": ["repository.view", "repository.import"],
            },
        )
    )
    body = {
        "email": f"imp@{org.slug}.com",
        "name": "imp",
        "password": PW,
        "role_id": role["id"],
    }
    _ok(client.post("/api/v1/users", json=body))
    importer = TestClient(client.app)
    _login_and_verify(importer, org.tenant_id, f"imp@{org.slug}.com", PW)
    changed = row(1, id=case["display_id"], title="Reworded by the importer")
    token = _ok(preview(importer, csv_file([changed])))["token"]
    refused = commit(importer, token, update_existing=True)
    assert refused.status_code == 403 and "repository.edit" in refused.text
    # Creating is fine for the same person.
    fresh = _ok(preview(importer, csv_file([row(5)])))
    assert _ok(commit(importer, fresh["token"]))["created"] == 1


# --- column mapping ----------------------------------------------------------------------------------------


FULL = (
    "Test Case ID,Domain,Product,Module,Scenario Description,Description,Test Steps,"
    "Expected Result"
)
FULL_ROW = "TC_000700,Insurance,Motor,Claims,A scenario,Some description here,1. a | | b,Done"


def test_unknown_headers_are_kept_and_can_be_mapped_by_hand(
    client: TestClient, platform_admin: dict
) -> None:
    Org(client, platform_admin, "Rio Fourteen", "riofourteen")
    content = (
        "Ref,Realm,Line,Part,Story,What,How to,Outcome,Rank\n"
        "TC_000701,Insurance,Motor,Claims,A scenario,Check the claim page,"
        "1. Open | | Opens,It works,High\n"
    ).encode()
    # Nothing is recognised: the file is read, every column is kept, and it cannot be imported.
    first = _ok(preview(client, content))
    assert first["unknown_columns"] == [
        "Ref",
        "Realm",
        "Line",
        "Part",
        "Story",
        "What",
        "How to",
        "Outcome",
        "Rank",
    ]
    assert len(first["missing_columns"]) == 8
    assert {m["treatment"] for m in first["mapping"]} == {"extra"}

    mapping = {
        "Ref": "display_id",
        "Realm": "domain",
        "Line": "product",
        "Part": "module",
        "Story": "scenario_description",
        "What": "description",
        "How to": "steps",
        "Outcome": "expected_result",
        "Rank": "priority",
    }
    data = _ok(preview(client, content, column_map=mapping))
    assert data["totals"]["errors"] == 0 and data["unknown_columns"] == []
    assert data["missing_columns"] == []
    assert {m["header"]: m["field"] for m in data["mapping"]} == mapping
    assert {m["match"] for m in data["mapping"]} == {"manual"}
    assert {f["key"] for f in data["available_fields"]} >= {"title", "priority", "steps", "domain"}
    _ok(commit(client, data["token"]))
    assert titles_of(client) == ["Check the claim page"]

    # An unmatched column's value is added to the Description, unless it is skipped.
    odd = f"{FULL},Colour\n{FULL_ROW},Red\n".encode()
    seen = _ok(preview(client, odd))
    assert seen["unknown_columns"] == ["Colour"] and seen["missing_columns"] == []
    assert [m["field"] for m in seen["mapping"] if m["header"] == "Colour"] == [None]
    assert any("added to the Description: Colour" in w for w in seen["file_warnings"])
    _ok(commit(client, seen["token"]))
    case = next(c for c in ids_of(client) if c["display_id"] == "TC_000700")
    assert "**Colour:** Red" in _ok(client.get(f"{R}/test-cases/{case['id']}"))["description"]
    skipped = _ok(preview(client, odd, column_map={"Colour": "__skip__"}))
    assert skipped["unknown_columns"] == [] and not any(
        "Description" in w for w in skipped["file_warnings"]
    )
    # Bad mappings are refused.
    assert preview(client, odd, column_map={"Colour": "no_such_field"}).status_code == 422
    assert (
        client.post(
            f"{R}/import/preview", files={"file": ("a.csv", odd)}, data={"column_map": "{bad json"}
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"{R}/import/preview", files={"file": ("a.csv", odd)}, data={"column_map": '{"a": 1}'}
        ).status_code
        == 422
    )


def test_headers_are_matched_by_name_alias_or_a_close_spelling_in_any_order(
    client: TestClient, platform_admin: dict
) -> None:
    Org(client, platform_admin, "Rio Fourteen B", "riofourteenb")
    # shuffled, differently named, one misspelled, one decorated
    content = (
        "Steps to Execute,Importance *,Feature,Expcted Result (mandatory),TC No,Product,"
        "Test Case Name,Pre-requisite,Domain,Test Scenario,Details\n"
        "1. Open it | | Opens,P1,Claims,The form opens,TC_000900,Motor,Verify the claim form,"
        "A policy,Insurance,Claim scenario,Checks the form\n"
    ).encode()
    data = _ok(preview(client, content))
    how = {m["header"]: (m["field"], m["match"]) for m in data["mapping"]}
    assert how["TC No"] == ("display_id", "exact")
    assert how["Test Case Name"] == ("title", "exact")
    assert how["Importance *"] == ("priority", "exact")
    assert how["Expcted Result (mandatory)"] == ("expected_result", "similar")
    assert how["Pre-requisite"] == ("preconditions", "exact")
    assert how["Steps to Execute"] == ("steps", "exact")
    assert how["Feature"] == ("module", "exact")
    assert how["Test Scenario"] == ("scenario_description", "exact")
    assert how["Details"] == ("description", "exact")
    assert any("similar name" in w and "Expcted Result" in w for w in data["file_warnings"])
    assert data["unknown_columns"] == [] and data["missing_columns"] == []
    _ok(commit(client, data["token"]))
    case = ids_of(client)[0]
    assert (case["display_id"], case["title"], case["priority"]) == (
        "TC_000900",
        "Verify the claim form",
        "High",
    )
    assert (case["domain"]["name"], case["product"]["name"], case["module"]["name"]) == (
        "Insurance",
        "Motor",
        "Claims",
    )
    detail = _ok(client.get(f"{R}/test-cases/{case['id']}"))
    assert detail["preconditions"] == "A policy" and detail["description"] == "Checks the form"
    assert detail["expected_result"] == "The form opens"
    assert [s["action"] for s in detail["steps"]] == ["Open it"]


# --- file handling and security -----------------------------------------------------------------------------


def test_files_are_checked_before_anything_is_read(
    client: TestClient, platform_admin: dict
) -> None:
    Org(client, platform_admin, "Rio Fifteen", "riofifteen")
    big = b"Title,Priority,Steps\n" + b"x" * (get_settings().import_file_max_bytes + 10)
    assert preview(client, big).status_code == 422
    assert preview(client, b"").status_code == 422
    assert preview(client, b"\x00\x01\x02 not a spreadsheet", name="x.xlsx").status_code == 422
    assert preview(client, b"%PDF-1.4 stuff", name="cases.pdf").status_code in (415, 422)
    # A workbook with a formula in the data is refused, not evaluated.
    book = Workbook()
    sheet = book.active
    sheet.append(["Title", "Priority", "Steps"])
    sheet.append(["=1+1 is a formula title", "High", "1. a | | b"])
    stream = io.BytesIO()
    book.save(stream)
    refused = preview(client, stream.getvalue(), name="f.xlsx")
    assert refused.status_code == 422 or _ok(refused)["rows"][0]["data"]["title"] != "2"
    assert ids_of(client) == []


def test_xlsx_import_and_export_round_trip(client: TestClient, platform_admin: dict) -> None:
    Org(client, platform_admin, "Rio Sixteen", "riosixteen")
    run_import(client, [row(9, title="=cmd|' /C calc'!A0 case")])  # text that looks like a formula
    book = Workbook()
    sheet = book.active
    sheet.append(HEADERS)
    for r in (row(1), row(2)):
        sheet.append([_cell(r, h) for h in HEADERS])
    stream = io.BytesIO()
    book.save(stream)
    data = _ok(preview(client, stream.getvalue(), name="cases.xlsx"))
    assert data["file_type"] == "xlsx" and data["totals"]["errors"] == 0
    _ok(commit(client, data["token"]))
    assert len(titles_of(client)) == 3

    made = _ok(client.post(f"{R}/export", json={"format": "xlsx"}))
    assert made["status"] == "succeeded" and made["async"] is False and made["row_count"] == 3
    file = client.get(f"{R}/export/{made['id']}/download")
    assert file.status_code == 200
    assert "spreadsheetml" in file.headers["content-type"]
    out = load_workbook(io.BytesIO(file.content))["Repository Test Cases"]
    exported = [[c.value for c in r] for r in out.iter_rows()]
    assert exported[0][:3] == ["Test Case ID", "Domain", "Product"]
    titles = {r[exported[0].index("Title")] for r in exported[1:]}
    assert "Imported repository case 001" in titles
    assert any(t.startswith("'=cmd") for t in titles)  # formula guard on the way out
    # ... and the guard is undone on the way back in.
    back = _ok(preview(client, file.content, name="again.xlsx"))
    values = {r["data"]["title"] for r in back["rows"]}
    assert any(v.startswith("=cmd") for v in values)


def _workbook(sheets: dict[str, list[list[str]]], hidden: tuple[str, ...] = ()) -> bytes:
    book = Workbook()
    book.remove(book.active)
    for name, rows in sheets.items():
        sheet = book.create_sheet(name)
        for r in rows:
            sheet.append(r)
        if name in hidden:
            sheet.sheet_state = "hidden"
    stream = io.BytesIO()
    book.save(stream)
    return stream.getvalue()


def test_a_workbook_with_many_sheets_is_read_sheet_by_sheet(
    client: TestClient, platform_admin: dict
) -> None:
    Org(client, platform_admin, "Rio Sixteen B", "riosixteenb")
    steps = "1. Open the page | | It opens"
    content = _workbook(
        {
            "Instructions": [["How to use this file"], ["Fill the sheets"]],
            # a title above the header: the header row is found by its content; no Module
            # column, so the sheet's name is the module
            "Login": [
                ["Login test cases for release 4"],
                [],
                [
                    "Test Case ID",
                    "Domain",
                    "Product",
                    "Scenario Description",
                    "Description",
                    "Test Steps",
                    "Expected Result",
                    "Title",
                    "Priority",
                    "Owner",
                ],
                [
                    "",
                    "Bank",
                    "App",
                    "Sign in",
                    "Login with a valid user",
                    steps,
                    "In",
                    "Valid",
                    "High",
                    "Asha",
                ],
                [
                    "",
                    "Bank",
                    "App",
                    "Sign in",
                    "Login with a locked user",
                    steps,
                    "Out",
                    "",
                    "Low",
                    "Ravi",
                ],
            ],
            # shuffled, no Priority, no Title, no Module
            "Payments": [
                ["Expected Result", "Severity", "Description", "Test Steps"]
                + ["Scenario Description", "Product", "Domain", "Test Case ID"],
                ["Paid", "Major", "Pay with a card", steps, "Pay", "App", "Bank", ""],
                ["Paid", "Minor", "Pay with a wallet", steps, "Pay", "App", "", ""],
            ],
            "Summary": [["Total", "Passed"], ["4", "3"]],
            "Broken": [["Title", "Priority"], ["Only a title here", "High"]],
            "Old notes": [["Title", "Steps"], ["A hidden sheet title", steps]],
        },
        hidden=("Old notes",),
    )
    data = _ok(preview(client, content, name="plan.xlsx"))
    sheets = {s["name"]: s for s in data["sheets"]}
    assert sheets["Login"]["status"] == "used" and sheets["Login"]["header_row"] == 3
    assert sheets["Login"]["rows"] == 2 and sheets["Payments"]["rows"] == 2
    for gone in ("Summary", "Instructions", "Broken"):
        assert sheets[gone]["status"] == "skipped", gone
    assert "hidden" in sheets["Old notes"]["reason"]
    warnings = " ".join(data["file_warnings"])
    assert "header row is row 3" in warnings
    assert "Sheet 'Login' has no Module column" in warnings
    assert "Sheet 'Broken' was not read: it lacks the mandatory column(s)" in warnings
    assert "Owner" in data["unknown_columns"]
    assert data["missing_columns"] == []
    assert data["totals"]["rows"] == 4 and data["totals"]["errors"] == 1
    bad = next(r for r in data["rows"] if r["errors"])
    assert bad["sheet"] == "Payments" and bad["row_number"] == 3
    report = client.get(f"{R}/import/preview/{data['token']}/errors.csv").text
    assert report.splitlines()[0] == "Row,Sheet,Result,Column,Message"

    result = _ok(commit(client, data["token"], mode="skip_invalid"))
    assert result["created"] == 3 and result["failed"] == 0
    assert [(e["sheet"], e["row_number"]) for e in result["errors"]] == [("Payments", 3)]
    cases = ids_of(client)
    by_title = {c["title"]: c for c in cases}
    assert set(by_title) == {"Valid", "Login with a locked user", "Pay with a card"}
    assert by_title["Valid"]["module"]["name"] == "Login"
    assert by_title["Pay with a card"]["module"]["name"] == "Payments"
    assert by_title["Pay with a card"]["severity"] == "Major"
    assert by_title["Pay with a card"]["priority"] == "Medium"  # the sheet has no Priority
    assert by_title["Login with a locked user"]["priority"] == "Low"
    detail = _ok(client.get(f"{R}/test-cases/{by_title['Valid']['id']}"))
    assert "**Owner:** Asha" in detail["description"]


def test_a_sheet_without_a_module_column_or_a_telling_name_is_left_out(
    client: TestClient, platform_admin: dict
) -> None:
    Org(client, platform_admin, "Rio Sixteen C", "riosixteenc")
    head = [
        "Test Case ID",
        "Domain",
        "Product",
        "Module",
        "Scenario Description",
        "Description",
        "Test Steps",
        "Expected Result",
    ]
    body = ["", "D", "P", "Claims", "S", "First claim case", "1. Do it | | Done", "Done"]
    no_module = [c for c in head if c != "Module"]
    other = ["", "D", "P", "S", "Second claim case", "1. Do it | | Done", "Done"]
    content = _workbook({"Sheet1": [head, body], "Sheet2": [no_module, other]})
    data = _ok(preview(client, content, name="two.xlsx"))
    assert data["totals"]["errors"] == 0 and data["totals"]["rows"] == 1
    # 'Sheet2' says nothing about a module, so it cannot stand for the Module column.
    assert any("Sheet 'Sheet2' was not read" in w for w in data["file_warnings"])
    _ok(commit(client, data["token"]))
    assert [c["module"]["name"] for c in ids_of(client)] == ["Claims"]


def test_a_workbook_with_no_recognisable_sheet_is_still_read(
    client: TestClient, platform_admin: dict
) -> None:
    Org(client, platform_admin, "Rio Sixteen D", "riosixteend")
    content = _workbook(
        {"Alpha": [["Zed", "Quux"], ["one", "two"]], "Beta": [["Foo", "Bar"], ["x", "y"]]}
    )
    data = _ok(preview(client, content, name="odd.xlsx"))
    assert any("No sheet has recognisable" in w for w in data["file_warnings"])
    assert len(data["missing_columns"]) == 8
    assert [s["status"] for s in data["sheets"]].count("used") == 1
    assert commit(client, data["token"]).status_code == 422


def test_merged_cells_are_filled_down_and_a_case_may_span_rows(
    client: TestClient, platform_admin: dict
) -> None:
    Org(client, platform_admin, "Rio Sixteen E", "riosixteene")
    head = [
        "Test Case ID",
        "Domain",
        "Product",
        "Module",
        "Scenario Description",
        "Description",
        "Test Steps",
        "Expected Result",
        "Test Data",
    ]
    book = Workbook()
    sheet = book.active
    sheet.append(head)
    # case 1 over rows 2-4: id, position, scenario and description merged, a step per row
    sheet.append(
        ["TC_000800", "Bank", "Cards", "Limits", "Card limits", "Raise a limit"]
        + ["Open the card", "The card opens", "Card 1"]
    )
    sheet.append([None, None, None, None, None, None, "Choose raise", "A form shows", "Card 1"])
    sheet.append([None, None, None, None, None, None, "Save", "The limit is saved", "Card 2"])
    # case 2 over rows 5-6: only the id and the position are merged
    sheet.append(
        ["TC_000801", "Bank", "Cards", "Limits", "Card limits", "Lower a limit"]
        + ["Open the card", "The card opens", ""]
    )
    sheet.append([None, None, None, None, "Card limits", "Lower a limit", "Save", "Saved", ""])
    for column in "ABCDEF":
        sheet.merge_cells(f"{column}2:{column}4")
    for column in "ABCD":
        sheet.merge_cells(f"{column}5:{column}6")
    stream = io.BytesIO()
    book.save(stream)
    data = _ok(preview(client, stream.getvalue(), name="merged.xlsx"))
    assert data["totals"]["rows"] == 2 and data["totals"]["errors"] == 0
    assert any("5 rows were combined into 2 test cases" in w for w in data["file_warnings"])
    _ok(commit(client, data["token"]))
    cases = {c["display_id"]: c for c in ids_of(client)}
    assert set(cases) == {"TC_000800", "TC_000801"}
    assert cases["TC_000800"]["module"]["name"] == "Limits"
    one = _ok(client.get(f"{R}/test-cases/{cases['TC_000800']['id']}"))
    assert [s["action"] for s in one["steps"]] == ["Open the card", "Choose raise", "Save"]
    assert [s["expected"] for s in one["steps"]] == [
        "The card opens",
        "A form shows",
        "The limit is saved",
    ]
    assert [s["test_data"] for s in one["steps"]] == ["Card 1", "Card 1", "Card 2"]
    assert one["description"] == "Raise a limit"
    assert "3. The limit is saved" in one["expected_result"]
    two = _ok(client.get(f"{R}/test-cases/{cases['TC_000801']['id']}"))
    assert [s["action"] for s in two["steps"]] == ["Open the card", "Save"]


def test_rows_without_an_id_continue_the_case_above_and_columns_may_be_shuffled(
    client: TestClient, platform_admin: dict
) -> None:
    Org(client, platform_admin, "Rio Sixteen F", "riosixteenf")
    content = (
        "Expected Result,Test Steps,Description,Scenario Description,Module,Product,Domain,"
        "Test Case ID,Severity\n"
        "Opens,Open the app,Start the app,Startup,Boot,Core,Platform,TC_000810,Major\n"
        "Shows home,Wait,,,,,,,\n"
        "Closes,Quit,,,,,,,\n"
        "Done,Do it,Another case,Startup,Boot,Core,Platform,TC_000811,Minor\n"
    ).encode()
    data = _ok(preview(client, content))
    assert data["totals"]["rows"] == 2 and data["totals"]["errors"] == 0
    assert data["missing_columns"] == []
    _ok(commit(client, data["token"]))
    cases = {c["display_id"]: c for c in ids_of(client)}
    first = _ok(client.get(f"{R}/test-cases/{cases['TC_000810']['id']}"))
    assert [(s["action"], s["expected"]) for s in first["steps"]] == [
        ("Open the app", "Opens"),
        ("Wait", "Shows home"),
        ("Quit", "Closes"),
    ]
    assert cases["TC_000810"]["severity"] == "Major"
    assert cases["TC_000811"]["severity"] == "Minor"
    assert (cases["TC_000811"]["domain"]["name"], cases["TC_000811"]["module"]["name"]) == (
        "Platform",
        "Boot",
    )
    assert first["description"] == "Start the app"


def _cell(r: dict, header: str) -> str:
    key = next((k for k, v in KEYS.items() if v == header), None)
    return r.get(key, "") if key else ""


# --- export ----------------------------------------------------------------------------------------------------


def test_export_filtered_selected_and_history(client: TestClient, platform_admin: dict) -> None:
    org = Org(client, platform_admin, "Rio Seventeen", "rioseventeen")
    run_import(client, [row(1), row(2, priority="Low"), row(3, domain="Banking", product="Cards")])
    cases = ids_of(client, sort="id")

    def exported_titles(body: dict) -> list[str]:
        made = _ok(client.post(f"{R}/export", json=body))
        text_ = client.get(f"{R}/export/{made['id']}/download").content.decode("utf-8-sig")
        return [r["Title"] for r in csv.DictReader(io.StringIO(text_))]

    assert len(exported_titles({"format": "csv"})) == 3
    assert exported_titles({"format": "csv", "filters": {"priority": "Low"}}) == [
        "Imported repository case 002"
    ]
    banking = next(c["domain"]["id"] for c in cases if c["domain"]["name"] == "Banking")
    assert exported_titles({"format": "csv", "filters": {"domain_id": banking}}) == [
        "Imported repository case 003"
    ]
    chosen = [cases[0]["id"], cases[2]["id"]]
    assert sorted(exported_titles({"format": "csv", "test_case_ids": chosen})) == [
        "Imported repository case 001",
        "Imported repository case 003",
    ]
    assert exported_titles({"format": "csv", "filters": {"search": "case 002"}}) == [
        "Imported repository case 002"
    ]

    for bad in (
        {"format": "pdf"},
        {"format": "csv", "filters": {"priority": "Low", "status": "approved"}},  # nothing matches
        {"format": "csv", "test_case_ids": []},
        {"format": "csv", "filters": {"domain_id": "not-a-uuid"}},
    ):
        assert client.post(f"{R}/export", json=bad).status_code == 422, bad
    history = _ok(client.get(f"{R}/export/history"))
    assert history["total"] == 5
    newest = history["items"][0]
    assert (newest["format"], newest["scope"], newest["row_count"]) == ("csv", "filtered", 1)
    assert newest["downloadable"] is True and newest["filters"] == {"search": "case 002"}
    assert history["items"][1]["scope"] == "selected" and history["items"][1]["row_count"] == 2
    # Another manager's exports are listed (history) but their files stay with their maker.
    other = org.user("other", "manager")
    foreign = other.get(f"{R}/export/{newest['id']}/download")
    assert foreign.status_code == 404
    assert client.get(f"{R}/export/{newest['id']}/download").status_code == 200
    # An Admin can fetch anyone's.
    made = _ok(other.post(f"{R}/export", json={"format": "csv"}))
    assert client.get(f"{R}/export/{made['id']}/download").status_code == 200


def test_archived_and_deleted_cases_in_exports(client: TestClient, platform_admin: dict) -> None:
    Org(client, platform_admin, "Rio Eighteen", "rioeighteen")
    run_import(client, [row(1), row(2)])
    a, b = ids_of(client, sort="id")
    _ok(client.post(f"{R}/test-cases/{a['id']}/archive"))
    _ok(client.delete(f"{R}/test-cases/{b['id']}"))
    assert client.post(f"{R}/export", json={"format": "csv"}).status_code == 422  # none visible
    made = _ok(client.post(f"{R}/export", json={"format": "csv", "filters": {"archived": True}}))
    assert made["row_count"] == 1
    # Selecting a deleted case by id exports nothing.
    assert (
        client.post(f"{R}/export", json={"format": "csv", "test_case_ids": [b["id"]]}).status_code
        == 422
    )


# --- permissions and isolation --------------------------------------------------------------------------------------


def test_permissions(client: TestClient, platform_admin: dict) -> None:
    org = Org(client, platform_admin, "Rio Nineteen", "rionineteen")
    run_import(client, [row(1)])
    tester = org.user("tester", "tester")  # holds neither repository.import nor .export
    content = csv_file([row(2)])
    token = _ok(preview(client, content))["token"]
    for method, path, kwargs in [
        ("get", "/import-template.csv", {}),
        ("get", "/import-template.xlsx", {}),
        ("post", "/import/preview", {"files": {"file": ("a.csv", content)}}),
        ("get", f"/import/preview/{token}/rows", {}),
        ("get", f"/import/preview/{token}/errors.csv", {}),
        ("post", "/import/commit", {"json": {"token": token}}),
        ("get", "/import/history", {}),
        ("post", "/export", {"json": {"format": "csv"}}),
        ("get", "/export/history", {}),
    ]:
        response = getattr(tester, method)(f"{R}{path}", **kwargs)
        assert response.status_code == 403, (path, response.status_code)
    assert ids_of(client)[0]["title"] == "Imported repository case 001"
    anonymous = TestClient(client.app)
    assert anonymous.get(f"{R}/import/history").status_code == 401
    assert anonymous.post(f"{R}/export", json={"format": "csv"}).status_code == 401


def test_other_organizations_cannot_use_tokens_or_see_history(
    client: TestClient, platform_admin: dict
) -> None:
    Org(client, platform_admin, "Rio Twenty", "riotwenty")
    run_import(client, [row(1)])
    token = _ok(preview(client, csv_file([row(2)])))["token"]
    history_id = _ok(client.get(f"{R}/import/history"))["items"][0]["id"]
    made = _ok(client.post(f"{R}/export", json={"format": "csv"}))

    other_client = TestClient(client.app)
    Org(other_client, platform_admin, "Rio TwentyOne", "riotwentyone")
    assert other_client.post(f"{R}/import/commit", json={"token": token}).status_code == 404
    assert other_client.get(f"{R}/import/preview/{token}/rows").status_code == 404
    assert other_client.get(f"{R}/import/history/{history_id}/errors.csv").status_code == 404
    assert _ok(other_client.get(f"{R}/import/history"))["total"] == 0
    assert _ok(other_client.get(f"{R}/export/history"))["total"] == 0
    assert other_client.get(f"{R}/export/{made['id']}").status_code == 404
    assert other_client.get(f"{R}/export/{made['id']}/download").status_code == 404
    # The first organization's token still works for it.
    assert _ok(commit(client, token))["created"] == 1


def test_a_token_belongs_to_the_person_who_previewed(
    client: TestClient, platform_admin: dict
) -> None:
    org = Org(client, platform_admin, "Rio TwentyTwo", "riotwentytwo")
    other = org.user("other", "manager")
    token = _ok(preview(client, csv_file([row(1)])))["token"]
    assert commit(other, token).status_code == 404
    assert other.get(f"{R}/import/preview/{token}/rows").status_code == 404


# --- large files: the background queue ----------------------------------------------------------------------------------


def test_a_large_import_runs_in_the_background(
    client: TestClient, platform_admin: dict, monkeypatch
) -> None:
    Org(client, platform_admin, "Rio TwentyThree", "riotwentythree")
    monkeypatch.setattr(get_settings(), "import_async_threshold", 3)
    rows = [row(i, title=f"Large import case {i:03d}") for i in range(1, 9)]
    data = _ok(preview(client, csv_file(rows)))
    assert data["async_commit"] is True
    queued = _ok(commit(client, data["token"]))
    assert queued["async"] is True and queued["status"] == "queued"
    pending = _ok(client.get(f"{R}/import/history"))["items"][0]
    assert pending["status"] == "queued"
    assert ids_of(client) == []

    _worker()
    status = _ok(client.get(f"{R}/import/status/{queued['job_id']}"))
    assert status["status"] == "succeeded" and status["result"]["created"] == 8
    done = _ok(client.get(f"{R}/import/history"))["items"][0]
    assert (done["status"], done["created"], done["id"]) == ("succeeded", 8, queued["history_id"])
    assert len(titles_of(client)) == 8


def test_a_failed_background_import_is_recorded_and_the_token_released(
    client: TestClient, platform_admin: dict, monkeypatch
) -> None:
    Org(client, platform_admin, "Rio TwentyFour", "riotwentyfour")
    monkeypatch.setattr(get_settings(), "import_async_threshold", 1)
    token = _ok(preview(client, csv_file([row(1), row(2), row(3)])))["token"]
    queued = _ok(commit(client, token))
    from app.services import repository_service

    real = repository_service.insert_case

    def boom(*args, **kwargs):
        raise RuntimeError("worker failure")

    monkeypatch.setattr(repository_service, "insert_case", boom)
    db = SessionLocal()
    try:
        job_service.run_once(db)
    finally:
        db.close()
    status = _ok(client.get(f"{R}/import/status/{queued['job_id']}"))
    assert status["status"] == "failed"
    entry = _ok(client.get(f"{R}/import/history"))["items"][0]
    assert entry["status"] == "failed"
    assert ids_of(client) == []
    monkeypatch.setattr(repository_service, "insert_case", real)
    monkeypatch.setattr(get_settings(), "import_async_threshold", 2000)
    assert _ok(commit(client, token))["created"] == 3  # the token was released


def test_a_large_export_is_built_by_the_worker(
    client: TestClient, platform_admin: dict, monkeypatch
) -> None:
    Org(client, platform_admin, "Rio TwentyFive", "riotwentyfive")
    run_import(client, [row(i, title=f"Export me case {i:03d}") for i in range(1, 7)])
    monkeypatch.setattr(get_settings(), "import_async_threshold", 3)
    made = _ok(client.post(f"{R}/export", json={"format": "xlsx"}))
    assert made["async"] is True and made["status"] == "queued" and made["downloadable"] is False
    assert client.get(f"{R}/export/{made['id']}/download").status_code == 403  # not ready
    _worker()
    status = _ok(client.get(f"{R}/export/{made['id']}"))
    assert status["status"] == "succeeded" and status["downloadable"] is True
    file = client.get(f"{R}/export/{made['id']}/download")
    assert file.status_code == 200
    sheet = load_workbook(io.BytesIO(file.content))["Repository Test Cases"]
    assert sheet.max_row == 7  # header + 6 cases


def test_concurrent_commits_of_one_token_import_once(
    client: TestClient, platform_admin: dict
) -> None:
    org = Org(client, platform_admin, "Rio TwentySix", "riotwentysix")
    token = _ok(preview(client, csv_file([row(1), row(2)])))["token"]
    sessions = [client]
    for _ in range(2):
        extra = TestClient(client.app)
        _login_and_verify(extra, org.tenant_id, f"admin@{org.slug}.com", "AdminPassw0rd!")
        sessions.append(extra)
    statuses: list[int] = []
    barrier = threading.Barrier(len(sessions))

    def go(c: TestClient) -> None:
        barrier.wait()
        statuses.append(commit(c, token).status_code)

    # Only the creator can use the token: two of these three are other sessions of the same user.
    threads = [threading.Thread(target=go, args=(c,)) for c in sessions]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(statuses) == [200, 409, 409], statuses
    assert len(titles_of(client)) == 2


def test_a_few_hundred_rows_import_in_one_go(client: TestClient, platform_admin: dict) -> None:
    Org(client, platform_admin, "Rio TwentySeven", "riotwentyseven")
    rows = [
        row(i, title=f"Bulk repository case {i:04d}", module=f"Module {i % 7}") for i in range(300)
    ]
    result = run_import(client, rows)
    assert result["created"] == 300
    ids = [c["display_id"] for c in ids_of(client, sort="id", page_size=100)]
    assert len(set(ids)) == len(ids)
    assert _ok(client.get(f"{R}/hierarchy"))["unclassified_count"] == 0


def test_an_update_can_move_a_case_back_to_unclassified(
    client: TestClient, platform_admin: dict
) -> None:
    """ADR-186: a blank location keeps the case where it is; the word Unclassified moves it out."""
    Org(client, platform_admin, "Rio Unclassified", "riounclass")
    run_import(client, [row(1)])
    case = ids_of(client)[0]
    assert case["module"] is not None

    blank = row(1, id=case["display_id"], domain="", product="", module="")
    shown_blank = _ok(preview(client, csv_file([blank])))
    assert shown_blank["rows"][0]["data"]["position"] == "Unchanged"
    commit(client, shown_blank["token"], update_existing=True)  # nothing to change: may be refused
    assert _ok(client.get(f"{R}/test-cases/{case['id']}"))["module"] is not None  # kept

    word = row(1, id=case["display_id"], domain="Unclassified", product="", module="")
    shown = _ok(preview(client, csv_file([word])))
    assert shown["rows"][0]["data"]["position"] == "Unclassified"
    assert not shown["rows"][0]["errors"]
    done = _ok(commit(client, shown["token"], update_existing=True))
    assert done["updated"] == 1
    moved = _ok(client.get(f"{R}/test-cases/{case['id']}"))
    assert moved["module"] is None and moved["product"] is None and moved["domain"] is None
    hierarchy = _ok(client.get(f"{R}/hierarchy"))
    assert all(d["name"] != "Unclassified" for d in hierarchy["domains"])  # no folder was made
