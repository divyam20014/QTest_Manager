"""ADR-120: reading an uploaded import file (CSV or XLSX) into plain text cells.

Only values are read: formulas, macros and external links are refused, the file size,
the unzipped size, the row count and the column count are bounded, and nothing in the
file is ever executed or fetched. Header matching and validation live in
`import_export_service`; this module only turns bytes into ``(row number, cells)``.
"""

from __future__ import annotations

import csv
import io
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from app.core.config import get_settings
from app.core.errors import ValidationAppError

settings = get_settings()

_MAX_ZIP_ENTRIES = 500
# A part this large that also compresses better than 1:200 is a decompression bomb.
_BOMB_RATIO = 200
_BOMB_MIN_SIZE = 5 * 1024 * 1024
_INSTRUCTION_SHEETS = {"instructions", "allowed values"}
_FORMULA_STARTERS = ("=", "+", "-", "@", "\t", "\r")


@dataclass
class ParsedFile:
    headers: list[str]
    # (row number as in the file with the header row = its own number, cells)
    rows: list[tuple[int, list[str]]]
    file_type: str
    warnings: list[str] = field(default_factory=list)


def unguard(value: str) -> str:
    """The exports prefix a quote to text that starts with = + - @ (formula-injection
    guard); read it back as the original text so an export re-imports unchanged."""
    if len(value) > 1 and value[0] == "'" and value[1] in _FORMULA_STARTERS:
        return value[1:]
    return value


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else repr(value)
    return unguard(str(value))


def _trim(cells: list[str]) -> list[str]:
    end = len(cells)
    while end > 0 and not cells[end - 1].strip():
        end -= 1
    return cells[:end]


def _file_kind(filename: str | None, raw: bytes) -> str:
    """'xlsx' or 'csv' once the name and size are acceptable."""
    lower = (filename or "").strip().lower()
    if not raw:
        raise ValidationAppError("The file is empty")
    if len(raw) > settings.import_file_max_bytes:
        limit_mb = settings.import_file_max_bytes // (1024 * 1024)
        raise ValidationAppError(f"The file is larger than the {limit_mb} MB import limit")
    if lower.endswith(".xlsm") or lower.endswith(".xlsb") or lower.endswith(".xltm"):
        raise ValidationAppError(
            "Macro-enabled workbooks are not accepted. Save the file as .xlsx or .csv."
        )
    if lower.endswith(".xls"):
        raise ValidationAppError("Old .xls workbooks are not supported. Save as .xlsx or .csv.")
    if lower.endswith(".xlsx"):
        return "xlsx"
    if lower.endswith(".csv"):
        return "csv"
    raise ValidationAppError("The file must be a .xlsx or .csv file")


def read_upload(filename: str | None, raw: bytes) -> ParsedFile:
    if _file_kind(filename, raw) == "xlsx":
        return _read_xlsx(raw)
    return _read_csv(raw)


# --- any file, any sheet (repository import, ADR-171) -------------------------------------


@dataclass
class SheetData:
    """One data sheet of a workbook (or the whole CSV), its header row found by content."""

    name: str | None
    headers: list[str]
    rows: list[tuple[int, list[str]]]
    header_row: int
    # Rows with content above the header row (a title, a note): skipped.
    skipped_above: int = 0


@dataclass
class ParsedWorkbook:
    file_type: str
    sheets: list[SheetData]
    # (sheet name, why it was not read): hidden, instructions, empty
    skipped: list[tuple[str, str]] = field(default_factory=list)


HEADER_SEARCH_ROWS = 20


def _pick_header(
    rows: list[tuple[int, list[str]]], score: Callable[[list[str]], int] | None
) -> SheetData | None:
    """The header row is the one of the first rows whose cells name the most known fields (a
    title or note above it is skipped); with no known name at all, the first row."""
    if not rows:
        return None
    best = 0
    if score is not None:
        # A row below the first is a header only when it names at least two known fields: one
        # data value that happens to look like a column name must not move the header.
        top = max(score(rows[0][1]), 1)
        for index, (_, cells) in enumerate(rows[:HEADER_SEARCH_ROWS]):
            value = score(cells)
            if value > top and value >= 2:
                top, best = value, index
    number, headers = rows[best]
    return SheetData(None, headers, rows[best + 1 :], number, skipped_above=best)


