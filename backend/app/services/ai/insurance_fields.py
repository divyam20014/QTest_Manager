"""Motor insurance document fields (ADR-232): catalogue, extraction by label, comparison.

Pure functions, no database and no model. The Policy Document Validation agent uses them
to read generated documents (quotation, proposal, policy schedule, invoice, endorsement,
cancellation) and the Premium Validation agent to read a stage's premium from a document.

Extraction works on the document's own lines, page by page (`read_lines`): the knowledge
base's chunks join lines into paragraphs and lift all-capital lines out as headings, which
would lose a schedule's "REGISTRATION NO: MH12AB1234" layout. On each line every known label
is found; a field's value is the text between its label and the next label (or the next
line, when the label stands alone), parsed by the field's type. Nothing is inferred: a
label with no valid value next to it is reported as such.

Comparison is by type, so formatting never makes a false mismatch: names ignore case,
spacing, punctuation and honorifics; identifiers ignore spaces and hyphens; amounts compare
as decimals and dates as dates, whatever their format.
"""

import io
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from rapidfuzz import fuzz

from app.services.ai import extraction
from app.services.ai.premium import to_decimal

# --- catalogue ---------------------------------------------------------------------------


@dataclass(frozen=True)
class FieldDef:
    key: str
    label: str
    group: str
    type: str  # text, id, reg, phone, email, money, number, year, date, boolean, list
    labels: tuple[str, ...]


GROUPS = {
    "customer": "Customer details",
    "vehicle": "Vehicle details",
    "policy": "Policy details",
    "premium": "Premium details",
    "additional": "Nominee, appointee and CPA",
}

