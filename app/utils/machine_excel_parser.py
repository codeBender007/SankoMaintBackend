from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
import io
import math
import re
from typing import Any, Literal, Optional

import openpyxl
try:
    import xlrd
except ImportError:
    xlrd = None

# Self-contained cleaners; no dependency on the application's Pydantic schema.
def clean_optional_str(value, max_length=None):
    if value is None:
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = str(value).strip()
    if not text or text.lower() in _EMPTY_VALUE_TOKENS:
        return None
    if max_length is not None and len(text) > max_length:
        raise ValueError(f"Value exceeds maximum length {max_length}: {text!r}")
    return text

clean_nullable_field = clean_optional_str
clean_machine_sr_no = clean_optional_str
clean_serial_no = clean_optional_str


_HEADER_ALIASES: dict[str, set[str]] = {
    "Sno": {"sno", "sr", "srno", "no", "itemno"},
    "MachineName": {
        "machinename",
        "equipmentname",
        "name",
        "machinedescription",
        "description",
    },
    "Category": {"category", "cat"},
    "MachineSrNo": {
        "machinesrno",
        "machinesr",
        "machinesrnumber",
        "machineno",
        "mcsrno",
        "mcsr",
        "mcsno",
        "mcno",
        "serialref",
    },
    "Model": {"model", "modelno", "modelname"},
    "Make": {"make", "manufacturer", "brand"},
    "Type": {"type", "machinetype", "drivetype"},
    "SerialNo": {"serialno", "serialnumber", "slno", "machineserialno"},
    "YearOfManu": {
        "yearofmanu",
        "yearofmanufacture",
        "yearofmanufacturing",
        "yearofmfg",
        "yearofmfgdate",
        "mfgyear",
        "mfgdate",
        "year",
        "yom",
    },
    "InstallDate": {
        "installationdate",
        "installdate",
        "instdate",
        "dateofinstallation",
        "dateofinst",
        "commissioneddate",
    },
    "MaxConnect": {
        "maxconnectedload",
        "maxconnectedloadkw",
        "maxconnectedloadkva",
        "maximumconnectedload",
        "maximumconnectedloadkw",
        "maxconnect",
        "maxload",
        "maxloadkw",
        "maxloadkva",
        "connectedload",
        "connectedloadkw",
        "connectedloadkva",
        "load",
        "loadkw",
        "powerkw",
    },
    "ApproxCostInr": {
        "approxcostinrincr",
        "approxcostinr",
        "approxcostinrs",
        "approxcostrs",
        "approxcostinlakh",
        "approxcostinlakhs",
        "approxcost",
        "approximatecost",
        "costinr",
        "cost",
        "approxprice",
    },
}

_DOC_METADATA_PATTERNS = (
    re.compile(r"^master\s+list\b", re.IGNORECASE),
    re.compile(r"^document\s*no\.?\b", re.IGNORECASE),
    re.compile(r"^doc\.?\s*no\.?\b", re.IGNORECASE),
    re.compile(r"^rev\.?\s*no\.?\b", re.IGNORECASE),
    re.compile(r"^rev\.?\s*date\b", re.IGNORECASE),
    re.compile(r"^format\s*no\.?\b", re.IGNORECASE),
    re.compile(r"^effective\s*date\b", re.IGNORECASE),
)

_HARD_FOOTER_MARKERS = (
    "category define",
    "revision history",
    "prepared by",
    "checked by",
    "approved by",
)

_SKIP_SUMMARY_MARKERS = (
    "total load",
    "maximum recorded load",
    "grand total",
    "sub total",
    "subtotal",
)

_MAIN_SECTION_RE = re.compile(r"\(+\s*main\s*\)*", re.IGNORECASE)
_AUX_SECTION_RE = re.compile(r"\(+\s*auxiliary\b", re.IGNORECASE)

_MAIN_CLEAN_RE = re.compile(r"\s*(?:\(\s*)+main\b.*$", re.IGNORECASE)
_AUX_CLEAN_RE = re.compile(r"\s*(?:\(\s*)+auxiliary\b.*$", re.IGNORECASE)

_EMPTY_VALUE_TOKENS = {
    "n/a",
    "na",
    "nil",
    "none",
    "nan",
    "null",
    "#n/a",
    "#na",
    "#value!",
    "#ref!",
    "#name?",
    "#div/0!",
    "#num!",
    "-",
    "--",
    "—",
}


_KNOWN_MAIN_SECTION_PATTERNS = (
    re.compile(r"\binjection\s+mould(?:ing)?\b", re.IGNORECASE),
    re.compile(r"\binjection\s+mold(?:ing)?\b", re.IGNORECASE),
    re.compile(r"^\s*utilit(?:y|ies)\b", re.IGNORECASE),
    re.compile(r"^\s*a(?:ss|se)embl(?:y|ies)\b", re.IGNORECASE),
)