def _csv_all_rows(raw: bytes) -> list[tuple[int, list[str]]]:
    if b"\x00" in raw[:8192]:
        raise ValidationAppError("The file is not a text CSV file")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValidationAppError("The CSV file must be UTF-8 encoded") from exc
    reader = csv.reader(io.StringIO(text), delimiter=_sniff_delimiter(text))
    out: list[tuple[int, list[str]]] = []
    try:
        for number, record in enumerate(reader, start=1):
            cells = _trim([unguard(c) for c in record])
            if not cells:
                continue
            if len(cells) > settings.import_max_columns:
                raise ValidationAppError(
                    f"Row {number} has more than {settings.import_max_columns} columns"
                )
            out.append((number, cells))
            if len(out) > settings.import_max_rows + 1:
                raise ValidationAppError(
                    f"The file has more than {settings.import_max_rows:,} rows; "
                    "split it into smaller files"
                )
    except csv.Error as exc:
        raise ValidationAppError(f"The CSV file could not be read: {exc}") from exc
    return out


def read_workbook(
    filename: str | None, raw: bytes, score: Callable[[list[str]], int] | None = None
) -> ParsedWorkbook:
    """Every visible data sheet of a workbook (instruction sheets and hidden sheets are
    skipped and reported), or the one sheet of a CSV. `score(cells)` says how many known
    fields a row names; it finds the header row of each sheet."""
    kind = _file_kind(filename, raw)
    if kind == "csv":
        sheet = _pick_header(_csv_all_rows(raw), score)
        if sheet is None:
            raise ValidationAppError("The file has no header row")
        return ParsedWorkbook("csv", [sheet])
    return _read_xlsx_sheets(raw, score)


def _merged_fill(sheet: Any, row_limit: int) -> dict[tuple[int, int], str]:
    """Cells covered by a merged range that spans rows -> the value of its top-left cell, so
    a Module or Test Case ID merged over several rows is the value of each of them. Ranges
    that only span columns (a banner) are left alone."""
    out: dict[tuple[int, int], str] = {}
    for merged in sheet.merged_cells.ranges:
        if merged.max_row <= merged.min_row or merged.min_row > row_limit:
            continue
        origin = sheet.cell(merged.min_row, merged.min_col)
        if getattr(origin, "data_type", None) == "f":
            continue
        value = _text(origin.value)
        if not value:
            continue
        for row in range(merged.min_row, min(merged.max_row, row_limit) + 1):
            for column in range(merged.min_col, merged.max_col + 1):
                out[(row, column)] = value
    return out


