from __future__ import annotations

import csv
import io
import os
import re
from typing import Any, Optional

import openpyxl
import xlrd

ALLOWED_EXTENSIONS = {".xlsx", ".xls", ".csv"}

_SL_NO_ALIASES = {
    "sl no",
    "sl. no",
    "sl.no",
    "slno",
    "s no",
    "s. no",
    "s.no",
    "sno",
    "sr no",
    "sr. no",
    "sr.no",
    "srno",
    "serial no",
    "serial number",
}

_PART_NO_ALIASES = {
    "part no",
    "part no.",
    "part_no",
    "partno",
    "part number",
    "item code",
    "mould code",
    "mold code",
}

_MOULD_NAME_ALIASES = {
    "mould name",
    "mold name",
    "part name",
    "mould_name",
    "mold_name",
    "part_name",
}

_PM_CYCLE_ALIASES = {
    "pm cycle / target",
    "pm cycle/target",
    "pm cycle target",
    "pm cycle",
    "pm target",
    "cycle / target",
    "cycle/target",
    "cycle target",
    "pm_cycle_target",
    "target",
}

_RAW_MATERIAL_ALIASES = {
    "plastic raw material",
    "raw material",
    "material",
    "resin",
    "plastic_raw_material",
}


def _clean_cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return str(value).strip()
    text = str(value).replace("\r\n", " ").replace("\n", " ").replace("\r", " ").replace("\t", " ")
    return re.sub(r"\s+", " ", text).strip()


