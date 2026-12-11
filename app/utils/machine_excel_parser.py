from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
import io
import re
from typing import Any, Optional

import openpyxl
import xlrd

from app.schemas.machine import clean_optional_str, clean_serial_no

_HEADER_ALIASES: dict[str, set[str]] = {
    "Sno": {"sno", "sr", "srno", "no", "itemno"},
    "MachineName": {"machinename", "equipmentname", "name", "machinedescription"},
    "Category": {"category", "cat"},
    "MachineSrNo": {"machinesrno", "machinesr", "mcsno", "mcno", "serialref"},
    "Model": {"model", "modelno", "modelname"},
    "Make": {"make", "manufacturer", "brand"},
    "Type": {"type", "machinetype", "drivetype"},
    "SerialNo": {"serialno", "serialnumber", "slno", "machineserialno"},
    "YearOfManu": {
        "yearofmanu",
        "yearofmanufacture",
        "yearofmfg",
        "mfgyear",
        "year",
        "yom",
    },
    "InstalLDate": {
        "installationdate",
        "installdate",
        "instdate",
        "dateofinstallation",
        "commissioneddate",
    },
    "MaxConnect": {
        "maxconnectedload",
        "maximumconnectedload",
        "maxconnect",
        "maxload",
        "connectedload",
        "connectedloadkw",
        "load",
    },
    "ApproxCostInr": {
        "approxcostinrincr",
        "approxcostinr",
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

_FOOTER_MARKERS = (
    "category define",
    "revision history",
    "prepared by",
    "checked by",
    "approved by",
    "total load",
    "maximum recorded load",
)

_DATE_FORMATS = (
    "%d.%m.%Y",
    "%d-%m-%Y",
    "%d/%m/%Y",
    "%Y-%m-%d",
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
    MainMachine: Optional[str]
    Sno: Optional[int]
    MachineName: str
    Category: Optional[str]
    MachineSrNo: Optional[str]
    Model: Optional[str]
    Make: Optional[str]
    Type: Optional[str]
    SerialNo: Optional[str]
    YearOfManu: Optional[int]
    InstalLDate: Optional[date]
    MaxConnect: Optional[str]
    ApproxCostInr: Optional[Decimal]


@dataclass
class RowParseIssue:
    row_number: int
    main_machine: Optional[str]
    machine_name: Optional[str]
    serial_no: Optional[str]
    reason: str


@dataclass
class ExcelParseResult:
    sheet_name: str
    rows: list[ParsedMachineRow] = field(default_factory=list)
    detected_main_machines: list[str] = field(default_factory=list)
    warnings: list[RowParseIssue] = field(default_factory=list)
    errors: list[RowParseIssue] = field(default_factory=list)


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
    for col_idx, cell_val in enumerate(row_values):
        field_name = _resolve_header_field(cell_val)
        if field_name:
            mapped[col_idx] = field_name
    if "MachineName" in mapped.values() and len(mapped) >= 3:
        return mapped
    return {}


def _is_document_metadata_row(non_empty_texts: list[str]) -> bool:
    if not non_empty_texts:
        return False
    for text in non_empty_texts:
        if any(pattern.search(text) for pattern in _DOC_METADATA_PATTERNS):
            return True
    return False


def _is_footer_row(non_empty_texts: list[str]) -> bool:
    joined = " ".join(t.lower() for t in non_empty_texts)
    return any(marker in joined for marker in _FOOTER_MARKERS)


def _parse_sno(value: Any) -> Optional[int]:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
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
        return (yr, None) if 1900 <= yr <= 2100 else (None, f"Year '{yr}' out of valid range; stored as NULL.")
    if isinstance(value, (int, float)):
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
    if cleaned == "0" or cleaned.lower() in {"n/a", "na", "nil", "-", "--", "—"}:
        return None, None

    if re.fullmatch(r"\d{4}", cleaned):
        yr = int(cleaned)
        return (yr, None) if 1900 <= yr <= 2100 else (None, f"Year '{cleaned}' out of range; stored as NULL.")

    # Handle ranges like "2017-18" or "2012/13"
    range_match = re.fullmatch(r"(\d{4})\s*[-/]\s*\d{2,4}", cleaned)
    if range_match:
        yr = int(range_match.group(1))
        if 1900 <= yr <= 2100:
            return yr, None

    # Handle "Jun-17", "June 2017", "17-Jun"
    mmm_yy_match = re.fullmatch(r"[A-Za-z]{3,9}[-/ ](\d{2}|\d{4})", cleaned)
    if mmm_yy_match:
        raw_yr = mmm_yy_match.group(1)
        yr = int(raw_yr) if len(raw_yr) == 4 else 2000 + int(raw_yr)
        if 1900 <= yr <= 2100:
            return yr, None

    # Fallback: extract any 4-digit year 19xx or 20xx
    any_year = re.search(r"\b(19\d{2}|20\d{2})\b", cleaned)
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
        num = int(value)
        if 1000 <= num <= 100000:
            return _EXCEL_EPOCH + timedelta(days=num), None
        return None, f"Unparseable InstalLDate serial '{value}'; stored as NULL."

    text = clean_optional_str(value)
    if not text:
        return None, None
    cleaned = text.rstrip("*").strip()
    if cleaned.lower() in {"n/a", "na", "nil", "-", "--", "—"}:
        return None, None

    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(cleaned, fmt).date(), None
        except ValueError:
            continue

    return None, f"Unparseable InstalLDate '{cleaned}'; stored as NULL."


def _parse_approx_cost(value: Any) -> tuple[Optional[Decimal], Optional[str]]:
    if value is None or isinstance(value, bool):
        return None, None
    if isinstance(value, Decimal):
        return value.quantize(Decimal("0.01")), None
    if isinstance(value, (int, float)):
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
    if not stripped or stripped in {"-", "--", "—", "n/a", "na"}:
        return None, None
    try:
        dec = Decimal(stripped)
        if dec < 0:
            return None, f"Negative ApproxCostInr '{text}'; stored as NULL."
        return dec.quantize(Decimal("0.01")), None
    except InvalidOperation:
        return None, f"Invalid ApproxCostInr '{text}'; stored as NULL."


def _read_excel_matrix(
    file_bytes: bytes,
    filename: str,
    requested_sheet: Optional[str] = None,
) -> tuple[str, list[tuple[int, list[Any]]], set[int]]:
    """Return (sheet_name, [(excel_row_num, row_values), ...], horizontal_merged_rows)."""
    lower_name = (filename or "").lower()
    merged_rows: set[int] = set()

    if lower_name.endswith(".xls") and not lower_name.endswith(".xlsx"):
        wb = xlrd.open_workbook(file_contents=file_bytes)
        if wb.nsheets == 0:
            raise ValueError("The uploaded Excel workbook contains no sheets.")

        if requested_sheet:
            if requested_sheet not in wb.sheet_names():
                raise ValueError(f"Sheet '{requested_sheet}' not found in workbook.")
            sheet = wb.sheet_by_name(requested_sheet)
        else:
            visible_sheets = [wb.sheet_by_index(i) for i in range(wb.nsheets) if wb.sheet_by_index(i).visibility == 0]
            sheet = visible_sheets[0] if visible_sheets else wb.sheet_by_index(0)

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
        return sheet.name, rows, merged_rows

    wb = openpyxl.load_workbook(io.BytesIO(file_bytes), data_only=True)
    if not wb.sheetnames:
        raise ValueError("The uploaded Excel workbook contains no sheets.")

    if requested_sheet:
        if requested_sheet not in wb.sheetnames:
            raise ValueError(f"Sheet '{requested_sheet}' not found in workbook.")
        ws = wb[requested_sheet]
    else:
        visible = [wb[name] for name in wb.sheetnames if wb[name].sheet_state == "visible"]
        ws = visible[0] if visible else wb.active

    for merged_range in ws.merged_cells.ranges:
        if (merged_range.max_col - merged_range.min_col) >= 1:
            for r in range(merged_range.min_row, merged_range.max_row + 1):
                merged_rows.add(r)

    rows = []
    for r_idx, row_tuple in enumerate(ws.iter_rows(values_only=True), start=1):
        rows.append((r_idx, list(row_tuple)))
    return ws.title, rows, merged_rows


def _next_non_empty_row(
    rows: list[tuple[int, list[Any]]],
    start_index: int,
) -> Optional[list[Any]]:
    for idx in range(start_index + 1, len(rows)):
        _, candidate = rows[idx]
        if any(clean_optional_str(c) is not None for c in candidate):
            return candidate
    return None


def parse_machine_excel(
    file_bytes: bytes,
    filename: str,
    requested_sheet: Optional[str] = None,
) -> ExcelParseResult:
    sheet_name, raw_rows, merged_rows = _read_excel_matrix(
        file_bytes=file_bytes,
        filename=filename,
        requested_sheet=requested_sheet,
    )

    result = ExcelParseResult(sheet_name=sheet_name)
    current_main_machine: Optional[str] = None
    col_map: dict[int, str] = {}
    seen_main_machines: set[str] = set()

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

        # 2. Stop if footer / revision legend / signature block begins
        if _is_footer_row(non_empty_texts):
            break

        # 3. Skip top document banner / metadata rows (MASTER LIST, Document No, Rev No, Rev Date)
        if _is_document_metadata_row(non_empty_texts):
            continue

        # 4. Detect column header row (initial or repeated for a new section)
        detected_headers = _is_header_row(row_vals)
        if detected_headers:
            # Merge with existing col_map so columns omitted from a repeated section header
            # (e.g., ApproxCostInr in ROBOT / UTILITIES / ASEEMBLY) remain mapped.
            for field_name in set(detected_headers.values()):
                for existing_idx, existing_field in list(col_map.items()):
                    if existing_field == field_name:
                        del col_map[existing_idx]
            col_map.update(detected_headers)
            continue

        # 5. Detect hierarchical section header row (MainMachine)
        distinct_texts = list(dict.fromkeys(non_empty_texts))
        if len(distinct_texts) == 1:
            candidate_label = distinct_texts[0]
            has_letters = bool(re.search(r"[A-Za-z]", candidate_label))
            next_row = _next_non_empty_row(raw_rows, list_idx)
            followed_by_header = bool(next_row and _is_header_row(next_row))
            is_merged_banner = excel_row_num in merged_rows
            first_col_idx = non_empty_pairs[0][0]
            machine_name_cols = {idx for idx, f in col_map.items() if f == "MachineName"}

            if has_letters and (
                is_merged_banner
                or followed_by_header
                or not col_map
                or first_col_idx not in machine_name_cols
            ):
                section_name = clean_optional_str(candidate_label, max_length=150)
                if section_name:
                    current_main_machine = section_name
                    if section_name not in seen_main_machines:
                        seen_main_machines.add(section_name)
                        result.detected_main_machines.append(section_name)
                continue

        # Skip any stray rows appearing before the first table header row
        if not col_map:
            continue

        # 6. Extract machine data row using active column map
        field_values: dict[str, Any] = {}
        for col_idx, field_name in col_map.items():
            if col_idx < len(row_vals):
                field_values[field_name] = row_vals[col_idx]

        machine_name = clean_optional_str(field_values.get("MachineName"), max_length=200)
        sno = _parse_sno(field_values.get("Sno"))
        category = clean_optional_str(field_values.get("Category"), max_length=100)
        machine_sr_no = clean_optional_str(field_values.get("MachineSrNo"), max_length=100)
        model = clean_optional_str(field_values.get("Model"), max_length=100)
        make = clean_optional_str(field_values.get("Make"), max_length=100)
        machine_type = clean_optional_str(field_values.get("Type"), max_length=100)
        serial_no = clean_serial_no(field_values.get("SerialNo"))
        max_connect = clean_optional_str(field_values.get("MaxConnect"), max_length=100)

        year_of_manu, year_warn = _parse_year(field_values.get("YearOfManu"))
        install_date, date_warn = _parse_install_date(field_values.get("InstalLDate"))
        approx_cost, cost_warn = _parse_approx_cost(field_values.get("ApproxCostInr"))

        if not machine_name:
            # Report error if row has other machine data but is missing required MachineName
            has_other_data = any(
                v is not None
                for v in (sno, model, make, serial_no, machine_sr_no, install_date, max_connect)
            )
            if has_other_data:
                result.errors.append(
                    RowParseIssue(
                        row_number=excel_row_num,
                        main_machine=current_main_machine,
                        machine_name=None,
                        serial_no=serial_no,
                        reason="Missing required 'Machine Name' value.",
                    )
                )
            continue

        for warn_msg in (year_warn, date_warn, cost_warn):
            if warn_msg:
                result.warnings.append(
                    RowParseIssue(
                        row_number=excel_row_num,
                        main_machine=current_main_machine,
                        machine_name=machine_name,
                        serial_no=serial_no,
                        reason=warn_msg,
                    )
                )

        result.rows.append(
            ParsedMachineRow(
                row_number=excel_row_num,
                MainMachine=current_main_machine,
                Sno=sno,
                MachineName=machine_name,
                Category=category,
                MachineSrNo=machine_sr_no,
                Model=model,
                Make=make,
                Type=machine_type,
                SerialNo=serial_no,
                YearOfManu=year_of_manu,
                InstalLDate=install_date,
                MaxConnect=max_connect,
                ApproxCostInr=approx_cost,
            )
        )

    return result