FIELDS: tuple[FieldDef, ...] = (
    FieldDef(
        "insured.name",
        "Insured name",
        "customer",
        "text",
        (
            "Name of the Insured",
            "Name of Insured",
            "Insured's Name",
            "Insured Name",
            "Name of Proposer",
            "Proposer Name",
            "Policy Holder Name",
            "Policyholder Name",
            "Customer Name",
        ),
    ),
    FieldDef(
        "insured.phone",
        "Mobile number",
        "customer",
        "phone",
        (
            "Mobile Number",
            "Mobile No.",
            "Mobile No",
            "Mobile",
            "Phone Number",
            "Phone No",
            "Contact Number",
            "Contact No",
        ),
    ),
    FieldDef(
        "insured.email",
        "Email",
        "customer",
        "email",
        ("Email Address", "Email ID", "E-mail ID", "E-mail", "Email"),
    ),
    FieldDef(
        "insured.address",
        "Address",
        "customer",
        "text",
        (
            "Communication Address",
            "Correspondence Address",
            "Address of the Insured",
            "Insured Address",
            "Address",
        ),
    ),
    FieldDef(
        "vehicle.registration_number",
        "Registration number",
        "vehicle",
        "reg",
        (
            "Registration Number",
            "Registration No.",
            "Registration No",
            "Regn. No.",
            "Regn No",
            "Reg. No.",
            "Reg No",
            "Vehicle Number",
            "Vehicle No",
        ),
    ),
    FieldDef(
        "vehicle.engine_number",
        "Engine number",
        "vehicle",
        "id",
        ("Engine Number", "Engine No.", "Engine No"),
    ),
    FieldDef(
        "vehicle.chassis_number",
        "Chassis number",
        "vehicle",
        "id",
        ("Chassis Number", "Chassis No.", "Chassis No", "VIN"),
    ),
    FieldDef(
        "vehicle.make_model",
        "Make and model",
        "vehicle",
        "text",
        (
            "Vehicle Make / Model",
            "Vehicle Make/Model",
            "Make & Model",
            "Make and Model",
            "Make / Model",
            "Make/Model",
        ),
    ),
    FieldDef(
        "vehicle.manufacturing_year",
        "Manufacturing year",
        "vehicle",
        "year",
        ("Year of Manufacture", "Manufacturing Year", "Mfg. Year", "Mfg Year", "YOM"),
    ),
    FieldDef(
        "policy.number",
        "Policy number",
        "policy",
        "id",
        ("Policy Number", "Policy No.", "Policy No", "Certificate Number", "Certificate No"),
    ),
    FieldDef(
        "policy.start_date",
        "Policy start date",
        "policy",
        "date",
        ("Policy Start Date", "Risk Start Date", "Start Date", "Effective From"),
    ),
    FieldDef(
        "policy.end_date",
        "Policy end date",
        "policy",
        "date",
        ("Policy End Date", "Risk End Date", "End Date", "Expiry Date", "Valid Till", "Valid Upto"),
    ),
    FieldDef(
        "policy.product",
        "Product",
        "policy",
        "text",
        ("Product Name", "Product"),
    ),
    FieldDef(
        "policy.insurer",
        "Insurer",
        "policy",
        "text",
        ("Name of Insurer", "Insurer Name", "Insurance Company", "Insurer"),
    ),
    FieldDef(
        "policy.idv",
        "IDV",
        "policy",
        "money",
        ("Total IDV", "Insured Declared Value", "IDV"),
    ),
    FieldDef(
        "premium.od",
        "OD premium",
        "premium",
        "money",
        ("Basic Own Damage Premium", "Basic OD Premium", "Own Damage Premium", "OD Premium"),
    ),
    FieldDef(
        "premium.od_net",
        "Net OD premium",
        "premium",
        "money",
        (
            "Net Own Damage Premium",
            "Net OD Premium",
            "Total OD Premium",
            "Total Own Damage Premium",
        ),
    ),
    FieldDef(
        "premium.tp",
        "TP premium",
        "premium",
        "money",
        (
            "Basic Third Party Premium",
            "Third Party Premium",
            "Basic TP Premium",
            "TP Premium",
            "Liability Premium",
        ),
    ),
    FieldDef(
        "premium.pa_cpa",
        "PA / CPA premium",
        "premium",
        "money",
        (
            "PA Cover for Owner Driver",
            "PA Cover Owner Driver",
            "Compulsory PA Premium",
            "PA Owner Driver Premium",
            "CPA Premium",
        ),
    ),
    FieldDef(
        "premium.addons",
        "Add-on premium",
        "premium",
        "money",
        (
            "Total Add-on Premium",
            "Add-on Cover Premium",
            "Add-on Premium",
            "Addon Premium",
            "Add-ons Premium",
        ),
    ),
    FieldDef(
        "premium.ncb",
        "NCB amount",
        "premium",
        "money",
        (
            "No Claim Bonus Discount",
            "No Claim Bonus Amount",
            "NCB Discount",
            "NCB Amount",
            "No Claim Bonus",
            "NCB",
        ),
    ),
    FieldDef(
        "ncb.percent",
        "NCB percentage",
        "premium",
        "number",
        ("NCB Percentage", "No Claim Bonus %", "NCB %", "NCB Percent"),
    ),
    FieldDef(
        "premium.discount",
        "Discount",
        "premium",
        "money",
        ("Total Discount", "Other Discount", "Discount"),
    ),
    FieldDef(
        "premium.net",
        "Net premium",
        "premium",
        "money",
        ("Net Premium", "Premium before GST", "Premium before Tax", "Taxable Value"),
    ),
    FieldDef(
        "premium.gst",
        "GST",
        "premium",
        "money",
        ("Goods and Services Tax", "Total GST", "IGST", "GST"),
    ),
    FieldDef(
        "premium.total",
        "Total premium",
        "premium",
        "money",
        (
            "Total Premium Payable",
            "Total Amount Payable",
            "Final Premium",
            "Gross Premium",
            "Total Payable",
            "Amount Payable",
            "Total Premium",
            "Total Amount",
        ),
    ),
    FieldDef(
        "addons.list",
        "Add-ons opted",
        "policy",
        "list",
        ("Add-on Covers Opted", "Add-ons Opted", "Add-on Covers", "Add-ons", "Addons"),
    ),
    FieldDef(
        "nominee.name",
        "Nominee name",
        "additional",
        "text",
        ("Name of Nominee", "Nominee Name", "Nominee"),
    ),
    FieldDef(
        "nominee.relationship",
        "Nominee relationship",
        "additional",
        "text",
        (
            "Nominee Relationship",
            "Relationship with Nominee",
            "Relationship with Insured",
            "Relationship",
        ),
    ),
    FieldDef(
        "nominee.age",
        "Nominee age",
        "additional",
        "number",
        ("Age of Nominee", "Nominee Age"),
    ),
    FieldDef(
        "appointee.name",
        "Appointee name",
        "additional",
        "text",
        ("Name of Appointee", "Appointee Name", "Appointee"),
    ),
    FieldDef(
        "cpa.cover",
        "CPA cover opted",
        "additional",
        "boolean",
        ("CPA Cover Opted", "CPA Opted", "CPA Cover", "CPA Status"),
    ),
    FieldDef(
        "cpa.sum_insured",
        "CPA sum insured",
        "additional",
        "money",
        ("CPA Sum Insured", "PA Sum Insured", "Sum Insured (CPA)"),
    ),
)
BY_KEY = {f.key: f for f in FIELDS}
# Labels that give a policy period: both dates in one value ("01/04/2026 to 31/03/2027").
PERIOD_LABELS = ("Period of Insurance", "Policy Period", "Period of Cover", "Insurance Period")

