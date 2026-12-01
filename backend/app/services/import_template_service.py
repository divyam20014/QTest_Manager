"""ADR-120: downloadable import templates (xlsx and csv) for test cases and defects.

Headers are the labels of the 22-field catalogue (plus the module's few extra import
columns), one example row, and in the workbook an 'Instructions' sheet, an 'Allowed values'
sheet and dropdown data validation on the enum columns (values come from the tenant's own
configured options). Mandatory columns have an amber header and a comment.
"""

from __future__ import annotations

import csv
import io
from uuid import UUID

import xlsxwriter
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.field_standards import (
    AUTOMATION_STATUSES,
    DEFECT_STATUSES,
    RESOLUTION_RULES,
    RESOLUTIONS,
    TEST_TYPE_DEFAULTS,
)
from app.core.import_columns import COLUMNS_BY_KIND, ImportColumn
from app.core.xlsx_report import XLSX_MEDIA_TYPE, safe_cell
from app.services import field_option_service

settings = get_settings()

CSV_MEDIA_TYPE = "text/csv"
VALIDATION_ROWS = 5000
_ROOT_CAUSES = [
    "requirements_gap",
    "code_defect",
    "design_flaw",
    "test_data_issue",
    "environment_issue",
    "third_party_integration",
    "other",
]
_REVIEW_STATUSES = ["Draft", "Ready for Review", "Approved", "Deprecated"]


def allowed_values(db: Session, tenant_id: UUID, kind: str) -> dict[str, list[str]]:
    """enum name -> allowed values for the module (the tenant's configured options)."""

    def opts(key: str) -> list[str]:
        return [o.code for o in field_option_service.list_options(db, tenant_id, key)]

    if kind == "requirement":
        return {
            "Type": opts("requirement_type"),
            "Priority": opts("requirement_priority"),
            "Status": ["Draft", "Approved", "Retired"],
        }
    if kind in ("test_case", "repository_case"):
        return {
            "Test Type": opts("test_type") or list(TEST_TYPE_DEFAULTS),
            "Priority": opts("test_case_priority"),
            "Severity": opts("test_case_severity"),
            "Automation Status": list(AUTOMATION_STATUSES),
            "Review Status": list(_REVIEW_STATUSES),
        }
    return {
        "Severity": opts("defect_severity"),
        "Priority": opts("defect_priority"),
        "Status": list(DEFECT_STATUSES),
        "Resolution": list(RESOLUTIONS),
        "Root Cause": list(_ROOT_CAUSES),
    }


def _columns(kind: str) -> list[ImportColumn]:
    return list(COLUMNS_BY_KIND[kind])


_NOUNS = {
    "test_case": "test case",
    "defect": "defect",
    "requirement": "requirement",
    "repository_case": "repository test case",
}
_SHEETS = {
    "test_case": "Test Cases",
    "defect": "Defects",
    "requirement": "Requirements",
    "repository_case": "Repository Test Cases",
}


def _sheet_title(kind: str) -> str:
    return _SHEETS[kind]


def build_csv(kind: str) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    columns = _columns(kind)
    writer.writerow([c.header for c in columns])
    writer.writerow([c.example for c in columns])
    return buffer.getvalue()


def _instruction_rows(kind: str, enums: dict[str, list[str]]) -> list[list[str]]:
    noun = _NOUNS[kind]
    if kind == "requirement":
        return _requirement_instructions(enums)
    if kind == "repository_case":
        return _repository_instructions(enums)
    rows: list[list[str]] = [
        [f"How to import {noun}s"],
        [
            "1. Fill one row per "
            + noun
            + " on the first sheet. Keep the header row exactly as it is."
        ],
        ["2. Delete the example row (or leave it: it is skipped)."],
        ["3. In the application choose Import, pick the project and upload the file."],
        ["4. Review the preview; fix rows with errors, or import only the valid rows."],
        [],
        ["Steps format"],
        ["Write all steps of a " + noun + " in ONE cell, one step per line (Alt+Enter in Excel):"],
        ["N. action | test data | expected result"],
        ["Example: 1. Open the claim | Policy: AUTO-100234 | The claim opens"],
        [
            "Keep the bars when a part is empty, e.g. '2. Click Save | | The record is saved'. "
            "A literal bar inside a part is written \\|. A line that does not start with a "
            "number continues the previous step."
        ],
        [
            "Each step needs an action"
            + (
                " and an expected result."
                if kind == "test_case"
                else "; test data and expected result are optional."
            )
        ],
        [],
        ["Rules"],
        [
            "Module: a path 'Module/Submodule/Feature'. Modules that do not exist are created "
            "(the preview lists them)."
        ],
        [
            "IDs: an id in the "
            + ("Test Case ID" if kind == "test_case" else "Bug ID")
            + " column is kept when it looks like "
            + ("TC_000123" if kind == "test_case" else "BUG_000123")
            + " and is not used twice in the file or already in your workspace; otherwise the "
            "next id is assigned. Leave it empty to get the next ids."
        ],
        [
            "Allowed file types: .xlsx and .csv (UTF-8; comma, semicolon or tab). Formulas, macros "
            f"and external links are not accepted. At most {settings.import_max_rows:,} rows and "
            f"{settings.import_file_max_bytes // (1024 * 1024)} MB per file."
        ],
        [
            "Columns marked 'ignored' are produced by an export and are not read on import "
            "(they are derived by the application)."
        ],
    ]
    if kind == "defect":
        rows += [
            [
                "Reporter is the user who imports; Date Reported is the import time. "
                "Status defaults to New; any status is accepted when its Resolution fits "
                "(see the Allowed values sheet)."
            ],
            ["Linked Issues / Test Case ID: test case ids of the same project separated by ';'."],
        ]
    return rows + _column_rows(kind, enums)