def _read_xlsx_sheets(raw: bytes, score: Callable[[list[str]], int] | None) -> ParsedWorkbook:
    from openpyxl import load_workbook

    _check_zip(raw)
    try:
        # Not read-only: the merged ranges are needed to fill a merged value down its rows.
        workbook = load_workbook(io.BytesIO(raw), data_only=False, keep_links=False)
    except Exception as exc:  # noqa: BLE001 -- any parser failure is "not a readable workbook"
        raise ValidationAppError("The workbook could not be read") from exc
    try:
        sheets: list[SheetData] = []
        skipped: list[tuple[str, str]] = []
        formulas: list[str] = []
        total_rows = 0
        max_rows = settings.import_max_rows
        for candidate in workbook.worksheets:
            title = candidate.title.strip()
            if getattr(candidate, "sheet_state", "visible") != "visible":
                skipped.append((title, "hidden"))
                continue
            if title.lower() in _INSTRUCTION_SHEETS:
                skipped.append((title, "instructions"))
                continue
            rows: list[tuple[int, list[str]]] = []
            if (candidate.max_row or 0) > max_rows * 3 + 100:
                raise ValidationAppError(f"The sheet '{title}' is too large")
            filled = _merged_fill(candidate, max_rows * 3 + 100)
            max_col = settings.import_max_columns + 1
            for number, row in enumerate(candidate.iter_rows(max_col=max_col), start=1):
                cells: list[str] = []
                for column, cell in enumerate(row, start=1):
                    if getattr(cell, "data_type", None) == "f":
                        formulas.append(f"{title}!{getattr(cell, 'coordinate', '?')}")
                        cells.append("")
                    elif (number, column) in filled:
                        cells.append(filled[(number, column)])
                    else:
                        cells.append(_text(getattr(cell, "value", None)))
                cells = _trim(cells)
                if len(cells) > settings.import_max_columns:
                    raise ValidationAppError(
                        f"The sheet '{title}' has more than {settings.import_max_columns} columns"
                    )
                if not cells:
                    continue
                rows.append((number, cells))
                total_rows += 1
                if total_rows > max_rows + len(workbook.worksheets):
                    raise ValidationAppError(
                        f"The workbook has more than {max_rows:,} rows in all; "
                        "split it into smaller files"
                    )
            sheet = _pick_header(rows, score)
            if sheet is None:
                skipped.append((title, "empty"))
                continue
            sheet.name = title
            sheets.append(sheet)
        if formulas:
            shown = ", ".join(formulas[:5])
            raise ValidationAppError(
                f"The workbook contains formulas ({shown}); formulas are not accepted. "
                "Paste the values instead."
            )
        if not sheets:
            raise ValidationAppError("The workbook has no data sheet")
        return ParsedWorkbook("xlsx", sheets, skipped)
    finally:
        workbook.close()


# --- CSV ---------------------------------------------------------------------------------


def _sniff_delimiter(sample: str) -> str:
    """Comma, semicolon or tab only (anything else is read as comma)."""
    first_line = sample.split("\n", 1)[0]
    try:
        return csv.Sniffer().sniff(sample[:4096], delimiters=",;\t").delimiter
    except csv.Error:
        counts = {d: first_line.count(d) for d in (",", ";", "\t")}
        best = max(counts, key=lambda d: counts[d])
        return best if counts[best] else ","


def _read_csv(raw: bytes) -> ParsedFile:
    if b"\x00" in raw[:8192]:
        raise ValidationAppError("The file is not a text CSV file")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValidationAppError("The CSV file must be UTF-8 encoded") from exc
    delimiter = _sniff_delimiter(text)
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    rows: list[tuple[int, list[str]]] = []
    headers: list[str] | None = None
    max_rows = settings.import_max_rows
    try:
        for number, record in enumerate(reader, start=1):
            cells = _trim([unguard(c) for c in record])
            if headers is None:
                if not cells:
                    continue
                headers = cells
                if len(headers) > settings.import_max_columns:
                    raise ValidationAppError(
                        f"The file has {len(headers)} columns; at most "
                        f"{settings.import_max_columns} are allowed"
                    )
                continue
            if not cells:
                continue
            if len(cells) > settings.import_max_columns:
                raise ValidationAppError(
                    f"Row {number} has more than {settings.import_max_columns} columns"
                )
            rows.append((number, cells))
            if len(rows) > max_rows:
                raise ValidationAppError(
                    f"The file has more than {max_rows:,} rows; split it into smaller files"
                )
    except csv.Error as exc:
        raise ValidationAppError(f"The CSV file could not be read: {exc}") from exc
    if headers is None:
        raise ValidationAppError("The file has no header row")
    return ParsedFile(headers=headers, rows=rows, file_type="csv")


# --- XLSX --------------------------------------------------------------------------------


