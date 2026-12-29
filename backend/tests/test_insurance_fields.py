"""Document field extraction and comparison (ADR-232). No database, no model.

The false-mismatch cases matter most: the same value written differently must match.
"""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from app.services.ai import insurance_fields as F

FIXTURES = Path(__file__).parent / "fixtures" / "insurance"


def _doc(*pages: str) -> F.DocumentText:
    text = "\f".join(pages).encode()
    return F.read_lines("doc.txt", text, max_pages=50, max_unzipped=10_000_000)


def _values(doc: F.DocumentText) -> dict[str, list]:
    return {k: [F.show(f.value) for f in v] for k, v in F.extract(doc).items()}


def test_fixture_schedule_is_read_completely():
    raw = (FIXTURES / "policy_schedule.txt").read_bytes()
    doc = F.read_lines("policy_schedule.txt", raw, max_pages=50, max_unzipped=10_000_000)
    found = F.extract(doc)
    assert doc.page_count == 2 and doc.unreadable_pages == []
    got = {k: F.show(v[0].value) for k, v in found.items()}
    assert got["insured.name"] == "MR. RAMESH KUMAR SHARMA"
    assert got["insured.phone"] == "9876543210"
    assert got["vehicle.registration_number"] == "MH12AB1234"
    assert got["vehicle.engine_number"] == "K12MN7654321"
    assert got["vehicle.chassis_number"] == "MA3EWDE1S00123456"
    assert got["policy.start_date"] == "2026-04-01"
    assert got["policy.end_date"] == "2027-03-31"
    assert got["policy.idv"] == "500000"
    assert got["premium.ncb"] == "4103.75"  # the 25 % before it is not an amount
    assert got["premium.gst"] == "3258.41"  # nor is the 18 %
    assert got["premium.total"] == "21361.00"
    assert got["cpa.cover"] == "Yes"
    assert found["premium.od"][0].page == 2
    assert "nominee.name" in got and got["nominee.name"] == "Sunita Sharma"  # heading skipped


def test_value_on_the_next_line_and_column_gaps():
    doc = _doc("Insured Name\nAsha Verma\nEngine No   AB12345   Chassis No   XY98765")
    values = _values(doc)
    assert values["insured.name"] == ["Asha Verma"]
    assert values["vehicle.engine_number"] == ["AB12345"]
    assert values["vehicle.chassis_number"] == ["XY98765"]


def test_label_without_a_valid_value_is_kept_as_unreadable():
    found = F.extract(_doc("Policy Start Date: to be confirmed"))
    assert found["policy.start_date"][0].value is None


def test_several_dates_formats():
    for text, expected in [
        ("Start Date: 01/04/2026", date(2026, 4, 1)),
        ("Start Date: 1-4-2026", date(2026, 4, 1)),
        ("Start Date: 2026-04-01", date(2026, 4, 1)),
        ("Start Date: 1st April 2026", date(2026, 4, 1)),
        ("Start Date: Apr 1, 2026", date(2026, 4, 1)),
        ("Start Date: 01.04.2026", date(2026, 4, 1)),
    ]:
        assert F.extract(_doc(text))["policy.start_date"][0].value == expected, text


def test_policy_period_gives_both_dates():
    found = F.extract(_doc("Policy Period: From 15/06/2026 To Midnight of 14/06/2027"))
    assert found["policy.start_date"][0].value == date(2026, 6, 15)
    assert found["policy.end_date"][0].value == date(2027, 6, 14)


@pytest.mark.parametrize(
    ("text", "amount"),
    [
        ("Total Premium: ₹ 21,361.00", "21361.00"),
        ("Total Premium: Rs. 21361", "21361"),
        ("Total Premium: INR 5,00,000", "500000"),
        ("GST (18%) 3,258.41", "3258.41"),
        ("NCB @ 25 % 4,103.75", "4103.75"),
    ],
)
def test_amounts(text, amount):
    found = F.extract(_doc(text))
    key = next(iter(found))
    assert F.show(found[key][0].value) == amount


@pytest.mark.parametrize(
    "written", ["MH12AB1234", "MH 12 AB 1234", "MH-12-AB-1234", "mh12ab1234", "MH.12.AB.1234"]
)
def test_registration_formats_normalize_the_same(written):
    assert F.normalize("reg", written) == "MH12AB1234"