_KNOWN_AUXILIARY_SECTION_PATTERNS = (
    re.compile(r"\btwin\s+loader\b", re.IGNORECASE),
    re.compile(r"\b(?:auto|hopper|vacuum)?\s*loader\b", re.IGNORECASE),
    re.compile(r"\b(?:hot\s+air|hopper(?:\s+air)?|dehumidifying)?\s*dryer\b", re.IGNORECASE),
    re.compile(r"\bmou?ld\s+tempera(?:tu|u)re\s+controller\b", re.IGNORECASE),
    re.compile(r"^\s*mtc\b", re.IGNORECASE),
    re.compile(r"\brobot\b", re.IGNORECASE),
    re.compile(r"\bgrinder\b", re.IGNORECASE),
    re.compile(r"\bgranulator\b", re.IGNORECASE),
    re.compile(r"\bcrusher\b", re.IGNORECASE),
    re.compile(r"\bdehumidifier\b", re.IGNORECASE),
    re.compile(r"\bconveyor\b", re.IGNORECASE),
)


def is_known_main_section(section_label: Optional[str]) -> bool:
    """Return True if the section title represents a top-level main machine category."""
    if not section_label:
        return False
    return any(p.search(section_label) for p in _KNOWN_MAIN_SECTION_PATTERNS)


def is_known_auxiliary_section(section_label: Optional[str]) -> bool:
    """Return True if the section title represents a known auxiliary / sub-machine category."""
    if not section_label:
        return False
    if is_known_main_section(section_label):
        return False
    return any(p.search(section_label) for p in _KNOWN_AUXILIARY_SECTION_PATTERNS)


def is_no_auxiliary_category(main_machine: Optional[str]) -> bool:
    """Return True for main categories (Utility/Utilities, Assembly) that have no sub-machines."""
    if not main_machine:
        return False
    norm = re.sub(r"\s+", " ", main_machine).strip().lower()
    return (
        norm in {"utility", "utilities", "assembly", "aseembly"}
        or norm.startswith(("utilit", "assembl", "aseembl"))
    )

_DATE_FORMATS = (
    "%d.%m.%Y",
    "%d.%m.%Y %H:%M:%S",
    "%d-%m-%Y",
    "%d/%m/%Y",
    "%Y-%m-%d",
    "%Y-%m-%d %H:%M:%S",
    "%Y/%m/%d",
    "%d.%m.%y",
    "%d-%m-%y",
    "%d/%m/%y",
    "%d %b %Y",
    "%d-%b-%Y",
    "%d %B %Y",
    "%b %d, %Y",
)

_EXCEL_EPOCH = date(1899, 12, 30)


@dataclass
class ParsedMachineRow:
    row_number: int
    row_type: Literal["MAIN", "SUB"]
    main_block_index: int
    MainMachine: str
    SubCategory: Optional[str]
    Sno: Optional[int]
    MachineName: str
    Category: Optional[str]
    MachineSrNo: Optional[str]
    Model: Optional[str]
    Make: Optional[str]
    Type: Optional[str]
    SerialNo: Optional[str]
    YearOfManu: Optional[int]
    InstallDate: Optional[date]
    MaxConnect: Optional[str]
    ApproxCostInr: Optional[Decimal]


@dataclass
class RowParseIssue:
    row_number: int
    row_type: Optional[str]
    main_machine: Optional[str]
    sub_category: Optional[str]
    machine_name: Optional[str]
    machine_sr_no: Optional[str]
    serial_no: Optional[str]
    reason: str


@dataclass
class ExcelParseResult:
    sheet_name: str
    rows: list[ParsedMachineRow] = field(default_factory=list)
    detected_main_machines: list[str] = field(default_factory=list)
    detected_sub_categories: list[str] = field(default_factory=list)
    warnings: list[RowParseIssue] = field(default_factory=list)
    errors: list[RowParseIssue] = field(default_factory=list)

    @property
    def main_rows(self) -> list[ParsedMachineRow]:
        return [row for row in self.rows if row.row_type == "MAIN"]

    @property
    def sub_rows(self) -> list[ParsedMachineRow]:
        return [row for row in self.rows if row.row_type == "SUB"]


def _normalize_header(raw_value: Any) -> str:
    text = clean_optional_str(raw_value)
    if not text:
        return ""
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _resolve_header_field(raw_value: Any) -> Optional[str]:
    norm = _normalize_header(raw_value)
    if not norm:
        return None
    for field_name, aliases in _HEADER_ALIASES.items():
        if norm in aliases:
            return field_name
    return None


