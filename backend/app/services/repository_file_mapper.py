"""ADR-171: reading any file for the repository import, whatever its columns and sheets.

The standard import (ADR-120) wants a fixed layout. A repository import takes what people
really have: a workbook of several sheets, a header that is not on the first row, columns in
any order, names that are close to ours or entirely different. So this module

* reads **every** visible sheet of a workbook and finds each sheet's header row by content
  (the row of the first rows that names the most known fields);
* matches each header to a field by label, key, alias or a clear close spelling, and lets the
  user's manual choices win (``column_map``: a field key, ``__extra__`` or ``__skip__``);
* keeps what it cannot match: the value of an unmatched column is added to the Description
  as "Header: value" (unless the user chose to skip the column), so nothing is silently lost;
* uses the sheet's name as the Module of a sheet that has no Module column, when the
  workbook has several data sheets, so a "one sheet per module" workbook arrives arranged;
* skips sheets that do not look like test cases (a summary, a chart sheet) and says so.

No column is mandatory. Pure mapping: no database access, nothing is written.
"""

from __future__ import annotations

import re
from typing import Any

from app.core.errors import ValidationAppError
from app.core.import_columns import (
    COLUMNS_BY_KIND,
    TC_EXAMPLE_TITLE,
    build_header_index,
    match_header,
    normalise_header,
)
from app.core.import_steps import format_steps, parse_steps
from app.services import import_export_service as ies
from app.services.import_file_service import SheetData, read_workbook

KIND = "repository_case"
SKIP_FIELD = "__skip__"
EXTRA_FIELD = "__extra__"
SHEET_KEY = "__sheet"
EXTRAS_KEY = "__extras"
# Sheet names that say nothing about the module of their test cases.
_GENERIC_SHEETS = {
    "sheet",
    "data",
    "cases",
    "testcases",
    "testcase",
    "template",
    "main",
    "repositorytestcases",
    "export",
    "report",
}
_EXTRA_VALUE_MAX = 2000
# The fields that identify a test case; a row that has none of them, but has steps, continues
# the test case above it (one step per row).
_CASE_KEYS = ("display_id", "title", "description", "scenario_description")
_POSITION_KEYS = ("domain", "product", "sub_product", "module", "sub_module")


def _val(cells: dict[str, str], key: str) -> str:
    return (cells.get(key) or "").strip()


def _single_step(cells: dict[str, str]) -> bool:
    steps, problems = parse_steps(_val(cells, "steps"), require_expected=False)
    return not problems and len(steps) == 1


def _continues(prev: dict[str, str], cur: dict[str, str], has_id: bool) -> bool:
    """Is `cur` one more step of the test case of `prev`?"""
    if cur == prev:
        return False  # the same row twice is a duplicate, not a second step
    if any(
        _val(cur, k) and _val(prev, k) and _val(cur, k).lower() != _val(prev, k).lower()
        for k in _POSITION_KEYS
    ):
        return False
    cur_id, prev_id = _val(cur, "display_id"), _val(prev, "display_id")
    if cur_id:
        return bool(prev_id) and cur_id.lower() == prev_id.lower()
    if not any(_val(cur, k) for k in _CASE_KEYS):
        return bool(_val(cur, "steps"))
    if has_id:
        return False
    # No ids in the file: the same description repeated, each row with one step.
    same = all(_val(cur, k).lower() == _val(prev, k).lower() for k in _CASE_KEYS if _val(cur, k))
    return same and _single_step(cur) and _single_step(prev)


def _numbered(values: list[str]) -> str:
    distinct = list(dict.fromkeys(v for v in values if v))
    if len(distinct) <= 1:
        return distinct[0] if distinct else ""
    return "\n".join(f"{i}. {v}" for i, v in enumerate(distinct, start=1))