def test_bh_series_registration():
    assert F.parse("reg", "22 BH 1234 AA") == "22BH1234AA"


@pytest.mark.parametrize(
    ("kind", "found", "reference"),
    [
        ("text", "MR. RAMESH KUMAR SHARMA", "Ramesh Kumar Sharma"),
        ("text", "Smt. Sunita  Sharma", "sunita sharma"),
        ("id", "3001/MC/2026/000123", "3001-MC-2026-000123"),
        ("id", "k12mn 7654321", "K12MN7654321"),
        ("money", Decimal("21361.00"), "21,361"),
        ("money", Decimal("500000"), 500000),
        ("date", date(2026, 4, 1), "01/04/2026"),
        ("date", date(2026, 4, 1), "1 Apr 2026"),
        ("phone", "9876543210", "+91 98765-43210"),
        ("email", "a@b.com", "A@B.COM"),
        ("year", 2023, "2023"),
        ("boolean", True, "Opted"),
        ("boolean", False, "Not opted"),
        ("list", ["Zero Depreciation", "Engine Protect"], "engine protect, zero depreciation"),
    ],
)
def test_no_false_mismatch_for_formatting(kind, found, reference):
    a, b = F.normalize(kind, found), F.normalize(kind, reference)
    assert a is not None and b is not None
    assert F.compare(kind, a, b).result == "match"


def test_near_name_needs_manual_review_and_different_name_mismatches():
    near = F.compare(
        "text", F.normalize("text", "Ramesh K Sharma"), F.normalize("text", "Ramesh Kumar Sharma")
    )
    assert near.result == "requires_manual_review"
    far = F.compare("text", F.normalize("text", "Anil Mehta"), F.normalize("text", "Ramesh Sharma"))
    assert far.result == "mismatch"


def test_differences_are_described():
    assert F.compare("money", Decimal("100.50"), Decimal("100")).difference == "Differs by 0.50"
    assert F.compare("date", date(2026, 4, 2), date(2026, 4, 1)).difference == "1 day(s) apart"
    diff = F.compare("list", ["a", "c"], ["a", "b"]).difference or ""
    assert "not in the document: b" in diff and "not in the reference: c" in diff


def test_reference_lookup_flat_or_nested():
    assert F.reference_value({"insured.name": "A"}, "insured.name") == (True, "A")
    assert F.reference_value({"insured": {"name": "B"}}, "insured.name") == (True, "B")
    assert F.reference_value({}, "insured.name") == (False, None)


def test_empty_text_page_is_unreadable():
    doc = _doc("Policy No: ABC1234", "   ")
    assert doc.unreadable_pages == [2]


def test_unknown_file_type_is_refused():
    from app.services.ai.extraction import ExtractionError

    with pytest.raises(ExtractionError):
        F.read_lines("doc.xls", b"x", max_pages=5, max_unzipped=1000)


def test_every_label_belongs_to_one_field():
    seen: dict[str, str] = {}
    for field in F.FIELDS:
        for label in field.labels:
            assert label.lower() not in seen, (label, seen.get(label.lower()), field.key)
            seen[label.lower()] = field.key


def test_a_pdf_schedule_is_read_page_by_page():
    # The fixture schedule drawn as a two-page PDF (the rupee sign is left out: the
    # standard PDF fonts cannot draw it). Pages keep their numbers; a blank page is
    # reported unreadable, never as fields missing.
    from tests.test_ai_extraction import make_pdf

    raw = (FIXTURES / "policy_schedule.txt").read_text(encoding="utf-8").replace("₹", "")
    pages = [[ln for ln in page.splitlines() if ln.strip()] for page in raw.split("\f")]
    assert len(pages) == 2
    pdf = make_pdf([pages[0], [], pages[1]])
    doc = F.read_lines("schedule.pdf", pdf, max_pages=50, max_unzipped=10_000_000)
    assert doc.page_count == 3
    assert doc.unreadable_pages == [2]
    found = F.extract(doc)
    reg = found["vehicle.registration_number"][0]
    assert (F.show(reg.value), reg.page) == ("MH12AB1234", 1)
    assert F.show(found["premium.total"][0].value) == "21361.00"
    assert [f.page for f in found["nominee.name"]] == [3]