def _is_header_row(row_values: list[Any]) -> dict[int, str]:
    mapped: dict[int, str] = {}
    seen_fields: set[str] = set()
    for col_idx, cell_val in enumerate(row_values):
        field_name = _resolve_header_field(cell_val)
        if field_name and field_name not in seen_fields:
            mapped[col_idx] = field_name
            seen_fields.add(field_name)
    if "MachineName" in seen_fields and len(mapped) >= 3:
        return mapped
    return {}


def _is_document_metadata_row(non_empty_texts: list[str]) -> bool:
    if not non_empty_texts:
        return False
    for text in non_empty_texts:
        if any(pattern.search(text) for pattern in _DOC_METADATA_PATTERNS):
            return True
    return False


def _is_hard_footer_row(non_empty_texts: list[str]) -> bool:
    joined = " ".join(t.lower() for t in non_empty_texts)
    return any(marker in joined for marker in _HARD_FOOTER_MARKERS)


def _is_skip_summary_row(non_empty_texts: list[str]) -> bool:
    joined = " ".join(t.lower() for t in non_empty_texts)
    return any(marker in joined for marker in _SKIP_SUMMARY_MARKERS)


def _clean_main_section_name(raw_label: str) -> Optional[str]:
    stripped = _MAIN_CLEAN_RE.sub("", raw_label).strip(" (-:\t")
    cleaned = clean_optional_str(stripped, max_length=300)
    if not cleaned:
        return None
    cleaned = re.sub(r"\bASEEMBLY\b", "ASSEMBLY", cleaned, flags=re.IGNORECASE)
    return clean_optional_str(cleaned, max_length=300)


def _clean_sub_category_name(raw_label: str) -> Optional[str]:
    stripped = _AUX_CLEAN_RE.sub("", raw_label).strip(" (-:\t")
    cleaned = clean_optional_str(stripped, max_length=300)
    if not cleaned:
        return None
    cleaned = re.sub(r"\bTEMPERAURE\b", "TEMPERATURE", cleaned, flags=re.IGNORECASE)
    return clean_optional_str(cleaned, max_length=300)


def _parse_sno(value: Any) -> Optional[int]:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return None
        return int(value) if value.is_integer() else None
    text = clean_optional_str(value)
    if not text:
        return None
    try:
        num = float(text)
        return int(num) if num.is_integer() else None
    except ValueError:
        return None


def _parse_year(value: Any) -> tuple[Optional[int], Optional[str]]:
    if value is None or isinstance(value, bool):
        return None, None
    if isinstance(value, (datetime, date)):
        yr = value.year
        return (
            (yr, None)
            if 1900 <= yr <= 2100
            else (None, f"Year '{yr}' out of valid range; stored as NULL.")
        )
    if isinstance(value, (int, float)):
        if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
            return None, None
        num = int(value)
        if num == 0:
            return None, None
        if 1900 <= num <= 2100:
            return num, None
        # Handle Excel serial date numbers stored in a year cell (e.g., Jun-17 -> 42887)
        if 15000 <= num <= 75000:
            converted = _EXCEL_EPOCH + timedelta(days=num)
            if 1900 <= converted.year <= 2100:
                return converted.year, None
        return None, f"Unparseable YearOfManu '{value}'; stored as NULL."

    text = clean_optional_str(value)
    if not text:
        return None, None
    cleaned = text.rstrip("*").strip()
    if cleaned == "0" or cleaned.lower() in _EMPTY_VALUE_TOKENS:
        return None, None

    if re.fullmatch(r"\d{4}", cleaned):
        yr = int(cleaned)
        return (
            (yr, None)
            if 1900 <= yr <= 2100
            else (None, f"Year '{cleaned}' out of range; stored as NULL.")
        )

    # Handle ranges like "2017-18" or "2012/13"
    range_match = re.fullmatch(r"(\d{4})\s*[-/]\s*\d{2,4}", cleaned)
    if range_match:
        yr = int(range_match.group(1))
        if 1900 <= yr <= 2100:
            return yr, None

    # Handle "Jun-17", "June 2017"
    mmm_yy_match = re.fullmatch(r"[A-Za-z]{3,9}[-/ ](\d{2}|\d{4})", cleaned)
    if mmm_yy_match:
        raw_yr = mmm_yy_match.group(1)
        yr = int(raw_yr) if len(raw_yr) == 4 else 2000 + int(raw_yr)
        if 1900 <= yr <= 2100:
            return yr, None

    # Fallback: extract 4-digit year from strings like "2017-06-01 00:00:00"
    any_year = re.search(r"(?<!\d)(19\d{2}|20\d{2})(?!\d)", cleaned)
    if any_year:
        return int(any_year.group(1)), None

    return None, f"Unparseable YearOfManu '{cleaned}'; stored as NULL."