def _merge_group(group: list[dict[str, str]]) -> dict[str, str]:
    """The test case of several rows: the first value of every field, all the steps in order
    (a row's expected result and test data belong to its step when the step has none)."""
    base = dict(group[0])
    parts: list[tuple[str, str | None, str | None]] = []
    broken = False
    for cells in group:
        text = _val(cells, "steps")
        if not text:
            continue
        steps, problems = parse_steps(text, require_expected=False)
        if problems or not steps:
            broken = True
            break
        single = len(steps) == 1
        for step in steps:
            parts.append(
                (
                    step.action,
                    step.test_data or (_val(cells, "test_data") or None if single else None),
                    step.expected or (_val(cells, "expected_result") or None if single else None),
                )
            )
    if broken:
        base["steps"] = "\n".join(_val(c, "steps") for c in group if _val(c, "steps"))
    elif parts:
        base["steps"] = format_steps(parts)
    for key in {k for c in group for k in c} - {"steps", "expected_result", "test_data"}:
        if not _val(base, key):
            found = next((_val(c, key) for c in group if _val(c, key)), "")
            if found:
                base[key] = found
    for key in ("expected_result", "test_data"):
        merged = _numbered([_val(c, key) for c in group])
        if merged:
            base[key] = merged
    return base


def combine_rows(
    rows: list[tuple[int, dict[str, str]]], has_id: bool
) -> tuple[list[tuple[int, dict[str, str]]], int]:
    """Rows of one sheet -> test cases: consecutive rows of one test case become one. Returns
    the cases (numbered by their first row) and how many rows were folded into another."""
    out: list[tuple[int, dict[str, str]]] = []
    folded = 0
    group: list[dict[str, str]] = []
    first = 0
    for number, cells in rows:
        if group and _continues(group[-1], cells, has_id):
            group.append(cells)
            folded += 1
            continue
        if group:
            out.append((first, _merge_group(group) if len(group) > 1 else group[0]))
        group, first = [cells], number
    if group:
        out.append((first, _merge_group(group) if len(group) > 1 else group[0]))
    return out, folded


_SHEET_NAME_MAX = 120
_EXAMPLE_TITLE = TC_EXAMPLE_TITLE


def _generic_sheet(name: str) -> bool:
    norm = normalise_header(name)
    return norm in _GENERIC_SHEETS or re.fullmatch(r"(sheet|table|page)\d*", norm) is not None


def _extra_text(extras: list[tuple[str, str]]) -> str:
    lines = []
    for header, value in extras:
        one_line = " ".join(value.split())
        if len(one_line) > _EXTRA_VALUE_MAX:
            one_line = one_line[: _EXTRA_VALUE_MAX - 1] + "…"
        lines.append(f"- **{header}:** {one_line}")
    return "Additional information from the file:\n" + "\n".join(lines)


def _treatments(
    sheet: SheetData, resolve: Any, columns: dict[str, Any]
) -> list[dict[str, Any] | None]:
    """What happens to each column of a sheet: a field, the description, nothing."""
    out: list[dict[str, Any] | None] = []
    seen: dict[str, str] = {}
    for header in sheet.headers:
        label = header.strip()
        if not label:
            out.append(None)
            continue
        key, how = resolve(label)
        if key == SKIP_FIELD:
            out.append({"label": label, "treatment": "skipped", "field": None, "match": how})
        elif key is None or key == EXTRA_FIELD:
            out.append({"label": label, "treatment": "extra", "field": None, "match": how})
        elif key in seen:
            # A second column for a field already read: keep its values too.
            out.append(
                {
                    "label": label,
                    "treatment": "extra",
                    "field": None,
                    "match": how,
                    "repeats": seen[key],
                }
            )
        elif columns[key].readonly:
            seen[key] = label
            out.append({"label": label, "treatment": "ignored", "field": key, "match": how})
        else:
            seen[key] = label
            out.append({"label": label, "treatment": "field", "field": key, "match": how})
    return out