# What a document of each role normally holds. A field outside its role that is not found
# is not reported missing (a nominee is not expected on an invoice).
_ALL = {f.key for f in FIELDS}
_PREMIUM = {f.key for f in FIELDS if f.group == "premium"}
ROLE_FIELDS: dict[str, set[str]] = {
    "policy_schedule": _ALL,
    "proposal": _ALL - {"policy.number"},
    "quotation": {f.key for f in FIELDS if f.group in ("vehicle", "premium")}
    | {
        "insured.name",
        "policy.idv",
        "policy.insurer",
        "policy.product",
        "addons.list",
        "cpa.cover",
        "cpa.sum_insured",
    },
    "invoice": _PREMIUM | {"insured.name", "policy.number", "policy.insurer"},
    "endorsement": {"policy.number", "insured.name"},
    "cancellation": {"policy.number", "insured.name", "policy.start_date", "policy.end_date"},
}

RESULT_TYPES = (
    "match",
    "mismatch",
    "missing_in_document",
    "missing_in_source",
    "unable_to_extract",
    "not_applicable",
    "requires_manual_review",
)

# --- reading lines -------------------------------------------------------------------------


@dataclass
class PageText:
    number: int
    lines: list[str]


@dataclass
class DocumentText:
    pages: list[PageText] = field(default_factory=list)
    unreadable_pages: list[int] = field(default_factory=list)
    page_count: int = 0

    def text_of(self, page: int) -> str:
        found = next((p for p in self.pages if p.number == page), None)
        return "\n".join(found.lines) if found else ""


def read_lines(
    file_name: str, contents: bytes, *, max_pages: int, max_unzipped: int
) -> DocumentText:
    """The document's lines, page by page (a DOCX or text file is one page; a form feed
    starts a new page in a text file). Raises `extraction.ExtractionError`."""
    extension = Path(file_name).suffix.lower()
    out = DocumentText()
    if extension == ".pdf":
        from pypdf import PdfReader

        try:
            reader = PdfReader(io.BytesIO(contents))
            if reader.is_encrypted and not reader.decrypt(""):
                raise extraction.ExtractionError("The PDF is password-protected")
            pages = list(reader.pages)
        except extraction.ExtractionError:
            raise
        except Exception as exc:  # noqa: BLE001 -- any parser failure is "cannot read"
            raise extraction.ExtractionError("The PDF is damaged or not a valid PDF") from exc
        if len(pages) > max_pages:
            raise extraction.ExtractionError(
                f"The PDF has {len(pages)} pages; the limit is {max_pages}"
            )
        out.page_count = len(pages)
        for number, page in enumerate(pages, start=1):
            try:
                text = page.extract_text() or ""
            except Exception:  # noqa: BLE001 -- one bad page must not lose the others
                text = ""
            if sum(c.isalnum() for c in text) < extraction._MIN_PAGE_ALNUM:
                out.unreadable_pages.append(number)
                continue
            out.pages.append(
                PageText(number, [ln.strip() for ln in text.splitlines() if ln.strip()])
            )
        return out
    if extension == ".docx":
        extracted = extraction._extract_docx(contents, max_unzipped)
        out.page_count = 1
        out.pages.append(PageText(1, [b.text for b in extracted.blocks if b.text.strip()]))
        return out
    if extension in (".txt", ".md"):
        try:
            text = contents.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise extraction.ExtractionError("The text file is not UTF-8") from exc
        parts = text.replace("\r\n", "\n").split("\f")
        out.page_count = len(parts)
        for number, part in enumerate(parts, start=1):
            lines = [ln.strip() for ln in part.split("\n") if ln.strip()]
            if lines:
                out.pages.append(PageText(number, lines))
            else:
                out.unreadable_pages.append(number)
        return out
    raise extraction.ExtractionError(f"Files of type '{extension or '(none)'}' cannot be read")