def _parse_install_date(value: Any) -> tuple[Optional[date], Optional[str]]:
    if value is None or isinstance(value, bool):
        return None, None
    if isinstance(value, datetime):
        return value.date(), None
    if isinstance(value, date):
        return value, None
    if isinstance(value, (int, float)):
        if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
            return None, None
        num = int(value)
        if num == 0:
            return None, None
        if 1000 <= num <= 100000:
            return _EXCEL_EPOCH + timedelta(days=num), None
        return None, f"Unparseable InstallDate serial '{value}'; stored as NULL."

    text = clean_optional_str(value)
    if not text:
        return None, None
    cleaned = text.rstrip("*").strip()
    if cleaned == "0" or cleaned.lower() in _EMPTY_VALUE_TOKENS:
        return None, None

    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(cleaned, fmt).date(), None
        except ValueError:
            continue

    return None, f"Unparseable InstallDate '{cleaned}'; stored as NULL."


def _parse_approx_cost(value: Any) -> tuple[Optional[Decimal], Optional[str]]:
    if value is None or isinstance(value, bool):
        return None, None
    if isinstance(value, Decimal):
        if value.is_nan() or value.is_infinite():
            return None, None
        return value.quantize(Decimal("0.01")), None
    if isinstance(value, (int, float)):
        if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
            return None, None
        try:
            dec = Decimal(str(value))
            if dec < 0:
                return None, f"Negative ApproxCostInr '{value}'; stored as NULL."
            return dec.quantize(Decimal("0.01")), None
        except InvalidOperation:
            return None, f"Invalid ApproxCostInr '{value}'; stored as NULL."

    text = clean_optional_str(value)
    if not text:
        return None, None
    stripped = re.sub(r"(?i)(inr|rs\.?|cr\.?|₹|,|\s)", "", text)
    if not stripped or stripped.lower() in _EMPTY_VALUE_TOKENS:
        return None, None
    try:
        dec = Decimal(stripped)
        if dec < 0:
            return None, f"Negative ApproxCostInr '{text}'; stored as NULL."
        return dec.quantize(Decimal("0.01")), None
    except InvalidOperation:
        return None, f"Invalid ApproxCostInr '{text}'; stored as NULL."


def _score_sheet_rows(sheet_title: str, rows_iter: Any, is_active: bool) -> tuple[int, int, int, int]:
    """Score a candidate sheet for (Main)/(Auxiliary section markers."""
    main_hits = 0
    aux_hits = 0
    for row_vals in rows_iter:
        for cell_val in row_vals:
            if not isinstance(cell_val, str):
                continue
            if _AUX_SECTION_RE.search(cell_val):
                aux_hits += 1
            elif _MAIN_SECTION_RE.search(cell_val):
                main_hits += 1

    has_both = 1 if (main_hits > 0 and aux_hits > 0) else 0
    total_hits = main_hits + aux_hits
    is_revised = 1 if "revised" in sheet_title.lower() else 0
    active_bonus = 1 if is_active else 0
    return (has_both, total_hits, is_revised, active_bonus)


def get_excel_sheet_names(file_bytes: bytes, filename: str) -> list[str]:
    lower_name = (filename or "").lower()
    if lower_name.endswith(".xls") and not lower_name.endswith(".xlsx"):
        if xlrd is None:
            return []
        wb = xlrd.open_workbook(file_contents=file_bytes)
        return list(wb.sheet_names())
    wb = openpyxl.load_workbook(io.BytesIO(file_bytes), read_only=True, data_only=True)
    try:
        return list(wb.sheetnames)
    finally:
        wb.close()