def _repository_instructions(enums: dict[str, list[str]]) -> list[list[str]]:
    rows: list[list[str]] = [
        ["How to import repository test cases"],
        ["1. Fill one row per test case on the first sheet. Keep the header row as it is."],
        ["2. Delete the example row (or leave it: it is skipped)."],
        ["3. In the application open Repository > Import / Export and upload the file."],
        ["4. Review the preview. Fix rows with errors, or import only the valid rows."],
        [],
        ["Steps format"],
        ["Write all steps of a test case in ONE cell, one step per line (Alt+Enter in Excel):"],
        ["N. action | test data | expected result"],
        ["Example: 1. Open the claim | Policy: AUTO-100234 | The claim opens"],
        [],
        ["Rules"],
        [
            "Eight columns must be in the file (marked Required): Test Case ID, Domain, "
            "Product, Module, Scenario Description, Description, Test Steps and Expected "
            "Result. Every other column is optional. Columns may be in any order and may be "
            "named differently (they are matched by name); any other column is added to the "
            "Description. Merged cells are filled down, and a test case may span several rows "
            "(one step per row) by repeating or merging its Test Case ID. A workbook may have "
            "several sheets: each sheet with these columns is imported, and a sheet may take "
            "the place of the Module column (its test cases go under a module named after the "
            "sheet). Missing optional details are filled with defaults (Priority Medium, a "
            "title taken from the description) and reported. Preconditions and Test Data are "
            "needed before a test case can be submitted for review; the preview warns when "
            "they are empty."
        ],
        [
            "Position: Domain, Product, Sub-product and Module (or 'Module/Submodule', or the "
            "Sub Module column). Nodes that do not exist are created (the preview lists them)."
        ],
        [
            "Test Case ID: an id of an existing repository test case updates it, only when you "
            "choose 'Update existing' in the dialog; otherwise that row is skipped. An approved "
            "test case that changes gets a new version and returns to draft. A test case under "
            "review or archived cannot be updated."
        ],
        [
            "Duplicates: a title already used in the same place is flagged. Choose whether to "
            "skip such rows or create them anyway."
        ],
        [
            "Allowed file types: .xlsx and .csv (UTF-8; comma, semicolon or tab). Formulas, macros "
            f"and external links are not accepted. At most {settings.import_max_rows:,} rows and "
            f"{settings.import_file_max_bytes // (1024 * 1024)} MB per file."
        ],
        [
            "Columns marked 'ignored' are produced by an export and are not read on import "
            "(they are derived by the application)."
        ],
    ]
    return rows + _column_rows("repository_case", enums)


def _requirement_instructions(enums: dict[str, list[str]]) -> list[list[str]]:
    rows: list[list[str]] = [
        ["How to import requirements"],
        ["1. Fill one row per requirement on the first sheet. Keep the header row as it is."],
        ["2. Delete the example row (or leave it: it is skipped)."],
        ["3. In the application choose Import, pick the project and upload the file."],
        ["4. Review the preview; fix rows with errors, or import only the valid rows."],
        [],
        ["Rules"],
        [
            "Importing only creates requirements. An ID already used in your workspace gets a "
            "new one, with a warning; the existing requirement is not changed."
        ],
        ["Acceptance criteria: one per line in one cell (Alt+Enter in Excel), at most 50."],
        [
            "Task: one task id of the project. A row without one goes to 'Unassigned "
            "requirements'."
        ],
        [
            "Allowed file types: .xlsx and .csv (UTF-8; comma, semicolon or tab). Formulas, macros "
            f"and external links are not accepted. At most {settings.import_max_rows:,} rows and "
            f"{settings.import_file_max_bytes // (1024 * 1024)} MB per file."
        ],
        ["Word and PDF documents are not read: attach them to a requirement instead."],
    ]
    return rows + _column_rows("requirement", enums)


def _column_rows(kind: str, enums: dict[str, list[str]]) -> list[list[str]]:
    rows: list[list[str]] = [
        [],
        ["Columns"],
        ["Column", "Required", "Allowed values / format", "Notes"],
    ]
    for col in _columns(kind):
        values = enums.get(col.enum or "")
        fmt = ", ".join(values) if values else "Text"
        required = "Ignored" if col.readonly else ("Required" if col.mandatory else "Optional")
        rows.append([col.header, required, fmt, col.note])
    return rows