# --- parsing values ------------------------------------------------------------------------

_MONTHS = {
    m: i
    for i, names in enumerate(
        [
            ("jan", "january"),
            ("feb", "february"),
            ("mar", "march"),
            ("apr", "april"),
            ("may",),
            ("jun", "june"),
            ("jul", "july"),
            ("aug", "august"),
            ("sep", "sept", "september"),
            ("oct", "october"),
            ("nov", "november"),
            ("dec", "december"),
        ],
        start=1,
    )
    for m in names
}
_DATE = re.compile(
    r"\b(?:(?P<y1>\d{4})-(?P<m1>\d{1,2})-(?P<d1>\d{1,2})"
    r"|(?P<d2>\d{1,2})[/.\-](?P<m2>\d{1,2})[/.\-](?P<y2>\d{4})"
    r"|(?P<d3>\d{1,2})(?:st|nd|rd|th)?[\s\-/]+(?P<mon3>[A-Za-z]{3,9})[\s\-/,]+(?P<y3>\d{4})"
    r"|(?P<mon4>[A-Za-z]{3,9})\s+(?P<d4>\d{1,2}),?\s+(?P<y4>\d{4}))\b"
)
_AMOUNT = re.compile(
    r"(?<![\w.])(?:₹|rs\.?|inr)?\s*(?P<n>-?\d{1,3}(?:,\d{2,3})+(?:\.\d{1,2})?|-?\d+(?:\.\d{1,2})?)"
    r"(?![\d.]*\s*%)(?![/\-]\d)",
    re.IGNORECASE,
)
_REG = re.compile(
    r"\b(?:(?P<yy>\d{2})\s*-?\s*BH\s*-?\s*(?P<bn>\d{4})\s*-?\s*(?P<bl>[A-Z]{1,2})"
    r"|(?P<st>[A-Z]{2})\s*[-.]?\s*(?P<rto>\d{1,2})\s*[-.]?\s*(?P<ser>[A-Z]{0,3})\s*[-.]?\s*(?P<num>\d{1,4}))\b",
    re.IGNORECASE,
)
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9/\-]{3,39}")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_HONORIFICS = re.compile(r"\b(mr|mrs|ms|miss|dr|shri|sri|smt|kumari|km|m/s|messrs)\b\.?", re.I)
_YES = ("yes", "y", "opted", "included", "covered", "applicable", "selected", "true", "availed")
_NO = (
    "not opted",
    "not included",
    "not covered",
    "not applicable",
    "not selected",
    "not availed",
    "excluded",
    "nil",
    "no",
    "n",
    "na",
    "n/a",
    "false",
)


def _date_from(match: re.Match) -> date | None:
    g = match.groupdict()
    try:
        if g["y1"]:
            return date(int(g["y1"]), int(g["m1"]), int(g["d1"]))
        if g["y2"]:
            return date(int(g["y2"]), int(g["m2"]), int(g["d2"]))  # day first (India)
        month_name, day, year = (
            (g["mon3"], g["d3"], g["y3"]) if g["y3"] else (g["mon4"], g["d4"], g["y4"])
        )
        month = _MONTHS.get(month_name.lower())
        return date(int(year), month, int(day)) if month else None
    except ValueError:
        return None


def parse_dates(text: str) -> list[date]:
    return [d for d in (_date_from(m) for m in _DATE.finditer(text)) if d is not None]


def _clean_text(segment: str) -> str | None:
    # Two or more spaces (a column gap) or a cell separator end the value.
    value = re.split(r"\s{2,}|\s\|\s|\t", segment.strip(), maxsplit=1)[0]
    value = value.strip(" :;,|-–")
    # A one-word note in brackets after a name, such as "(Son)", is not part of it.
    value = re.sub(r"\s*\([A-Za-z]+\)$", "", value)
    if not value or not any(c.isalpha() for c in value):
        return None
    return value[:200]