def _read_excel_matrix(
    file_bytes: bytes,
    filename: str,
    requested_sheet: Optional[str] = None,
) -> tuple[str, list[tuple[int, list[Any]]], set[int], Optional[str]]:
    """Return (sheet_name, [(excel_row_num, row_values), ...], horizontal_merged_rows, redirect_note)."""
    lower_name = (filename or "").lower()
    merged_rows: set[int] = set()
    redirect_note: Optional[str] = None

    if lower_name.endswith(".xls") and not lower_name.endswith(".xlsx"):
        if xlrd is None:
            raise ValueError("Install xlrd to import .xls files.")
        wb = xlrd.open_workbook(file_contents=file_bytes, formatting_info=True)
        if wb.nsheets == 0:
            raise ValueError("The uploaded Excel workbook contains no sheets.")

        def _select_best_xls(candidates):
            best_sheet = candidates[0]
            best_score = (-1, -1, -1, -1)
            for idx, candidate in enumerate(candidates):
                row_gen = (
                    [candidate.cell_value(r, c) for c in range(candidate.ncols)]
                    for r in range(candidate.nrows)
                )
                score = _score_sheet_rows(candidate.name, row_gen, is_active=(idx == 0))
                if score > best_score:
                    best_score = score
                    best_sheet = candidate
            return best_sheet

        visible_sheets = [
            wb.sheet_by_index(i)
            for i in range(wb.nsheets)
            if wb.sheet_by_index(i).visibility == 0
        ]

        if requested_sheet:
            sheet_names = wb.sheet_names()
            matched_name = next(
                (n for n in sheet_names if n == requested_sheet),
                next(
                    (n for n in sheet_names if n.strip().lower() == requested_sheet.strip().lower()),
                    None,
                ),
            )
            if matched_name is None:
                raise ValueError(f"Sheet '{requested_sheet}' not found in workbook.")
            sheet = wb.sheet_by_name(matched_name)
            if sheet.visibility != 0 and visible_sheets:
                best_visible = _select_best_xls(visible_sheets)
                redirect_note = (
                    f"Requested sheet '{sheet.name}' is hidden; "
                    f"automatically parsed visible sheet '{best_visible.name}' instead."
                )
                sheet = best_visible
        else:
            candidates = visible_sheets if visible_sheets else [wb.sheet_by_index(i) for i in range(wb.nsheets)]
            sheet = _select_best_xls(candidates)

        for rlo, rhi, clo, chi in getattr(sheet, "merged_cells", []):
            if (chi - clo) >= 2:
                for r in range(rlo, rhi):
                    merged_rows.add(r + 1)

        rows: list[tuple[int, list[Any]]] = []
        for r_idx in range(sheet.nrows):
            row_vals: list[Any] = []
            for c_idx in range(sheet.ncols):
                cell = sheet.cell(r_idx, c_idx)
                if cell.ctype == xlrd.XL_CELL_EMPTY or cell.ctype == xlrd.XL_CELL_BLANK:
                    row_vals.append(None)
                elif cell.ctype == xlrd.XL_CELL_DATE:
                    try:
                        row_vals.append(xlrd.xldate_as_datetime(cell.value, wb.datemode))
                    except Exception:
                        row_vals.append(cell.value)
                else:
                    row_vals.append(cell.value)
            rows.append((r_idx + 1, row_vals))
        return sheet.name, rows, merged_rows, redirect_note

    wb = openpyxl.load_workbook(io.BytesIO(file_bytes), data_only=True)
    if not wb.sheetnames:
        raise ValueError("The uploaded Excel workbook contains no sheets.")

    active_title = wb.active.title if wb.active is not None else None
    visible_sheets = [wb[name] for name in wb.sheetnames if wb[name].sheet_state == "visible"]

    def _select_best_xlsx(candidates):
        best_ws = candidates[0]
        best_score = (-1, -1, -1, -1)
        for candidate in candidates:
            score = _score_sheet_rows(
                candidate.title,
                candidate.iter_rows(values_only=True),
                is_active=(candidate.title == active_title),
            )
            if score > best_score:
                best_score = score
                best_ws = candidate
        return best_ws

    if requested_sheet:
        matched_name = next(
            (n for n in wb.sheetnames if n == requested_sheet),
            next(
                (n for n in wb.sheetnames if n.strip().lower() == requested_sheet.strip().lower()),
                None,
            ),
        )
        if matched_name is None:
            raise ValueError(f"Sheet '{requested_sheet}' not found in workbook.")
        ws = wb[matched_name]
        if ws.sheet_state != "visible" and visible_sheets:
            best_visible = _select_best_xlsx(visible_sheets)
            redirect_note = (
                f"Requested sheet '{ws.title}' is hidden ({ws.sheet_state}); "
                f"automatically parsed visible sheet '{best_visible.title}' instead."
            )
            ws = best_visible
    else:
        candidates = visible_sheets if visible_sheets else [wb[name] for name in wb.sheetnames]
        ws = _select_best_xlsx(candidates)

    for merged_range in ws.merged_cells.ranges:
        if (merged_range.max_col - merged_range.min_col) >= 1:
            for r in range(merged_range.min_row, merged_range.max_row + 1):
                merged_rows.add(r)

    rows = []
    for r_idx, row_tuple in enumerate(ws.iter_rows(values_only=True), start=1):
        rows.append((r_idx, list(row_tuple)))
    return ws.title, rows, merged_rows, redirect_note