def _normalize_header(value: Any) -> str:
    cleaned = _clean_cell(value).lower()
    if not cleaned:
        return ""
    # Normalize slashes and underscores while keeping recognizable tokens
    cleaned = cleaned.replace("_", " ")
    cleaned = re.sub(r"\s*/\s*", " / ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _is_blank_or_unnamed_header(raw_value: Any) -> bool:
    norm = _normalize_header(raw_value)
    if not norm:
        return True
    if norm.startswith("unnamed:") or norm.startswith("unnamed "):
        return True
    return False


def _match_header_field(raw_value: Any) -> Optional[str]:
    norm = _normalize_header(raw_value)
    if not norm:
        return None
    compact = re.sub(r"[^a-z0-9]+", "", norm)

    if norm in _SL_NO_ALIASES or compact in {"slno", "sno", "srno", "serialno", "serialnumber"}:
        return "sl_no"
    if norm in _PART_NO_ALIASES or compact in {"partno", "partnumber", "itemcode", "mouldcode", "moldcode"}:
        return "part_no"
    if norm in _MOULD_NAME_ALIASES or compact in {"mouldname", "moldname", "partname"}:
        return "mould_name"
    if norm in _PM_CYCLE_ALIASES or compact in {"pmcycletarget", "pmcycle", "pmtarget", "cycletarget"}:
        return "pm_cycle_target"
    if norm in _RAW_MATERIAL_ALIASES or compact in {"plasticrawmaterial", "rawmaterial", "material", "resin"}:
        return "plastic_raw_material"

    return None


def _read_matrix(filename: str, file_bytes: bytes) -> list[list[Any]]:
    ext = os.path.splitext((filename or "").strip().lower())[1]
    if ext not in ALLOWED_EXTENSIONS:
        raise ValueError(
            f"Unsupported file format '{ext or 'unknown'}'. Allowed formats: .xlsx, .xls, .csv."
        )

    if ext == ".xlsx":
        try:
            wb = openpyxl.load_workbook(
                io.BytesIO(file_bytes),
                data_only=True,
                read_only=True,
            )
            try:
                if not wb.sheetnames:
                    raise ValueError("The uploaded workbook contains no sheets.")
                ws = wb[wb.sheetnames[0]]
                return [list(row) for row in ws.iter_rows(values_only=True)]
            finally:
                wb.close()
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError(f"Unable to read .xlsx file: {exc}") from exc

    if ext == ".xls":
        try:
            wb = xlrd.open_workbook(file_contents=file_bytes)
            if wb.nsheets == 0:
                raise ValueError("The uploaded workbook contains no sheets.")
            sheet = wb.sheet_by_index(0)
            return [
                [sheet.cell_value(r, c) for c in range(sheet.ncols)]
                for r in range(sheet.nrows)
            ]
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError(f"Unable to read .xls file: {exc}") from exc

    # .csv
    text: Optional[str] = None
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            text = file_bytes.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise ValueError("Unable to decode CSV file.")

    reader = csv.reader(io.StringIO(text))
    return [list(row) for row in reader]


def _detect_header_and_columns(matrix: list[list[Any]]) -> tuple[int, dict[str, int]]:
    best_row_idx: Optional[int] = None
    best_mapping: dict[str, int] = {}
    best_score = 0

    scan_limit = min(len(matrix), 15)
    for row_idx in range(scan_limit):
        row = matrix[row_idx]
        mapping: dict[str, int] = {}
        for col_idx, cell in enumerate(row):
            field = _match_header_field(cell)
            if field and field not in mapping:
                mapping[field] = col_idx

        has_core = "part_no" in mapping and "mould_name" in mapping
        score = len(mapping) + (2 if has_core else 0)
        if has_core and score > best_score:
            best_score = score
            best_row_idx = row_idx
            best_mapping = mapping

    if best_row_idx is None:
        raise ValueError(
            "Could not detect a valid header row. Expected columns include 'Part No' and 'Mould Name' (or 'Part Name')."
        )

    # Blank / 'Unnamed:' header fallback for pm_cycle_target:
    # In the reference sheet, the column between PART NAME / MOULD NAME and PLASTIC RAW MATERIAL
    # can have a blank/empty or 'Unnamed:' header.
    if "pm_cycle_target" not in best_mapping:
        header_row = matrix[best_row_idx]
        used_indices = set(best_mapping.values())
        mould_name_idx = best_mapping.get("mould_name")
        raw_material_idx = best_mapping.get("plastic_raw_material")

        fallback_idx: Optional[int] = None

        # Priority 1: blank/Unnamed column strictly between mould_name and plastic_raw_material
        if mould_name_idx is not None and raw_material_idx is not None and raw_material_idx > mould_name_idx + 1:
            for col_idx in range(mould_name_idx + 1, raw_material_idx):
                if col_idx in used_indices:
                    continue
                cell_val = header_row[col_idx] if col_idx < len(header_row) else None
                if _is_blank_or_unnamed_header(cell_val):
                    fallback_idx = col_idx
                    break

        # Priority 2: 4th column position (index 3) or immediately after mould_name if blank/Unnamed
        if fallback_idx is None and mould_name_idx is not None:
            candidate_idx = mould_name_idx + 1
            if candidate_idx not in used_indices:
                cell_val = header_row[candidate_idx] if candidate_idx < len(header_row) else None
                if _is_blank_or_unnamed_header(cell_val):
                    # Verify at least one data row has a non-empty value in this column
                    has_data = any(
                        candidate_idx < len(r) and bool(_clean_cell(r[candidate_idx]))
                        for r in matrix[best_row_idx + 1 :]
                    )
                    if has_data or raw_material_idx is not None:
                        fallback_idx = candidate_idx

        if fallback_idx is not None:
            best_mapping["pm_cycle_target"] = fallback_idx

    return best_row_idx, best_mapping


def _is_repeated_header_row(row: list[Any], part_no: str, mould_name: str) -> bool:
    """Detect mid-sheet repeated/embedded header rows so they are skipped."""
    part_field = _match_header_field(part_no)
    mould_field = _match_header_field(mould_name)
    if part_field == "part_no" and mould_field == "mould_name":
        return True

    matched_fields = {
        field
        for cell in row
        if (field := _match_header_field(cell)) is not None
    }
    if "part_no" in matched_fields and bool(
        matched_fields
        & {"mould_name", "sl_no", "plastic_raw_material", "pm_cycle_target"}
    ):
        return True

    return False


def parse_mould_excel(
    filename: str,
    file_bytes: bytes,
) -> dict[str, Any]:
    """
    Parses a Mould Status Excel/CSV file into validated row dicts and row-level errors.

    Returns:
        {
            "total_rows": int,       # non-empty data rows encountered
            "rows": list[dict],      # valid rows ready for DB upsert
            "errors": list[dict],    # row-level validation errors
            "columns": dict[str, int]
        }
    """
    if not file_bytes:
        raise ValueError("The uploaded file is empty.")

    matrix = _read_matrix(filename, file_bytes)
    if not matrix:
        raise ValueError("The uploaded file contains no rows.")

    header_row_idx, col_map = _detect_header_and_columns(matrix)

    valid_rows: list[dict[str, Any]] = []
    row_errors: list[dict[str, Any]] = []
    total_non_empty_rows = 0
    skipped_header_rows = 0

    def _get_val(row: list[Any], field: str) -> str:
        idx = col_map.get(field)
        if idx is None or idx >= len(row):
            return ""
        return _clean_cell(row[idx])

    for idx in range(header_row_idx + 1, len(matrix)):
        row = matrix[idx]
        # Skip completely empty rows
        if not any(_clean_cell(cell) for cell in row):
            continue

        total_non_empty_rows += 1
        excel_row_num = idx + 1

        part_no = _get_val(row, "part_no")
        mould_name = _get_val(row, "mould_name")
        pm_cycle_target = _get_val(row, "pm_cycle_target") or None
        plastic_raw_material = _get_val(row, "plastic_raw_material") or None

        # Skip repeated/embedded header rows appearing mid-sheet
        if _is_repeated_header_row(row, part_no, mould_name):
            skipped_header_rows += 1
            continue

        if not part_no:
            row_errors.append(
                {
                    "row": excel_row_num,
                    "part_no": None,
                    "reason": "Missing required 'Part No'.",
                }
            )
            continue

        if not mould_name:
            row_errors.append(
                {
                    "row": excel_row_num,
                    "part_no": part_no,
                    "reason": "Missing required 'Mould Name'.",
                }
            )
            continue

        if len(part_no) > 100:
            row_errors.append(
                {
                    "row": excel_row_num,
                    "part_no": part_no[:100],
                    "reason": "Part No exceeds maximum length of 100 characters.",
                }
            )
            continue

        if len(mould_name) > 255:
            row_errors.append(
                {
                    "row": excel_row_num,
                    "part_no": part_no,
                    "reason": "Mould Name exceeds maximum length of 255 characters.",
                }
            )
            continue

        if pm_cycle_target and len(pm_cycle_target) > 150:
            pm_cycle_target = pm_cycle_target[:150]
        if plastic_raw_material and len(plastic_raw_material) > 150:
            plastic_raw_material = plastic_raw_material[:150]

        valid_rows.append(
            {
                "row": excel_row_num,
                "part_no": part_no,
                "mould_name": mould_name,
                "pm_cycle_target": pm_cycle_target,
                "plastic_raw_material": plastic_raw_material,
            }
        )

    return {
        "total_rows": total_non_empty_rows,
        "rows": valid_rows,
        "errors": row_errors,
        "skipped_header_rows": skipped_header_rows,
        "columns": col_map,
    }