def build_xlsx(db: Session, tenant_id: UUID, kind: str) -> bytes:
    enums = allowed_values(db, tenant_id, kind)
    columns = _columns(kind)
    buffer = io.BytesIO()
    workbook = xlsxwriter.Workbook(
        buffer, {"in_memory": True, "strings_to_formulas": False, "remove_timezone": True}
    )
    header_fmt = workbook.add_format(
        {
            "bold": True,
            "bg_color": "#1E293B",
            "font_color": "#FFFFFF",
            "border": 1,
            "valign": "top",
            "text_wrap": True,
        }
    )
    required_fmt = workbook.add_format(
        {
            "bold": True,
            "bg_color": "#FDE68A",
            "font_color": "#1F2937",
            "border": 1,
            "valign": "top",
            "text_wrap": True,
        }
    )
    ignored_fmt = workbook.add_format(
        {
            "bold": True,
            "bg_color": "#CBD5E1",
            "font_color": "#334155",
            "border": 1,
            "valign": "top",
            "text_wrap": True,
        }
    )
    cell_fmt = workbook.add_format({"valign": "top", "text_wrap": True})
    title_fmt = workbook.add_format({"bold": True, "font_size": 14})
    bold_fmt = workbook.add_format({"bold": True})
    wrap_fmt = workbook.add_format({"text_wrap": True, "valign": "top"})

    data = workbook.add_worksheet(_sheet_title(kind))
    instructions = workbook.add_worksheet("Instructions")
    allowed = workbook.add_worksheet("Allowed values")

    # --- Allowed values sheet: one column per list, validation points here ------------------
    ranges: dict[str, str] = {}
    for index, (name, values) in enumerate(enums.items()):
        allowed.write_string(0, index, name, header_fmt)
        for row, value in enumerate(values, start=1):
            allowed.write_string(row, index, safe_cell(value))
        letter = xlsxwriter.utility.xl_col_to_name(index)
        if values:
            ranges[name] = f"='Allowed values'!${letter}$2:${letter}${len(values) + 1}"
        allowed.set_column(index, index, max(14, len(name) + 2, *(len(v) + 2 for v in values)))
    if kind == "defect":
        start = max((len(v) for v in enums.values()), default=0) + 3
        allowed.write_string(start, 0, "Status", bold_fmt)
        allowed.write_string(start, 1, "Resolution rule", bold_fmt)
        for offset, status in enumerate(DEFECT_STATUSES, start=1):
            rule = RESOLUTION_RULES[status]
            if rule.allowed:
                text_rule = ("Required: " if rule.required else "Optional: ") + ", ".join(
                    sorted(rule.allowed)
                )
            else:
                text_rule = "Must be empty"
            allowed.write_string(start + offset, 0, status)
            allowed.write_string(start + offset, 1, text_rule)
        allowed.set_column(1, 1, 40)

    # --- data sheet -------------------------------------------------------------------------
    for index, col in enumerate(columns):
        fmt = ignored_fmt if col.readonly else (required_fmt if col.mandatory else header_fmt)
        data.write_string(0, index, col.header, fmt)
        if col.mandatory:
            data.write_comment(0, index, "Required")
        elif col.readonly:
            data.write_comment(0, index, "Ignored on import (derived by the application)")
        data.write_string(1, index, safe_cell(col.example), cell_fmt)
        wide = col.key in ("steps", "repro_steps", "criteria", "description", "title")
        width = 60 if wide else max(14, min(len(col.header) + 4, 34))
        data.set_column(index, index, width)
        if col.enum and col.enum in ranges and not col.readonly:
            data.data_validation(
                1,
                index,
                VALIDATION_ROWS,
                index,
                {
                    "validate": "list",
                    "source": ranges[col.enum],
                    "ignore_blank": True,
                    "error_title": col.header,
                    "error_message": "Choose one of the values on the 'Allowed values' sheet.",
                },
            )
    data.set_row(1, 48)
    data.freeze_panes(1, 0)

    # --- instructions sheet -----------------------------------------------------------------
    rows = _instruction_rows(kind, enums)
    for row_index, line in enumerate(rows):
        for col_index, value in enumerate(line):
            if row_index == 0:
                instructions.write_string(row_index, col_index, value, title_fmt)
            elif len(line) == 1 and value in ("Steps format", "Rules", "Columns"):
                instructions.write_string(row_index, col_index, value, bold_fmt)
            elif line == ["Column", "Required", "Allowed values / format", "Notes"]:
                instructions.write_string(row_index, col_index, value, header_fmt)
            elif len(line) == 1:
                instructions.write_string(row_index, col_index, safe_cell(value))
            else:
                instructions.write_string(row_index, col_index, safe_cell(value), wrap_fmt)
    instructions.set_column(0, 0, 34)
    instructions.set_column(1, 1, 12)
    instructions.set_column(2, 2, 60)
    instructions.set_column(3, 3, 60)
    workbook.close()
    return buffer.getvalue()


def template_filename(kind: str, fmt: str) -> str:
    return f"{kind}_import_template.{fmt}"


__all__ = [
    "CSV_MEDIA_TYPE",
    "XLSX_MEDIA_TYPE",
    "allowed_values",
    "build_csv",
    "build_xlsx",
    "template_filename",
]