def _next_non_empty_row(
    rows: list[tuple[int, list[Any]]],
    start_index: int,
) -> Optional[list[Any]]:
    for idx in range(start_index + 1, len(rows)):
        _, candidate = rows[idx]
        if any(clean_optional_str(c) is not None for c in candidate):
            return candidate
    return None


def _detect_section_header(
    non_empty_pairs: list[tuple[int, str]],
    distinct_texts: list[str],
    excel_row_num: int,
    merged_rows: set[int],
    followed_by_header: bool,
) -> Optional[tuple[Literal["MAIN", "SUB"], str]]:
    """
    Detect whether a row is a (Main) or (Auxiliary section header.
    Returns ('MAIN', cleaned_main_name) or ('SUB', cleaned_sub_category), or None.
    """
    is_merged_banner = excel_row_num in merged_rows

    # Check explicit (Auxiliary / (Main) markers on banner-like rows
    if len(distinct_texts) == 1 or (
        len(distinct_texts) <= 2 and (is_merged_banner or followed_by_header or non_empty_pairs[0][0] <= 1)
    ):
        for text in distinct_texts:
            if _AUX_SECTION_RE.search(text):
                cleaned_sub = _clean_sub_category_name(text)
                if cleaned_sub:
                    return ("SUB", cleaned_sub)
            if _MAIN_SECTION_RE.search(text):
                cleaned_main = _clean_main_section_name(text)
                if cleaned_main:
                    return ("MAIN", cleaned_main)

    # Fallback for sheets without explicit (Main)/(Auxiliary tags (e.g. 'MOULDING' tab)
    if len(distinct_texts) == 1:
        candidate_label = distinct_texts[0]
        if re.search(r"[A-Za-z]", candidate_label):
            if is_known_main_section(candidate_label) and (followed_by_header or is_merged_banner or non_empty_pairs[0][0] <= 1):
                cleaned_main = _clean_main_section_name(candidate_label)
                if cleaned_main:
                    return ("MAIN", cleaned_main)

            if is_known_auxiliary_section(candidate_label) and (followed_by_header or is_merged_banner or non_empty_pairs[0][0] <= 1):
                cleaned_sub = _clean_sub_category_name(candidate_label)
                if cleaned_sub:
                    return ("SUB", cleaned_sub)

            if followed_by_header:
                cleaned_main = clean_optional_str(candidate_label, max_length=300)
                if cleaned_main:
                    cleaned_main = re.sub(
                        r"\bASEEMBLY\b", "ASSEMBLY", cleaned_main, flags=re.IGNORECASE
                    )
                    return ("MAIN", cleaned_main)

    return None