def test_a_docx_document_is_one_page_of_paragraphs():
    from tests.test_ai_extraction import make_docx, para

    body = "".join(
        para(t)
        for t in (
            "TAX INVOICE",
            "Policy Number: 3001/MC/2026/000123",
            "Registration No: MH-12-AB-1234",
            "Total Premium Payable: 21,361.00",
        )
    )
    doc = F.read_lines("invoice.docx", make_docx(body), max_pages=50, max_unzipped=10_000_000)
    assert doc.page_count == 1
    got = _values(doc)
    assert got["policy.number"] == ["3001/MC/2026/000123"]
    assert got["vehicle.registration_number"] == ["MH12AB1234"]
    assert got["premium.total"] == ["21361.00"]


def test_model_search_asks_for_a_few_fields_per_call_within_the_budget():
    from app.services.ai import policy_documents

    class Ctx:
        def __init__(self) -> None:
            self.asked: list[list[str]] = []
            self.warnings: list[str] = []

        def progress(self, _message: str) -> None:
            pass

        def turn_over(self) -> bool:
            return False

        def call_model(self, *, prompt: str, contract, **_kw):
            self.asked.append([k for k in F.BY_KEY if f"- {k}:" in prompt])
            # One verified find (its quote is on page 1) and one invented one.
            return contract.model_validate(
                {
                    "items": [
                        {
                            "field": "insured.email",
                            "value": "a@example.com",
                            "page": 1,
                            "quote": "Mail: a@example.com",
                        },
                        {
                            "field": "insured.address",
                            "value": "Nowhere",
                            "page": 1,
                            "quote": "Address: Nowhere",
                        },
                    ]
                }
            )

    class Doc:
        title = "Schedule"
        text = F.DocumentText(pages=[F.PageText(1, ["Mail: a@example.com"])], page_count=1)

    wanted = [
        F.BY_KEY[k]
        for k in (
            "insured.email",
            "insured.address",
            "insured.phone",
            "vehicle.make_model",
            "policy.product",
            "policy.insurer",
            "nominee.name",
        )
    ]
    ctx = Ctx()
    found = policy_documents._model_search(ctx, Doc(), wanted, [6])
    assert [len(a) for a in ctx.asked] == [5, 2]  # five, then the rest
    assert list(found) == ["insured.email"]  # the quote not on the page is ignored
    assert any("ignored" in w for w in ctx.warnings)

    capped = Ctx()
    policy_documents._model_search(capped, Doc(), wanted, [1])
    assert len(capped.asked) == 1


def test_model_value_is_taken_from_its_answer_when_the_quote_holds_two():
    # Found live (ADR-232): parsing the quote took the first of two values on one line.
    from app.services.ai import policy_documents

    line = "Motor No. 4G15XY998877 / Frame No. MBJ11JV40P1234567"
    period = "Cover runs from 15/06/2026 until 14/06/2027"

    class Ctx:
        warnings: list[str]

        def __init__(self) -> None:
            self.warnings = []

        def progress(self, _m: str) -> None:
            pass

        def turn_over(self) -> bool:
            return False

        def call_model(self, *, contract, **_kw):
            items = [
                ("vehicle.chassis_number", "MBJ11JV40P1234567", line),
                ("policy.end_date", "14/06/2027", period),
                ("nominee.name", "Rahul Deshmukh (Son)", "Benefits to: Rahul Deshmukh (Son)"),
                ("vehicle.engine_number", "4G15XY000000", line),  # not in its quote
            ]
            return contract.model_validate(
                {"items": [{"field": f, "value": v, "page": 1, "quote": q} for f, v, q in items]}
            )

    class Doc:
        title = "Schedule"
        text = F.DocumentText(
            pages=[F.PageText(1, [line, period, "Benefits to: Rahul Deshmukh (Son)"])], page_count=1
        )

    wanted = [
        F.BY_KEY[k]
        for k in (
            "vehicle.chassis_number",
            "policy.end_date",
            "nominee.name",
            "vehicle.engine_number",
        )
    ]
    found = policy_documents._model_search(Ctx(), Doc(), wanted, [6])
    assert {k: F.show(v.value) for k, v in found.items()} == {
        "vehicle.chassis_number": "MBJ11JV40P1234567",
        "policy.end_date": "2027-06-14",
        "nominee.name": "Rahul Deshmukh",
    }