def parse(kind: str, segment: str) -> Any:
    """The typed value in `segment`, or None. Strings for display, typed values compare."""
    text = segment.strip()
    if not text:
        return None
    if kind == "text":
        return _clean_text(text)
    if kind == "money":
        stripped = _DATE.sub(" ", text)
        m = _AMOUNT.search(stripped)
        return to_decimal(m.group("n")) if m else None
    if kind == "number":
        m = re.search(r"-?\d+(?:\.\d+)?", text)
        return to_decimal(m.group(0)) if m else None
    if kind == "year":
        found = parse_dates(text)
        if found:
            return found[0].year
        m = re.search(r"\b(19[5-9]\d|20\d{2})\b", text)
        return int(m.group(1)) if m else None
    if kind == "date":
        found = parse_dates(text)
        return found[0] if found else None
    if kind == "reg":
        m = _REG.search(text)
        if not m:
            return None
        if m.group("yy"):
            return f"{m.group('yy')}BH{m.group('bn')}{m.group('bl')}".upper()
        return f"{m.group('st')}{m.group('rto')}{m.group('ser')}{m.group('num')}".upper()
    if kind == "id":
        for token in _ID.findall(text):
            if any(c.isdigit() for c in token):
                return token.strip("-/").upper()
        return None
    if kind == "phone":
        digits = re.sub(r"\D", "", text.split("  ")[0])
        return digits[-10:] if len(digits) >= 10 else None
    if kind == "email":
        m = _EMAIL.search(text)
        return m.group(0).lower() if m else None
    if kind == "boolean":
        low = " ".join(re.sub(r"[^\w/ ]", " ", text.lower()).split())
        for word in _NO:
            if low == word or low.startswith(word + " "):
                return False
        for word in _YES:
            if low == word or low.startswith(word + " "):
                return True
        return None
    if kind == "list":
        value = _clean_text(text) or ""
        items = [i.strip(" .") for i in re.split(r",|;|\s/\s|\s&\s|\band\b", value)]
        items = [" ".join(i.split()) for i in items if i and any(c.isalpha() for c in i)]
        return items or None
    return None


def show(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, list):
        return ", ".join(str(v) for v in value)
    return str(value)


# --- extraction ----------------------------------------------------------------------------


@dataclass
class Found:
    key: str
    value: Any  # typed (None when the label had no valid value)
    page: int
    evidence: str  # the line, trimmed
    method: str = "label"  # label | model


def _label_pattern() -> tuple[re.Pattern, dict[str, str]]:
    owner: dict[str, str] = {}
    for f in FIELDS:
        for label in f.labels:
            owner[label.lower()] = f.key
    for label in PERIOD_LABELS:
        owner[label.lower()] = "policy.period"
    labels = sorted(owner, key=len, reverse=True)
    body = "|".join(re.escape(label).replace(r"\ ", r"\s*") for label in labels)
    return re.compile(rf"(?<![\w])(?:{body})(?![\w])", re.IGNORECASE), owner


_LABELS, _OWNER = _label_pattern()


def _owner_of(text: str) -> str | None:
    return _OWNER.get(" ".join(text.lower().split()))


_HEADING_WORD = re.compile(r"(details|information|particulars|section)\b", re.IGNORECASE)


def _strip_separator(segment: str) -> str:
    return re.sub(r"^[\s:：\-–—|.=>]+", "", segment)


def extract(doc: DocumentText) -> dict[str, list[Found]]:
    """Every label occurrence with its value, per field key, in page order."""
    out: dict[str, list[Found]] = {}

    def add(key: str, value: Any, page: int, line: str) -> None:
        out.setdefault(key, []).append(Found(key, value, page, line[:300]))

    for page in doc.pages:
        lines = page.lines
        for i, line in enumerate(lines):
            hits = list(_LABELS.finditer(line))
            for j, hit in enumerate(hits):
                key = _owner_of(hit.group(0))
                if key is None:
                    continue
                end = hits[j + 1].start() if j + 1 < len(hits) else len(line)
                segment = _strip_separator(line[hit.end() : end])
                if _HEADING_WORD.match(segment):
                    continue  # "NOMINEE DETAILS": a section heading, not a value
                evidence = line
                if not segment.strip() and j == len(hits) - 1 and i + 1 < len(lines):
                    following = lines[i + 1]
                    first = _LABELS.match(following)
                    if first is None:
                        segment, evidence = following, f"{line} / {following}"
                if key == "policy.period":
                    dates = parse_dates(segment)
                    if len(dates) >= 2:
                        add("policy.start_date", dates[0], page.number, evidence)
                        add("policy.end_date", dates[1], page.number, evidence)
                    continue
                add(key, parse(BY_KEY[key].type, segment), page.number, evidence)
    return out