def parse_machine_excel(
    file_bytes: bytes,
    filename: str,
    requested_sheet: Optional[str] = None,
) -> ExcelParseResult:
    sheet_name, raw_rows, merged_rows, redirect_note = _read_excel_matrix(
        file_bytes=file_bytes,
        filename=filename,
        requested_sheet=requested_sheet,
    )

    result = ExcelParseResult(sheet_name=sheet_name)
    if redirect_note:
        result.warnings.append(
            RowParseIssue(
                row_number=1,
                row_type=None,
                main_machine=None,
                sub_category=None,
                machine_name=None,
                machine_sr_no=None,
                serial_no=None,
                reason=redirect_note,
            )
        )
    current_mode: Literal["MAIN", "SUB"] = "MAIN"
    current_main_machine: Optional[str] = None
    current_sub_category: Optional[str] = None
    main_block_index = 0
    col_map: dict[int, str] = {}
    cost_multiplier = Decimal("1")
    seen_main_machines: set[str] = set()
    seen_sub_categories: set[str] = set()

    for list_idx, (excel_row_num, row_vals) in enumerate(raw_rows):
        non_empty_pairs: list[tuple[int, str]] = []
        for c_idx, cell_val in enumerate(row_vals):
            cleaned = clean_optional_str(cell_val)
            if cleaned is not None:
                non_empty_pairs.append((c_idx, cleaned))

        # 1. Skip completely blank spacer rows
        if not non_empty_pairs:
            continue

        non_empty_texts = [text for _, text in non_empty_pairs]

        # 2. Stop once footer / revision legend / signature block begins (only after table started)
        if col_map and _is_hard_footer_row(non_empty_texts):
            break

        # 3. Skip subtotal / load summary rows
        if _is_skip_summary_row(non_empty_texts):
            continue

        # 4. Skip top document banner / metadata rows (MASTER LIST, Document No, Rev No, Rev Date)
        if _is_document_metadata_row(non_empty_texts):
            continue

        # 5. Detect column header row (initial or repeated under each section)
        detected_headers = _is_header_row(row_vals)
        if detected_headers:
            # Repeated headers may omit cost even when data continues in that column.
            # Preserve only the previously declared cost column if its header is blank.
            previous_cost = next((i for i, f in col_map.items() if f == "ApproxCostInr"), None)
            col_map = dict(detected_headers)
            if "ApproxCostInr" in col_map.values():
                cost_col = next(i for i, f in col_map.items() if f == "ApproxCostInr")
                cost_header = _normalize_header(row_vals[cost_col])
                cost_multiplier = Decimal("10000000") if "cr" in cost_header else (Decimal("100000") if "lakh" in cost_header else Decimal("1"))
            elif previous_cost is not None and previous_cost not in col_map and (previous_cost >= len(row_vals) or clean_optional_str(row_vals[previous_cost]) is None):
                col_map[previous_cost] = "ApproxCostInr"
            continue

        # 6. Detect (Main) or (Auxiliary section header row
        distinct_texts = list(dict.fromkeys(non_empty_texts))
        next_row = _next_non_empty_row(raw_rows, list_idx)
        followed_by_header = bool(next_row and _is_header_row(next_row))

        section = _detect_section_header(
            non_empty_pairs=non_empty_pairs,
            distinct_texts=distinct_texts,
            excel_row_num=excel_row_num,
            merged_rows=merged_rows,
            followed_by_header=followed_by_header,
        )
        if section is not None:
            section_mode, section_label = section
            if section_mode == "MAIN":
                current_mode = "MAIN"
                current_main_machine = section_label
                current_sub_category = None
                main_block_index += 1
                if section_label not in seen_main_machines:
                    seen_main_machines.add(section_label)
                    result.detected_main_machines.append(section_label)
            else:
                current_mode = "SUB"
                current_sub_category = section_label
                if section_label not in seen_sub_categories:
                    seen_sub_categories.add(section_label)
                    result.detected_sub_categories.append(section_label)
            continue

        # Skip any stray rows appearing before the first table header row
        if not col_map:
            continue

        # 7. Extract machine / sub-machine data row using active column map
        field_values: dict[str, Any] = {}
        for col_idx, field_name in col_map.items():
            if col_idx < len(row_vals):
                field_values[field_name] = row_vals[col_idx]

        machine_name = clean_optional_str(field_values.get("MachineName"), max_length=400)
        sno = (
            _parse_sno(field_values.get("Sno"))
            if "Sno" in field_values
            else (_parse_sno(row_vals[0]) if row_vals else None)
        )
        category = (
            clean_nullable_field(field_values.get("Category"), max_length=200)
            if current_mode == "MAIN"
            else current_sub_category
        )
        machine_sr_no = None
        model = clean_nullable_field(field_values.get("Model"), max_length=200)
        make = clean_nullable_field(field_values.get("Make"), max_length=200)
        machine_type = clean_nullable_field(field_values.get("Type"), max_length=200)
        serial_no = clean_serial_no(field_values.get("SerialNo"), max_length=200)
        max_connect = clean_nullable_field(field_values.get("MaxConnect"), max_length=200)

        year_of_manu, year_warn = _parse_year(field_values.get("YearOfManu"))
        install_date, date_warn = _parse_install_date(field_values.get("InstallDate"))
        approx_cost, cost_warn = _parse_approx_cost(field_values.get("ApproxCostInr"))

        if approx_cost is not None:
            approx_cost *= cost_multiplier

        effective_main_machine = current_main_machine or "GENERAL"

        if not machine_name:
            has_other_data = any(
                v is not None
                for v in (
                    sno,
                    model,
                    make,
                    serial_no,
                    machine_sr_no,
                    install_date,
                    max_connect,
                )
            )
            if has_other_data:
                result.errors.append(
                    RowParseIssue(
                        row_number=excel_row_num,
                        row_type=current_mode,
                        main_machine=effective_main_machine,
                        sub_category=current_sub_category,
                        machine_name=None,
                        machine_sr_no=machine_sr_no,
                        serial_no=serial_no,
                        reason="Missing required 'Machine Name' value.",
                    )
                )
            continue

        if current_mode == "MAIN" and effective_main_machine not in seen_main_machines:
            seen_main_machines.add(effective_main_machine)
            result.detected_main_machines.append(effective_main_machine)

        for warn_msg in (year_warn, date_warn, cost_warn):
            if warn_msg:
                result.warnings.append(
                    RowParseIssue(
                        row_number=excel_row_num,
                        row_type=current_mode,
                        main_machine=effective_main_machine,
                        sub_category=current_sub_category,
                        machine_name=machine_name,
                        machine_sr_no=machine_sr_no,
                        serial_no=serial_no,
                        reason=warn_msg,
                    )
                )

        result.rows.append(
            ParsedMachineRow(
                row_number=excel_row_num,
                row_type=current_mode,
                main_block_index=main_block_index,
                MainMachine=effective_main_machine,
                SubCategory=current_sub_category if current_mode == "SUB" else None,
                Sno=sno,
                MachineName=machine_name,
                Category=category,
                MachineSrNo=machine_sr_no,
                Model=model,
                Make=make,
                Type=machine_type,
                SerialNo=serial_no,
                YearOfManu=year_of_manu,
                InstallDate=install_date,
                MaxConnect=max_connect,
                ApproxCostInr=approx_cost,
            )
        )

    # Validate the exact group/Sno link, not row order or manufacturer serial.
    parent_keys = {}
    for row in result.main_rows:
        key = (row.main_block_index, row.Sno)
        parent_keys.setdefault(key, []).append(row)
    for row in result.rows:
        reason = None
        if row.Sno is None or row.Sno <= 0:
            reason = "Missing or invalid first-column Sno."
        elif row.row_type == "SUB":
            matches = parent_keys.get((row.main_block_index, row.Sno), [])
            if len(matches) != 1:
                reason = f"Expected exactly one parent for Sno {row.Sno}; found {len(matches)}."
            elif is_no_auxiliary_category(row.MainMachine):
                reason = "Unexpected auxiliary in Utilities/Assembly."
        if reason:
            result.errors.append(RowParseIssue(row.row_number, row.row_type, row.MainMachine,
                row.SubCategory, row.MachineName, row.MachineSrNo, row.SerialNo, reason))
    return result