def map_file(
    filename: str | None, raw: bytes, overrides: dict[str, str] | None = None
) -> ies.MappedFile:
    index = build_header_index(KIND)
    columns = ies._columns(KIND)
    overrides = overrides or {}
    for target in overrides.values():
        if target not in columns and target not in (SKIP_FIELD, EXTRA_FIELD):
            raise ValidationAppError(f"'{target}' is not a column of this import")
    chosen = {normalise_header(h): k for h, k in overrides.items()}

    def resolve(label: str) -> tuple[str | None, str | None]:
        manual = chosen.get(normalise_header(label))
        if manual is not None:
            return manual, "manual"
        key, how = match_header(label, index)
        return key, how

    def score(cells: list[str]) -> int:
        keys = {k for c in cells if c.strip() and (k := resolve(c.strip())[0]) is not None}
        return len(keys - {EXTRA_FIELD})

    book = read_workbook(filename, raw, score)
    plans = [(s, _treatments(s, resolve, columns)) for s in book.sheets]
    recognised = [sum(1 for t in p if t and t["field"] is not None) for _, p in plans]
    # A sheet is read when it names at least two known fields, or a title or the steps; a file
    # with one sheet is always read (the user can match its columns by hand).
    used = {
        i
        for i, (_, plan) in enumerate(plans)
        if len(plans) == 1
        or recognised[i] >= 2
        or any(t and t["field"] in ("title", "steps") for t in plan)
    }
    sheet_infos: list[dict[str, Any]] = []
    warnings: list[str] = []
    mandatory = [c for c in COLUMNS_BY_KIND[KIND] if c.mandatory]
    for sheet_name, why in book.skipped:
        reason = {
            "hidden": "it is hidden",
            "instructions": "it is an instruction sheet",
            "empty": "it is empty",
        }.get(why, why)
        sheet_infos.append(
            {"name": sheet_name, "status": "skipped", "reason": reason, "rows": 0, "header_row": 0}
        )
    if not used:
        # Nothing looks like test cases: read the first sheet anyway, so the user can map it.
        used = {0}
        warnings.append(
            "No sheet has recognisable test case columns; the first one was read. "
            "Match its columns below."
        )

    def lacking(i: int, by_sheet_name: bool) -> list[str]:
        """The mandatory columns a sheet does not have (a sheet's name may stand for Module)."""
        here = {t["field"] for t in plans[i][1] if t and t["treatment"] == "field"}
        name = plans[i][0].name or ""
        if by_sheet_name and name and not _generic_sheet(name):
            here.add("module")
        return [c.header for c in mandatory if c.key not in here]

    # Sheets without the mandatory columns are left out when others have them; when none has
    # them the file is read anyway, so its columns can be matched by hand, and not imported.
    missing_columns: list[str] = []
    multi = len(used) > 1
    complete = {i for i in used if not lacking(i, multi)}
    if complete and complete != used:
        for i in sorted(used - complete):
            warnings.append(
                f"Sheet '{plans[i][0].name}' was not read: it lacks the mandatory column(s) "
                + ", ".join(lacking(i, multi))
                + "."
            )
        used = complete
        multi = len(used) > 1
    if not complete:
        first_used = min(used)
        missing_columns = lacking(first_used, multi)
    elif not multi:
        missing_columns = lacking(min(used), False)
    present: list[str] = []
    rows: list[tuple[int, dict[str, str]]] = []
    details: dict[str, dict[str, Any]] = {}
    mapping: list[tuple[str, str | None]] = []
    extras_seen: list[str] = []
    similar: list[str] = []
    example_skipped = False
    folded_total = cases_total = 0
    for i, (sheet, plan) in enumerate(plans):
        name = (sheet.name or "")[:_SHEET_NAME_MAX]
        if i not in used:
            sheet_infos.append(
                {
                    "name": name,
                    "status": "skipped",
                    "reason": (
                        "it lacks mandatory columns"
                        if recognised[i] >= 2
                        else "no test case columns were recognised"
                    ),
                    "rows": len(sheet.rows),
                    "header_row": sheet.header_row,
                }
            )
            continue
        if sheet.skipped_above:
            where = f"Sheet '{name}': the" if name else "The"
            warnings.append(
                f"{where} header row is row {sheet.header_row}; the {sheet.skipped_above} "
                f"row{'s' if sheet.skipped_above != 1 else ''} above it ignored."
            )
        fields_here = {t["field"] for t in plan if t and t["treatment"] == "field"}
        module_from_sheet = (
            multi and "module" not in fields_here and name != "" and not _generic_sheet(name)
        )
        if module_from_sheet:
            warnings.append(
                f"Sheet '{name}' has no Module column: its test cases go under the module "
                f"'{name}'."
            )
        for t in plan:
            if t is None:
                continue
            norm = normalise_header(t["label"])
            entry = details.get(norm)
            if entry is None:
                entry = {
                    "header": t["label"],
                    "field": t["field"],
                    "field_label": columns[t["field"]].header if t["field"] else None,
                    "match": t["match"],
                    "treatment": t["treatment"],
                    "sheets": [],
                }
                details[norm] = entry
                mapping.append((t["label"], t["field"]))
                if t["match"] == "similar" and t["field"]:
                    similar.append(f"'{t['label']}' as {entry['field_label']}")
                if t["treatment"] == "extra" and t["label"] not in extras_seen:
                    extras_seen.append(t["label"])
            if name and name not in entry["sheets"]:
                entry["sheets"].append(name)
            if t["treatment"] == "field" and t["field"] not in present:
                present.append(t["field"])
        if module_from_sheet and "module" not in present:
            present.append("module")
        count = 0
        sheet_rows: list[tuple[int, dict[str, str]]] = []
        for number, cells in sheet.rows:
            mapped: dict[str, str] = {}
            extras: list[tuple[str, str]] = []
            for position, t in enumerate(plan):
                if t is None or position >= len(cells):
                    continue
                value = cells[position]
                if not value.strip():
                    continue
                if t["treatment"] == "field":
                    mapped[t["field"]] = value
                elif t["treatment"] == "extra":
                    extras.append((t["label"], value))
            if mapped.get("title", "").strip() == _EXAMPLE_TITLE:
                example_skipped = True
                continue
            if not mapped and not extras:
                continue
            if module_from_sheet and not mapped.get("module"):
                mapped["module"] = name
            if extras:
                # Kept apart until the rows are combined, so they never make a step row look
                # like the start of a test case.
                mapped[EXTRAS_KEY] = _extra_text(extras)
            if multi and name:
                mapped[SHEET_KEY] = name
            sheet_rows.append((number, mapped))
        sheet_rows, folded = combine_rows(sheet_rows, "display_id" in fields_here)
        for _, cells in sheet_rows:
            text = cells.pop(EXTRAS_KEY, "")
            if text:
                cells["description"] = (
                    f"{cells['description'].rstrip()}\n\n{text}"
                    if cells.get("description", "").strip()
                    else text
                )
        if folded:
            folded_total += folded
            cases_total += len(sheet_rows)
        rows.extend(sheet_rows)
        count = len(sheet_rows)
        sheet_infos.append(
            {
                "name": name,
                "status": "used",
                "reason": None,
                "rows": count,
                "header_row": sheet.header_row,
                "recognised": recognised[i],
            }
        )
    if similar:
        warnings.append("Columns matched by a similar name: " + "; ".join(similar) + ".")
    if extras_seen:
        warnings.append(
            "Columns with no matching field were added to the Description: "
            + ", ".join(extras_seen)
            + "."
        )
    if folded_total:
        warnings.append(
            f"{folded_total + cases_total} rows were combined into {cases_total} test cases "
            "(a test case written over several rows, one step per row)."
        )
    if example_skipped:
        warnings.append("The example row of the template was skipped.")
    if not rows:
        raise ValidationAppError("The file has no data rows")
    ignored = [d["header"] for d in details.values() if d["treatment"] == "ignored"]
    unknown = [d["header"] for d in details.values() if d["treatment"] == "extra"]
    return ies.MappedFile(
        rows=rows,
        file_type=book.file_type,
        file_warnings=warnings,
        unknown_columns=unknown,
        ignored_columns=ignored,
        present_columns=present,
        mapping=mapping,
        mapping_details=list(details.values()),
        missing_columns=missing_columns,
        sheets=sorted(sheet_infos, key=lambda s: (s["status"] != "used", 0)),
    )