# --- comparison ----------------------------------------------------------------------------


def _norm_text(value: str) -> str:
    value = _HONORIFICS.sub(" ", value.casefold())
    value = re.sub(r"[^\w\s]", " ", value)
    return " ".join(value.split())


def normalize(kind: str, value: Any) -> Any:
    """A comparable form of an extracted or reference value; None if it cannot be read."""
    if value is None:
        return None
    if kind == "text":
        return _norm_text(str(value)) or None
    if kind in ("id", "reg"):
        parsed = value if kind == "id" else (parse("reg", str(value)) or str(value))
        return re.sub(r"[^A-Za-z0-9]", "", str(parsed)).upper() or None
    if kind == "money" or kind == "number":
        return value if isinstance(value, Decimal) else to_decimal(value)
    if kind == "year":
        if isinstance(value, int) and not isinstance(value, bool):
            return value
        return parse("year", str(value))
    if kind == "date":
        if isinstance(value, date):
            return value
        return parse("date", str(value))
    if kind == "phone":
        return parse("phone", str(value))
    if kind == "email":
        return str(value).strip().lower() or None
    if kind == "boolean":
        return value if isinstance(value, bool) else parse("boolean", str(value))
    if kind == "list":
        items = value if isinstance(value, list) else parse("list", str(value)) or []
        return tuple(sorted({_norm_text(str(i)) for i in items if str(i).strip()})) or None
    return value


def _initials_match(a: str, b: str) -> bool:
    """'ramesh k sharma' and 'ramesh kumar sharma': word by word equal, or one is the
    other's initial."""
    left, right = a.split(), b.split()
    if len(left) != len(right) or len(left) < 2:
        return False
    initials = 0
    for x, y in zip(left, right, strict=True):
        if x == y:
            continue
        if (len(x) == 1 and y.startswith(x)) or (len(y) == 1 and x.startswith(y)):
            initials += 1
            continue
        return False
    return initials > 0


@dataclass
class Comparison:
    result: str  # match | mismatch | requires_manual_review
    difference: str | None = None


def compare(kind: str, found: Any, expected: Any) -> Comparison:
    """`found` and `expected` already normalized and not None."""
    if found == expected:
        return Comparison("match")
    if kind == "text":
        score = fuzz.token_sort_ratio(found, expected)
        if _initials_match(found, expected):
            return Comparison("requires_manual_review", "Same name with an initial for a word")
        if score >= 90 or fuzz.token_set_ratio(found, expected) == 100:
            return Comparison(
                "requires_manual_review", f"Close but not identical ({score:.0f}% similar)"
            )
        return Comparison("mismatch", "Different text")
    if kind in ("money", "number"):
        return Comparison("mismatch", f"Differs by {format(found - expected, 'f')}")
    if kind == "date":
        return Comparison("mismatch", f"{abs((found - expected).days)} day(s) apart")
    if kind == "list":
        missing = sorted(set(expected) - set(found))
        extra = sorted(set(found) - set(expected))
        parts = []
        if missing:
            parts.append("not in the document: " + ", ".join(missing))
        if extra:
            parts.append("not in the reference: " + ", ".join(extra))
        return Comparison("mismatch", "; ".join(parts))
    return Comparison("mismatch", "Different value")


NOT_APPLICABLE_WORDS = ("n/a", "na", "not applicable", "-", "none")


def reference_value(reference: dict, key: str) -> tuple[bool, Any]:
    """(given, value) for a field from the reference data, flat dotted or nested."""
    if key in reference:
        return True, reference[key]
    node: Any = reference
    for part in key.split("."):
        if not isinstance(node, dict) or part not in node:
            return False, None
        node = node[part]
    return True, node