def _check_zip(raw: bytes) -> None:
    try:
        archive = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile as exc:
        raise ValidationAppError(
            "The file is not a valid .xlsx workbook (or it is password protected)"
        ) from exc
    with archive:
        infos = archive.infolist()
        if len(infos) > _MAX_ZIP_ENTRIES:
            raise ValidationAppError("The workbook has too many parts to be a plain spreadsheet")
        total = 0
        names = set()
        for info in infos:
            total += info.file_size
            lowered = info.filename.lower()
            names.add(lowered)
            if lowered.endswith("vbaproject.bin") or lowered.startswith("xl/macrosheets/"):
                raise ValidationAppError("The workbook contains macros, which are not accepted")
            if lowered.startswith("xl/externallinks/"):
                raise ValidationAppError(
                    "The workbook links to other files, which is not accepted; "
                    "paste the values into a new workbook"
                )
            if (
                info.file_size > _BOMB_MIN_SIZE
                and info.compress_size > 0
                and info.file_size / info.compress_size > _BOMB_RATIO
            ):
                raise ValidationAppError(
                    "The workbook is not a plain spreadsheet (compression bomb)"
                )
            if lowered.startswith(("/", "../")) or ".." in lowered.split("/"):
                raise ValidationAppError("The workbook has an invalid structure")
        if total > settings.import_zip_max_uncompressed_bytes:
            raise ValidationAppError("The workbook expands to more than the allowed size")
        if "xl/workbook.xml" not in names:
            raise ValidationAppError("The file is not a valid .xlsx workbook")
        try:
            content_types = archive.read("[Content_Types].xml").decode("utf-8", "ignore")
        except KeyError as exc:
            raise ValidationAppError("The file is not a valid .xlsx workbook") from exc
        if "macroEnabled" in content_types:
            raise ValidationAppError("The workbook is macro-enabled, which is not accepted")


def _read_xlsx(raw: bytes) -> ParsedFile:
    from openpyxl import load_workbook

    _check_zip(raw)
    try:
        workbook = load_workbook(io.BytesIO(raw), read_only=True, data_only=False, keep_links=False)
    except Exception as exc:  # noqa: BLE001 -- any parser failure is "not a readable workbook"
        raise ValidationAppError("The workbook could not be read") from exc
    try:
        sheet = None
        for candidate in workbook.worksheets:
            if getattr(candidate, "sheet_state", "visible") != "visible":
                continue
            if candidate.title.strip().lower() in _INSTRUCTION_SHEETS:
                continue
            sheet = candidate
            break
        if sheet is None:
            raise ValidationAppError("The workbook has no data sheet")
        headers: list[str] | None = None
        rows: list[tuple[int, list[str]]] = []
        formulas: list[str] = []
        max_rows = settings.import_max_rows
        iterated = 0
        for number, row in enumerate(sheet.iter_rows(), start=1):
            iterated += 1
            if iterated > max_rows * 3 + 100:
                raise ValidationAppError("The sheet is too large")
            cells: list[str] = []
            for cell in row:
                if getattr(cell, "data_type", None) == "f":
                    formulas.append(str(getattr(cell, "coordinate", "?")))
                    cells.append("")
                else:
                    cells.append(_text(getattr(cell, "value", None)))
            cells = _trim(cells)
            if len(cells) > settings.import_max_columns:
                raise ValidationAppError(
                    f"The sheet has more than {settings.import_max_columns} columns"
                )
            if headers is None:
                if not cells:
                    continue
                headers = cells
                continue
            if not cells:
                continue
            rows.append((number, cells))
            if len(rows) > max_rows:
                raise ValidationAppError(
                    f"The sheet has more than {max_rows:,} rows; split it into smaller files"
                )
        if formulas:
            shown = ", ".join(formulas[:5])
            raise ValidationAppError(
                f"The workbook contains formulas ({shown}); formulas are not accepted. "
                "Paste the values instead."
            )
        if headers is None:
            raise ValidationAppError("The sheet has no header row")
        return ParsedFile(headers=headers, rows=rows, file_type="xlsx")
    finally:
        workbook.close()