# SQL Server persistence: pass a dedicated pyodbc connection with autocommit=False.
# This function commits once, or rolls back the entire upload on failure.
# Deliberately refuses to append to an already imported main group.
def save_machine_excel(connection, parsed: ExcelParseResult) -> dict:
    if parsed.errors:
        raise ValueError("Excel validation failed: " + "; ".join(
            f"row {e.row_number}: {e.reason}" for e in parsed.errors))
    if not parsed.main_rows:
        raise ValueError("No main machines found.")
    if connection.autocommit:
        raise ValueError("Use a dedicated connection with autocommit=False.")
    cursor = connection.cursor()
    columns = ("MainMachine", "Sno", "MachineName", "Category", "Model", "Make",
               "Type", "SerialNo", "YearOfManu", "InstallDate", "MaxConnect", "ApproxCostInr")
    def insert(table, row, parent_id=None):
        names = list(columns)
        values = [getattr(row, col) for col in columns]
        if table == "subMachineList":
            names += ["ParentMachineId", "SubCategory"]
            values += [parent_id, row.SubCategory]
        sql = (f"INSERT INTO dbo.[{table}] (" + ", ".join(f"[{c}]" for c in names)
               + ", [CreatedAt], [UpdatedAt]) OUTPUT INSERTED.[MachineId] VALUES ("
               + ", ".join("?" for _ in values) + ", SYSUTCDATETIME(), SYSUTCDATETIME());")
        cursor.execute(sql, *values)
        return int(cursor.fetchone()[0])
    try:
        cursor.execute("SET XACT_ABORT ON; SET TRANSACTION ISOLATION LEVEL SERIALIZABLE;")
        # No automatic deletion or overwriting of existing production data.
        for group in sorted({r.MainMachine for r in parsed.main_rows}):
            cursor.execute("SELECT COUNT_BIG(*) FROM dbo.MachineList WITH (UPDLOCK, HOLDLOCK) WHERE MainMachine = ?", group)
            if cursor.fetchone()[0]:
                raise ValueError(f"Main group {group!r} already exists. Review existing records before importing again.")
        parents = {}
        for row in parsed.main_rows:
            machine_id = insert("MachineList", row)
            parents.setdefault((row.main_block_index, row.Sno), []).append(machine_id)
        for row in parsed.sub_rows:
            ids = parents.get((row.main_block_index, row.Sno), [])
            if len(ids) != 1:
                raise ValueError(f"Row {row.row_number}: parent missing or ambiguous.")
            insert("subMachineList", row, ids[0])
        connection.commit()
        return {"sheet_name": parsed.sheet_name, "main_count": len(parsed.main_rows),
                "sub_count": len(parsed.sub_rows), "total_count": len(parsed.rows),
                "warnings": [{"row": w.row_number, "reason": w.reason} for w in parsed.warnings]}
    except Exception:
        connection.rollback()
        raise
    finally:
        cursor.close()


def upload_machine_excel(connection, file_bytes: bytes, filename: str, requested_sheet=None):
    parsed = parse_machine_excel(file_bytes, filename, requested_sheet)
    return save_machine_excel(connection, parsed)
