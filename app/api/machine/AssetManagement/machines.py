from datetime import date
import logging
import math
from typing import Literal, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy import Integer, case, func, or_, text
from sqlalchemy.exc import IntegrityError, OperationalError, ProgrammingError
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, selectinload
from sqlalchemy.sql.expression import ColumnElement

from app.core.database import get_db
from app.core.security import require_permission
from app.models.machine.machine import MachineList, SubMachineList
from app.models.user import User
from app.schemas.machine.machine import (
    ExcelUploadResponse,
    ExcelUploadRowIssue,
    MachineBulkDeleteRequest,
    MachineBulkDeleteResponse,
    MachineCreate,
    MachineDeleteResponse,
    MachineFilterOptions,
    MachineHistoryCardItem,
    MachineHistoryCardResponse,
    MachineListResponse,
    MachineMutationResponse,
    MachineOut,
    MachinesByMainResponse,
    MachineSingleResponse,
    MachineUpdate,
    MainMachineFilterResponse,
    SubMachineBulkDeleteRequest,
    SubMachineBulkDeleteResponse,
    SubMachineCreate,
    SubMachineDeleteResponse,
    SubMachineListResponse,
    SubMachineMutationResponse,
    SubMachineNestedCreate,
    SubMachineOut,
    SubMachineSingleResponse,
    SubMachineUpdate,
    clean_machine_sr_no,
)
from app.utils.machine_excel_parser import (
    get_excel_sheet_names,
    is_known_auxiliary_section,
    is_no_auxiliary_category,
    parse_machine_excel,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/machines", tags=["Machine Master"])

_require_view_machines = require_permission("machines.view_status")
_require_add_machines = require_permission("machines.add")
_require_edit_machines = require_permission("machines.edit")


class TryCastInt(ColumnElement):
    """Dialect-aware TRY_CAST(<expr> AS INT) for natural MachineSrNo ordering."""

    type = Integer()
    inherit_cache = True

    def __init__(self, expr):
        self.expr = expr


@compiles(TryCastInt, "mssql")
def _compile_try_cast_int_mssql(element, compiler, **kw):
    return f"TRY_CAST({compiler.process(element.expr, **kw)} AS INT)"


@compiles(TryCastInt)
def _compile_try_cast_int_default(element, compiler, **kw):
    expr_sql = compiler.process(element.expr, **kw)
    return (
        f"CASE WHEN TRIM(COALESCE({expr_sql}, '')) != '' "
        f"AND TRIM(COALESCE({expr_sql}, '')) NOT GLOB '*[^0-9]*' "
        f"THEN CAST(TRIM({expr_sql}) AS INTEGER) ELSE NULL END"
    )


def _machine_order_clauses():
    return (
        case((MachineList.Sno.is_(None), 1), else_=0).asc(),
        MachineList.Sno.asc(),
        MachineList.MachineId.asc(),
    )


def _sub_machine_order_clauses():
    return (
        SubMachineList.SubCategory.asc(),
        case((SubMachineList.Sno.is_(None), 1), else_=0).asc(),
        SubMachineList.Sno.asc(),
        SubMachineList.SubMachineId.asc(),
    )


def _serialize_sub_machine(sub: SubMachineList) -> SubMachineOut:
    effective_sr_no = str(sub.Sno) if sub.Sno is not None else None
    return SubMachineOut(
        SubMachineId=sub.SubMachineId,
        MachineId=sub.MachineId,
        SubCategory=sub.SubCategory,
        Sno=sub.Sno,
        MachineName=sub.MachineName,
        MachineSrNo=effective_sr_no,
        Model=sub.Model,
        Make=sub.Make,
        Type=sub.Type,
        SerialNo=sub.SerialNo,
        YearOfManu=sub.YearOfManu,
        InstallDate=sub.InstallDate,
        MaxConnect=sub.MaxConnect,
        ApproxCostInr=(
            float(sub.ApproxCostInr) if sub.ApproxCostInr is not None else None
        ),
        CreatedAt=sub.CreatedAt,
        UpdatedAt=sub.UpdatedAt,
    )


def _sort_sub_machines_in_memory(sub_machines: list[SubMachineList]) -> list[SubMachineList]:
    def _sort_key(sub: SubMachineList):
        sno_tuple = (0, sub.Sno) if sub.Sno is not None else (1, 0)
        return ((sub.SubCategory or "").lower(), sno_tuple, sub.SubMachineId)

    return sorted(sub_machines, key=_sort_key)


def _serialize_machine(
    machine: MachineList,
    *,
    include_sub_machines: bool = False,
    sub_machine_count: Optional[int] = None,
) -> MachineOut:
    if include_sub_machines:
        ordered_subs = _sort_sub_machines_in_memory(list(machine.sub_machines or []))
        serialized_subs = [_serialize_sub_machine(s) for s in ordered_subs]
        count = len(serialized_subs)
    else:
        serialized_subs = []
        count = sub_machine_count if sub_machine_count is not None else 0

    derived_sr_no = (
        str(machine.Sno)
        if (
            machine.Sno is not None
            and not is_no_auxiliary_category(machine.MainMachine)
            and not is_known_auxiliary_section(machine.MainMachine)
        )
        else None
    )

    return MachineOut(
        MachineId=machine.MachineId,
        MainMachine=machine.MainMachine,
        Sno=machine.Sno,
        MachineName=machine.MachineName,
        Category=machine.Category,
        MachineSrNo=derived_sr_no,
        Model=machine.Model,
        Make=machine.Make,
        Type=machine.Type,
        SerialNo=machine.SerialNo,
        YearOfManu=machine.YearOfManu,
        InstallDate=machine.InstallDate,
        MaxConnect=machine.MaxConnect,
        ApproxCostInr=(
            float(machine.ApproxCostInr)
            if machine.ApproxCostInr is not None
            else None
        ),
        CreatedAt=machine.CreatedAt,
        UpdatedAt=machine.UpdatedAt,
        sub_machine_count=count,
        sub_machines=serialized_subs,
    )


def _get_sub_machine_counts(db: Session, machine_ids: list[int]) -> dict[int, int]:
    if not machine_ids:
        return {}
    rows = (
        db.query(SubMachineList.MachineId, func.count(SubMachineList.SubMachineId))
        .filter(SubMachineList.MachineId.in_(machine_ids))
        .group_by(SubMachineList.MachineId)
        .all()
    )
    return {row[0]: int(row[1]) for row in rows}


def _get_machine_or_404(
    db: Session,
    machine_id: int,
    *,
    load_sub_machines: bool = False,
) -> MachineList:
    query = db.query(MachineList)
    if load_sub_machines:
        query = query.options(selectinload(MachineList.sub_machines))
    machine = query.filter(MachineList.MachineId == machine_id).first()
    if machine is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Machine with ID {machine_id} not found.",
        )
    return machine


def _get_sub_machine_or_404(db: Session, sub_machine_id: int) -> SubMachineList:
    sub = (
        db.query(SubMachineList)
        .filter(SubMachineList.SubMachineId == sub_machine_id)
        .first()
    )
    if sub is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Sub-machine with ID {sub_machine_id} not found.",
        )
    return sub


def _check_machine_serial_unique(
    db: Session,
    serial_no: Optional[str],
    exclude_machine_id: Optional[int] = None,
) -> None:
    if not serial_no:
        return
    query = db.query(MachineList.MachineId).filter(
        func.lower(MachineList.SerialNo) == serial_no.lower()
    )
    if exclude_machine_id is not None:
        query = query.filter(MachineList.MachineId != exclude_machine_id)
    if query.first() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"A machine with SerialNo '{serial_no}' already exists.",
        )


def _norm_sr_key(sr_no: Optional[str]) -> Optional[str]:
    cleaned = clean_machine_sr_no(sr_no)
    if not cleaned:
        return None
    lower = cleaned.lower()
    if lower.isdigit():
        return str(int(lower))
    return lower


def _parse_positive_int(value: Optional[str]) -> Optional[int]:
    cleaned = clean_machine_sr_no(value)
    if not cleaned:
        return None
    if cleaned.isdigit():
        num = int(cleaned)
        return num if num > 0 else None
    return None


def _serials_conflict(incoming_serial: Optional[str], existing_serial: Optional[str]) -> bool:
    if not incoming_serial or not existing_serial:
        return False
    return incoming_serial.strip().lower() != existing_serial.strip().lower()


# ---------------------------------------------------------------------------
# 1. Excel Upload API (Two-Table Transactional Import)
# ---------------------------------------------------------------------------


@router.post(
    "/upload-excel",
    response_model=ExcelUploadResponse,
    status_code=status.HTTP_200_OK,
)
async def upload_machines_excel(
    file: UploadFile = File(...),
    sheet_name: Optional[str] = Query(default=None),
    duplicate_mode: Literal["skip", "upsert", "nullify_duplicate_serial", "allow"] = Query(
        default="skip",
        description=(
            "'skip' skips rows matching an existing record (auxiliaries are matched within their machine category and machine number); "
            "'upsert' updates matched existing records in place and inserts new ones; "
            "'nullify_duplicate_serial' inserts rows with duplicate SerialNo set to NULL and logs a warning; "
            "'allow' inserts all parsed rows as new records."
        ),
    ),
    db: Session = Depends(get_db),
    _: User = Depends(_require_add_machines),
) -> ExcelUploadResponse:
    filename = file.filename or ""
    if not filename.lower().endswith((".xlsx", ".xls", ".xlsm")):
        detail = "Invalid file type. Please upload an Excel file (.xlsx or .xls)."
        logger.warning("Excel upload rejected (400) for file='%s': %s", filename, detail)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=detail,
        )

    file_bytes = await file.read()
    if not file_bytes:
        detail = "Uploaded Excel file is empty."
        logger.warning("Excel upload rejected (400) for file='%s': %s", filename, detail)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=detail,
        )

    fallback_sheet_warning: Optional[ExcelUploadRowIssue] = None
    try:
        parsed = parse_machine_excel(
            file_bytes=file_bytes,
            filename=filename,
            requested_sheet=sheet_name,
        )
        if sheet_name and not parsed.rows and not parsed.errors:
            auto_parsed = parse_machine_excel(
                file_bytes=file_bytes,
                filename=filename,
                requested_sheet=None,
            )
            if auto_parsed.rows or auto_parsed.errors:
                logger.info(
                    "Requested sheet '%s' had 0 machine rows; auto-selected sheet '%s' instead.",
                    sheet_name,
                    auto_parsed.sheet_name,
                )
                fallback_sheet_warning = ExcelUploadRowIssue(
                    row_number=1,
                    row_type=None,
                    reason=(
                        f"Selected sheet '{sheet_name}' had no machine rows; "
                        f"automatically parsed sheet '{auto_parsed.sheet_name}' instead."
                    ),
                )
                parsed = auto_parsed
    except ValueError as exc:
        logger.warning(
            "Excel upload rejected (400) for file='%s', sheet='%s': %s",
            filename,
            sheet_name,
            exc,
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        )
    except Exception as exc:
        detail = f"Unable to parse Excel file: {exc}"
        logger.warning(
            "Excel upload rejected (400) for file='%s', sheet='%s': %s",
            filename,
            sheet_name,
            detail,
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=detail,
        )

    if not parsed.rows and not parsed.errors:
        available_sheets: list[str] = []
        try:
            available_sheets = get_excel_sheet_names(file_bytes, filename)
        except Exception:
            pass
        sheets_info = (
            f" Available sheets: {', '.join(available_sheets)}."
            if available_sheets
            else ""
        )
        detail = (
            f"No machine rows were detected in sheet '{parsed.sheet_name}'.{sheets_info} "
            "Ensure you uploaded the Machine Master List workbook containing a table header row with 'MACHINE NAME'."
        )
        logger.warning(
            "Excel upload rejected (400) for file='%s', sheet='%s': %s",
            filename,
            sheet_name,
            detail,
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=detail,
        )

    # Pre-load existing MachineList & SubMachineList records for Sno-based matching & FK lookup
    existing_main_objs = db.query(MachineList).all()
    main_by_cat_sno_serial: dict[tuple[str, Optional[int], str], MachineList] = {}
    main_by_serial: dict[str, MachineList] = {}
    main_by_name_sno: dict[tuple[str, str, int], MachineList] = {}
    main_by_name_null_sno: dict[tuple[str, str], MachineList] = {}
    existing_db_sno_by_main: dict[str, dict[int, int]] = {}

    def _index_main_obj(obj: MachineList) -> None:
        m_key = (obj.MainMachine or "").strip().lower()
        n_key = (obj.MachineName or "").strip().lower()
        if obj.SerialNo and obj.SerialNo.strip():
            s_key = obj.SerialNo.strip().lower()
            main_by_serial[s_key] = obj
            if m_key:
                main_by_cat_sno_serial[(m_key, obj.Sno, s_key)] = obj
        if m_key and n_key:
            if obj.Sno is not None:
                main_by_name_sno[(m_key, n_key, obj.Sno)] = obj
            else:
                main_by_name_null_sno[(m_key, n_key)] = obj
        if m_key and obj.Sno is not None and not is_no_auxiliary_category(obj.MainMachine):
            existing_db_sno_by_main.setdefault(m_key, {})[obj.Sno] = obj.MachineId

    for existing_obj in existing_main_objs:
        _index_main_obj(existing_obj)

    existing_sub_objs = db.query(SubMachineList).all()
    sub_by_serial: dict[str, SubMachineList] = {}

    main_category_by_id = {
        obj.MachineId: (obj.MainMachine or "").strip().lower()
        for obj in existing_main_objs
    }

    def _index_sub_obj(obj: SubMachineList) -> None:
        if obj.SerialNo and obj.SerialNo.strip():
            sub_by_serial[obj.SerialNo.strip().lower()] = obj

    for existing_sub in existing_sub_objs:
        _index_sub_obj(existing_sub)

    def _find_matching_sub(
        row, parent_id: int, sub_category: str, sub_sno: Optional[int]
    ) -> tuple[Optional[SubMachineList], Optional[str]]:
        main_key = (row.MainMachine or "").strip().lower()
        sub_key = sub_category.strip().lower()
        name_key = (row.MachineName or "").strip().lower()
        incoming_serial = (row.SerialNo or "").strip().lower()
        candidates = []

        for obj in existing_sub_objs:
            if main_category_by_id.get(obj.MachineId) != main_key:
                continue
            if (obj.SubCategory or "").strip().lower() != sub_key:
                continue
            if obj.MachineId == parent_id and obj.Sno == sub_sno:
                candidates.append(obj)

        # Scope serial matching inside the same parent MachineId, SubCategory, and Sno.
        exact_serial = [
            obj for obj in candidates
            if incoming_serial and (obj.SerialNo or "").strip().lower() == incoming_serial
        ]
        if exact_serial:
            candidates = exact_serial
        else:
            candidates = [
                obj for obj in candidates
                if (obj.MachineName or "").strip().lower() == name_key
                and not _serials_conflict(row.SerialNo, obj.SerialNo)
            ]

        if len(candidates) > 1:
            raise ValueError(
                f"Ambiguous existing auxiliary records for Excel row "
                f"{row.row_number}, {row.MainMachine}/{sub_category}, "
                f"Sno={sub_sno}. Resolve duplicate records first."
            )

        if candidates:
            return candidates[0], "(MachineId, SubCategory, Sno, SerialNo/name)"
        return None, None

    block_sno_maps: dict[int, dict[int, int]] = {}

    warnings = [
        ExcelUploadRowIssue(
            row_number=w.row_number,
            row_type=w.row_type,
            main_machine=w.main_machine,
            sub_category=w.sub_category,
            machine_name=w.machine_name,
            machine_sr_no=w.machine_sr_no,
            serial_no=w.serial_no,
            reason=w.reason,
        )
        for w in parsed.warnings
    ]
    if fallback_sheet_warning is not None:
        warnings.insert(0, fallback_sheet_warning)

    # Separate missing-MachineName parse errors from link validation issues handled below
    errors = [
        ExcelUploadRowIssue(
            row_number=e.row_number,
            row_type=e.row_type,
            main_machine=e.main_machine,
            sub_category=e.sub_category,
            machine_name=e.machine_name,
            machine_sr_no=e.machine_sr_no,
            serial_no=e.serial_no,
            reason=e.reason,
        )
        for e in parsed.errors
        if e.machine_name is None
    ]

    inserted_main_count = 0
    inserted_sub_count = 0
    updated_main_count = 0
    updated_sub_count = 0
    skipped_main_count = sum(1 for e in errors if e.row_type == "MAIN")
    skipped_sub_count = sum(1 for e in errors if e.row_type == "SUB")

    def _find_matching_main(row) -> tuple[Optional[MachineList], Optional[str]]:
        m_key = (row.MainMachine or "").strip().lower()
        n_key = (row.MachineName or "").strip().lower()

        if row.SerialNo and m_key:
            matched_serial = main_by_cat_sno_serial.get(
                (m_key, row.Sno, row.SerialNo.strip().lower())
            )
            if matched_serial is not None:
                return matched_serial, f"(MainMachine, Sno, SerialNo '{row.SerialNo}')"

        candidate = None
        if row.Sno is not None:
            candidate = main_by_name_sno.get((m_key, n_key, row.Sno))
            reason_label = "(MainMachine, MachineName, Sno)"
        else:
            candidate = main_by_name_null_sno.get((m_key, n_key))
            reason_label = "(MainMachine, MachineName)"

        if candidate is not None and not _serials_conflict(row.SerialNo, candidate.SerialNo):
            return candidate, reason_label

        return None, None

    try:
        for row in parsed.rows:
            if row.row_type == "MAIN":
                block_map = block_sno_maps.setdefault(row.main_block_index, {})
                serial_value = row.SerialNo
                matched_main, match_reason = (
                    _find_matching_main(row) if duplicate_mode != "allow" else (None, None)
                )

                if matched_main is not None:
                    if duplicate_mode == "upsert":
                        if (
                            serial_value
                            and serial_value.lower() in main_by_serial
                            and main_by_serial[serial_value.lower()].MachineId != matched_main.MachineId
                        ):
                            serial_value = matched_main.SerialNo

                        matched_main.MainMachine = row.MainMachine
                        matched_main.Sno = row.Sno
                        matched_main.MachineName = row.MachineName
                        matched_main.Category = row.Category
                        matched_main.Model = row.Model
                        matched_main.Make = row.Make
                        matched_main.Type = row.Type
                        matched_main.SerialNo = serial_value
                        matched_main.YearOfManu = row.YearOfManu
                        matched_main.InstallDate = row.InstallDate
                        matched_main.MaxConnect = row.MaxConnect
                        matched_main.ApproxCostInr = row.ApproxCostInr
                        matched_main.UpdatedAt = func.sysdatetime()
                        db.flush()

                        updated_main_count += 1
                        _index_main_obj(matched_main)
                        main_category_by_id[matched_main.MachineId] = (
                            matched_main.MainMachine or ""
                        ).strip().lower()
                        if row.Sno is not None and not is_no_auxiliary_category(row.MainMachine):
                            block_map[row.Sno] = matched_main.MachineId
                        continue

                    if duplicate_mode == "skip":
                        skipped_main_count += 1
                        if row.Sno is not None and not is_no_auxiliary_category(row.MainMachine):
                            block_map[row.Sno] = matched_main.MachineId
                        warnings.append(
                            ExcelUploadRowIssue(
                                row_number=row.row_number,
                                row_type="MAIN",
                                main_machine=row.MainMachine,
                                machine_name=row.MachineName,
                                serial_no=serial_value,
                                reason=f"Skipped duplicate main machine matched by {match_reason}.",
                            )
                        )
                        continue

                    if duplicate_mode == "nullify_duplicate_serial" and serial_value and serial_value.lower() in main_by_serial:
                        warnings.append(
                            ExcelUploadRowIssue(
                                row_number=row.row_number,
                                row_type="MAIN",
                                main_machine=row.MainMachine,
                                machine_name=row.MachineName,
                                serial_no=serial_value,
                                reason=(
                                    f"Duplicate SerialNo '{serial_value}'; "
                                    "inserted with SerialNo=NULL."
                                ),
                            )
                        )
                        serial_value = None

                machine = MachineList(
                    MainMachine=row.MainMachine,
                    Sno=row.Sno,
                    MachineName=row.MachineName,
                    Category=row.Category,
                    Model=row.Model,
                    Make=row.Make,
                    Type=row.Type,
                    SerialNo=serial_value,
                    YearOfManu=row.YearOfManu,
                    InstallDate=row.InstallDate,
                    MaxConnect=row.MaxConnect,
                    ApproxCostInr=row.ApproxCostInr,
                )
                db.add(machine)
                db.flush()  # Populate identity MachineId inside the active transaction

                inserted_main_count += 1
                _index_main_obj(machine)
                main_category_by_id[machine.MachineId] = (
                    machine.MainMachine or ""
                ).strip().lower()
                if row.Sno is not None and not is_no_auxiliary_category(row.MainMachine):
                    block_map[row.Sno] = machine.MachineId

            else:
                # SUB row: use the explicit machine reference for FK linking;
                # use original auxiliary numbering for Sno.
                if is_no_auxiliary_category(row.MainMachine):
                    skipped_sub_count += 1
                    reason = (
                        f"Skipped auxiliary row: '{row.MainMachine}' category does not link to sub-machines."
                    )
                    logger.info("Excel row %s: %s", row.row_number, reason)
                    warnings.append(
                        ExcelUploadRowIssue(
                            row_number=row.row_number,
                            row_type="SUB",
                            main_machine=row.MainMachine,
                            sub_category=row.SubCategory,
                            machine_name=row.MachineName,
                            machine_sr_no=row.MachineSrNo,
                            serial_no=row.SerialNo,
                            reason=reason,
                        )
                    )
                    continue

                sub_sno = row.Sno
                parent_sno = sub_sno
                block_map = block_sno_maps.get(row.main_block_index, {})
                parent_machine_id: Optional[int] = None

                if parent_sno is not None:
                    parent_machine_id = block_map.get(parent_sno)

                if parent_machine_id is None and row.MainMachine and parent_sno is not None:
                    # If the current block has main rows, do not link a missing
                    # number to a different/older block in the database.
                    if not block_map:
                        db_sno_map = existing_db_sno_by_main.get(
                            row.MainMachine.strip().lower(), {}
                        )
                        parent_machine_id = db_sno_map.get(parent_sno)

                if parent_machine_id is None:
                    skipped_sub_count += 1
                    reason = (
                        f"Skipped auxiliary row: no parent machine found matching "
                        f"Sno='{parent_sno}' under '{row.MainMachine}'."
                    )
                    logger.warning("Excel row %s: %s", row.row_number, reason)
                    warnings.append(
                        ExcelUploadRowIssue(
                            row_number=row.row_number,
                            row_type="SUB",
                            main_machine=row.MainMachine,
                            sub_category=row.SubCategory,
                            machine_name=row.MachineName,
                            serial_no=row.SerialNo,
                            reason=reason,
                        )
                    )
                    continue

                serial_value = row.SerialNo
                sub_category_value = row.SubCategory or "AUXILIARY"

                matched_sub: Optional[SubMachineList] = None
                sub_match_reason: Optional[str] = None
                if duplicate_mode in {"skip", "upsert"}:
                    matched_sub, sub_match_reason = _find_matching_sub(
                        row, parent_machine_id, sub_category_value, sub_sno
                    )

                if matched_sub is not None:
                    if duplicate_mode == "upsert":
                        matched_sub.MachineId = parent_machine_id
                        matched_sub.SubCategory = sub_category_value
                        matched_sub.Sno = sub_sno
                        matched_sub.MachineName = row.MachineName
                        matched_sub.Model = row.Model
                        matched_sub.Make = row.Make
                        matched_sub.Type = row.Type
                        matched_sub.SerialNo = serial_value
                        matched_sub.YearOfManu = row.YearOfManu
                        matched_sub.InstallDate = row.InstallDate
                        matched_sub.MaxConnect = row.MaxConnect
                        matched_sub.ApproxCostInr = row.ApproxCostInr
                        matched_sub.UpdatedAt = func.sysdatetime()
                        db.flush()

                        updated_sub_count += 1
                        _index_sub_obj(matched_sub)
                        continue

                    if duplicate_mode == "skip":
                        skipped_sub_count += 1
                        warnings.append(
                            ExcelUploadRowIssue(
                                row_number=row.row_number,
                                row_type="SUB",
                                main_machine=row.MainMachine,
                                sub_category=sub_category_value,
                                machine_name=row.MachineName,
                                serial_no=serial_value,
                                reason=(
                                    f"Skipped duplicate sub-machine matched by {sub_match_reason}."
                                ),
                            )
                        )
                        continue

                if (
                    duplicate_mode == "nullify_duplicate_serial"
                    and serial_value
                    and serial_value.strip().lower() in sub_by_serial
                ):
                    warnings.append(
                        ExcelUploadRowIssue(
                            row_number=row.row_number,
                            row_type="SUB",
                            main_machine=row.MainMachine,
                            sub_category=sub_category_value,
                            machine_name=row.MachineName,
                            serial_no=serial_value,
                            reason=(
                                f"Duplicate sub-machine SerialNo '{serial_value}'; "
                                "inserted with SerialNo=NULL."
                            ),
                        )
                    )
                    serial_value = None

                sub_machine = SubMachineList(
                    MachineId=parent_machine_id,
                    SubCategory=sub_category_value,
                    Sno=sub_sno,
                    MachineName=row.MachineName,
                    Model=row.Model,
                    Make=row.Make,
                    Type=row.Type,
                    SerialNo=serial_value,
                    YearOfManu=row.YearOfManu,
                    InstallDate=row.InstallDate,
                    MaxConnect=row.MaxConnect,
                    ApproxCostInr=row.ApproxCostInr,
                )
                db.add(sub_machine)
                db.flush()
                inserted_sub_count += 1
                existing_sub_objs.append(sub_machine)
                _index_sub_obj(sub_machine)

        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Excel import rolled back due to a database uniqueness or constraint conflict "
                f"({exc.orig})."
            ),
        )
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Excel import rolled back due to a database error: {exc}",
        )

    total_parsed = len(parsed.rows) + len(errors)
    inserted_count = inserted_main_count + inserted_sub_count
    updated_count = updated_main_count + updated_sub_count
    skipped_count = skipped_main_count + skipped_sub_count + sum(
        1 for e in errors if e.row_type not in {"MAIN", "SUB"}
    )

    msg_parts = [
        f"{inserted_main_count} main machine(s) and {inserted_sub_count} sub-machine(s) inserted",
    ]
    if updated_count:
        msg_parts.append(
            f"{updated_main_count} main machine(s) and {updated_sub_count} sub-machine(s) updated"
        )
    msg_parts.append(f"{skipped_count} skipped")

    return ExcelUploadResponse(
        success=True,
        message=(
            f"Processed {total_parsed} row(s) from sheet '{parsed.sheet_name}': "
            + ", ".join(msg_parts)
            + "."
        ),
        sheet_name=parsed.sheet_name,
        total_rows_parsed=total_parsed,
        inserted_count=inserted_count,
        inserted_main_count=inserted_main_count,
        inserted_sub_count=inserted_sub_count,
        updated_count=updated_count,
        updated_main_count=updated_main_count,
        updated_sub_count=updated_sub_count,
        skipped_count=skipped_count,
        skipped_main_count=skipped_main_count,
        skipped_sub_count=skipped_sub_count,
        detected_main_machines=parsed.detected_main_machines,
        detected_sub_categories=parsed.detected_sub_categories,
        warnings=warnings,
        errors=errors,
    )


# ---------------------------------------------------------------------------
# 2. Bulk Delete Main Machines
# ---------------------------------------------------------------------------


@router.post(
    "/bulk-delete",
    response_model=MachineBulkDeleteResponse,
    status_code=status.HTTP_200_OK,
)
def bulk_delete_machines(
    payload: MachineBulkDeleteRequest,
    db: Session = Depends(get_db),
    _: User = Depends(_require_edit_machines),
) -> MachineBulkDeleteResponse:
    unique_ids = list(dict.fromkeys(payload.machine_ids))
    existing_rows = (
        db.query(MachineList.MachineId)
        .filter(MachineList.MachineId.in_(unique_ids))
        .all()
    )
    existing_ids = {row[0] for row in existing_rows}
    found_ids = [mid for mid in unique_ids if mid in existing_ids]
    not_found_ids = [mid for mid in unique_ids if mid not in existing_ids]

    if found_ids:
        try:
            db.query(SubMachineList).filter(
                SubMachineList.MachineId.in_(found_ids)
            ).delete(synchronize_session=False)
            db.query(MachineList).filter(MachineList.MachineId.in_(found_ids)).delete(
                synchronize_session=False
            )
            db.commit()
        except IntegrityError:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="One or more selected machines cannot be deleted because they are referenced by other records.",
            )

    return MachineBulkDeleteResponse(
        success=True,
        message=f"Deleted {len(found_ids)} machine(s) successfully.",
        deleted_count=len(found_ids),
        deleted_ids=found_ids,
        not_found_ids=not_found_ids,
    )


# ---------------------------------------------------------------------------
# 3. Cascading Filter APIs (Filter 1, Filter 2, Filter 3)
# ---------------------------------------------------------------------------


@router.get(
    "/main-machines",
    response_model=MainMachineFilterResponse,
    status_code=status.HTTP_200_OK,
)
def get_distinct_main_machines(
    db: Session = Depends(get_db),
    _: User = Depends(_require_view_machines),
) -> MainMachineFilterResponse:
    """Filter 1 API: Distinct MainMachine categories from dbo.MachineList."""
    rows = (
        db.query(MachineList.MainMachine)
        .filter(MachineList.MainMachine.isnot(None), MachineList.MainMachine != "")
        .distinct()
        .order_by(MachineList.MainMachine.asc())
        .all()
    )
    main_machines = [r[0] for r in rows]
    return MainMachineFilterResponse(
        success=True,
        total=len(main_machines),
        main_machines=main_machines,
    )


@router.get(
    "/by-main-machine",
    response_model=MachinesByMainResponse,
    status_code=status.HTTP_200_OK,
)
def get_machines_by_main_machine(
    main_machine: Optional[str] = Query(default=None),
    mainMachine: Optional[str] = Query(default=None),
    include_sub_machines: bool = Query(default=False),
    db: Session = Depends(get_db),
    _: User = Depends(_require_view_machines),
) -> MachinesByMainResponse:
    """
    Filter 2 API: Machines from dbo.MachineList filtered by MainMachine,
    ordered by Sno, MachineId.
    """
    effective_main = (main_machine or mainMachine or "").strip()
    query = db.query(MachineList)
    if include_sub_machines:
        query = query.options(selectinload(MachineList.sub_machines))

    applied_filter: Optional[str] = None
    if effective_main and effective_main.lower() != "all":
        applied_filter = effective_main
        query = query.filter(
            func.lower(MachineList.MainMachine) == effective_main.lower()
        )

    rows = query.order_by(*_machine_order_clauses()).all()

    counts = (
        {}
        if include_sub_machines
        else _get_sub_machine_counts(db, [m.MachineId for m in rows])
    )

    return MachinesByMainResponse(
        success=True,
        main_machine=applied_filter,
        total=len(rows),
        machines=[
            _serialize_machine(
                m,
                include_sub_machines=include_sub_machines,
                sub_machine_count=counts.get(m.MachineId, 0),
            )
            for m in rows
        ],
    )


# ---------------------------------------------------------------------------
# 4. Sub-Machine APIs (Filter 3 + CRUD)
# ---------------------------------------------------------------------------


@router.post(
    "/sub-machines/bulk-delete",
    response_model=SubMachineBulkDeleteResponse,
    status_code=status.HTTP_200_OK,
)
def bulk_delete_sub_machines(
    payload: SubMachineBulkDeleteRequest,
    db: Session = Depends(get_db),
    _: User = Depends(_require_edit_machines),
) -> SubMachineBulkDeleteResponse:
    unique_ids = list(dict.fromkeys(payload.sub_machine_ids))
    existing_rows = (
        db.query(SubMachineList.SubMachineId)
        .filter(SubMachineList.SubMachineId.in_(unique_ids))
        .all()
    )
    existing_ids = {row[0] for row in existing_rows}
    found_ids = [sid for sid in unique_ids if sid in existing_ids]
    not_found_ids = [sid for sid in unique_ids if sid not in existing_ids]

    if found_ids:
        try:
            db.query(SubMachineList).filter(
                SubMachineList.SubMachineId.in_(found_ids)
            ).delete(synchronize_session=False)
            db.commit()
        except IntegrityError:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="One or more selected sub-machines cannot be deleted because they are referenced by other records.",
            )

    return SubMachineBulkDeleteResponse(
        success=True,
        message=f"Deleted {len(found_ids)} sub-machine(s) successfully.",
        deleted_count=len(found_ids),
        deleted_ids=found_ids,
        not_found_ids=not_found_ids,
    )


def _query_sub_machines(
    db: Session,
    *,
    machine_id: Optional[int] = None,
    machine_sr_no: Optional[str] = None,
    sr_no_filter_requested: bool = False,
    sub_category: Optional[str] = None,
    search: Optional[str] = None,
    parent_machine: Optional[MachineList] = None,
) -> SubMachineListResponse:
    """
    Query dbo.SubMachineList cleanly:
    - When machine_id is provided, query by MachineId first.
    - Only fall back to MachineSrNo when MachineId has 0 linked rows, the parent is NOT a
      Utility/Assembly category, and MachineSrNo IS NOT NULL (non-empty).
    - Return an empty list cleanly for Utility/Assembly or NULL MachineSrNo instead of
      matching unrelated NULL rows.
    """
    base_query = db.query(SubMachineList)
    distinct_sub_cats_query = db.query(SubMachineList.SubCategory).filter(
        SubMachineList.SubCategory.isnot(None),
        SubMachineList.SubCategory != "",
    )

    if machine_id is not None:
        if parent_machine is None:
            parent_machine = (
                db.query(MachineList)
                .filter(MachineList.MachineId == machine_id)
                .first()
            )
        if parent_machine is None:
            return SubMachineListResponse(
                success=True,
                total=0,
                machine_id=machine_id,
                sub_categories=[],
                sub_machines=[],
            )

        has_direct_links = (
            db.query(SubMachineList.SubMachineId)
            .filter(SubMachineList.MachineId == machine_id)
            .first()
            is not None
        )

        if has_direct_links:
            base_query = base_query.filter(SubMachineList.MachineId == machine_id)
            distinct_sub_cats_query = distinct_sub_cats_query.filter(
                SubMachineList.MachineId == machine_id
            )
        else:
            # Utility & Assembly machines do not have auxiliaries; never match NULL MachineSrNo
            if is_no_auxiliary_category(parent_machine.MainMachine):
                return SubMachineListResponse(
                    success=True,
                    total=0,
                    machine_id=machine_id,
                    sub_categories=[],
                    sub_machines=[],
                )

            fallback_sno = (
                _parse_positive_int(machine_sr_no)
                if machine_sr_no is not None
                else parent_machine.Sno
            )
            if fallback_sno is None:
                return SubMachineListResponse(
                    success=True,
                    total=0,
                    machine_id=machine_id,
                    sub_categories=[],
                    sub_machines=[],
                )

            sno_filter = (
                SubMachineList.Sno.isnot(None),
                SubMachineList.Sno == fallback_sno,
            )
            base_query = base_query.filter(*sno_filter)
            distinct_sub_cats_query = distinct_sub_cats_query.filter(*sno_filter)

    elif sr_no_filter_requested:
        cleaned_sno = _parse_positive_int(machine_sr_no)
        if cleaned_sno is None:
            return SubMachineListResponse(
                success=True,
                total=0,
                machine_id=None,
                sub_categories=[],
                sub_machines=[],
            )
        sno_filter = (
            SubMachineList.Sno.isnot(None),
            SubMachineList.Sno == cleaned_sno,
        )
        base_query = base_query.filter(*sno_filter)
        distinct_sub_cats_query = distinct_sub_cats_query.filter(*sno_filter)

    sub_categories = [
        r[0]
        for r in distinct_sub_cats_query.distinct()
        .order_by(SubMachineList.SubCategory.asc())
        .all()
    ]

    query = base_query
    if sub_category and sub_category.strip() and sub_category.strip().lower() != "all":
        query = query.filter(
            func.lower(SubMachineList.SubCategory) == sub_category.strip().lower()
        )

    if search and search.strip():
        pattern = f"%{search.strip()}%"
        query = query.filter(
            or_(
                SubMachineList.MachineName.ilike(pattern),
                SubMachineList.SubCategory.ilike(pattern),
                SubMachineList.Model.ilike(pattern),
                SubMachineList.Make.ilike(pattern),
                SubMachineList.SerialNo.ilike(pattern),
            )
        )

    rows = query.order_by(*_sub_machine_order_clauses()).all()
    return SubMachineListResponse(
        success=True,
        total=len(rows),
        machine_id=machine_id,
        sub_categories=sub_categories,
        sub_machines=[_serialize_sub_machine(s) for s in rows],
    )


@router.get(
    "/sub-machines",
    response_model=SubMachineListResponse,
    status_code=status.HTTP_200_OK,
)
def get_sub_machines(
    machine_id: Optional[int] = Query(default=None, ge=1),
    machineId: Optional[int] = Query(default=None, ge=1),
    machine_sr_no: Optional[str] = Query(default=None),
    machineSrNo: Optional[str] = Query(default=None),
    sub_category: Optional[str] = Query(default=None),
    subCategory: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(_require_view_machines),
) -> SubMachineListResponse:
    """Filter 3 API: Sub-machines from dbo.SubMachineList filtered by MachineId (with safe non-null MachineSrNo fallback) and optional SubCategory."""
    effective_machine_id = machine_id if machine_id is not None else machineId
    sr_param_passed = machine_sr_no is not None or machineSrNo is not None
    effective_sr_no = machine_sr_no if machine_sr_no is not None else machineSrNo
    effective_sub_cat = sub_category if sub_category is not None else subCategory
    return _query_sub_machines(
        db,
        machine_id=effective_machine_id,
        machine_sr_no=effective_sr_no,
        sr_no_filter_requested=sr_param_passed,
        sub_category=effective_sub_cat,
        search=search,
    )


@router.post(
    "/sub-machines",
    response_model=SubMachineMutationResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_sub_machine(
    payload: SubMachineCreate,
    db: Session = Depends(get_db),
    _: User = Depends(_require_add_machines),
) -> SubMachineMutationResponse:
    _get_machine_or_404(db, payload.MachineId)

    sub_machine = SubMachineList(
        MachineId=payload.MachineId,
        SubCategory=payload.SubCategory,
        Sno=payload.Sno,
        MachineName=payload.MachineName,
        Model=payload.Model,
        Make=payload.Make,
        Type=payload.Type,
        SerialNo=payload.SerialNo,
        YearOfManu=payload.YearOfManu,
        InstallDate=payload.InstallDate,
        MaxConnect=payload.MaxConnect,
        ApproxCostInr=payload.ApproxCostInr,
    )
    db.add(sub_machine)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Sub-machine could not be created due to a database constraint violation.",
        )

    db.refresh(sub_machine)
    return SubMachineMutationResponse(
        success=True,
        message=f"Sub-machine '{sub_machine.MachineName}' created successfully.",
        sub_machine=_serialize_sub_machine(sub_machine),
    )


@router.get(
    "/sub-machines/{sub_machine_id}",
    response_model=SubMachineSingleResponse,
    status_code=status.HTTP_200_OK,
)
def get_sub_machine(
    sub_machine_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(_require_view_machines),
) -> SubMachineSingleResponse:
    sub_machine = _get_sub_machine_or_404(db, sub_machine_id)
    return SubMachineSingleResponse(
        success=True,
        sub_machine=_serialize_sub_machine(sub_machine),
    )


@router.put(
    "/sub-machines/{sub_machine_id}",
    response_model=SubMachineMutationResponse,
    status_code=status.HTTP_200_OK,
)
def update_sub_machine(
    sub_machine_id: int,
    payload: SubMachineUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(_require_edit_machines),
) -> SubMachineMutationResponse:
    sub_machine = _get_sub_machine_or_404(db, sub_machine_id)
    fields_set = payload.model_fields_set

    if "MachineId" in fields_set and payload.MachineId is not None:
        _get_machine_or_404(db, payload.MachineId)
        sub_machine.MachineId = payload.MachineId

    updatable_fields = (
        "SubCategory",
        "Sno",
        "MachineName",
        "Model",
        "Make",
        "Type",
        "SerialNo",
        "YearOfManu",
        "InstallDate",
        "MaxConnect",
        "ApproxCostInr",
    )
    for field_name in updatable_fields:
        if field_name in fields_set:
            value = getattr(payload, field_name)
            if field_name in {"SubCategory", "MachineName"} and value is None:
                continue
            setattr(sub_machine, field_name, value)

    sub_machine.UpdatedAt = func.sysdatetime()

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Update conflicts with a database constraint.",
        )

    db.refresh(sub_machine)
    return SubMachineMutationResponse(
        success=True,
        message=f"Sub-machine '{sub_machine.MachineName}' updated successfully.",
        sub_machine=_serialize_sub_machine(sub_machine),
    )


@router.delete(
    "/sub-machines/{sub_machine_id}",
    response_model=SubMachineDeleteResponse,
    status_code=status.HTTP_200_OK,
)
def delete_sub_machine(
    sub_machine_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(_require_edit_machines),
) -> SubMachineDeleteResponse:
    sub_machine = _get_sub_machine_or_404(db, sub_machine_id)
    name = sub_machine.MachineName

    try:
        db.delete(sub_machine)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot delete sub-machine '{name}' because it is referenced by other records.",
        )

    return SubMachineDeleteResponse(
        success=True,
        message=f"Sub-machine '{name}' deleted successfully.",
        deletedSubMachineId=sub_machine_id,
    )


# ---------------------------------------------------------------------------
# 5. Main Machine CRUD & Nested Sub-Machine Endpoints
# ---------------------------------------------------------------------------


@router.get("", response_model=MachineListResponse, status_code=status.HTTP_200_OK)
@router.get(
    "/",
    response_model=MachineListResponse,
    status_code=status.HTTP_200_OK,
    include_in_schema=False,
)
def get_machines(
    search: Optional[str] = Query(default=None),
    main_machine: Optional[str] = Query(default=None),
    mainMachine: Optional[str] = Query(default=None),
    equipmentType: Optional[str] = Query(default=None),
    category: Optional[str] = Query(default=None),
    make: Optional[str] = Query(default=None),
    include_sub_machines: bool = Query(default=True),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
    db: Session = Depends(get_db),
    _: User = Depends(_require_view_machines),
) -> MachineListResponse:
    query = db.query(MachineList)
    if include_sub_machines:
        query = query.options(selectinload(MachineList.sub_machines))

    if search and search.strip():
        pattern = f"%{search.strip()}%"
        query = query.filter(
            or_(
                MachineList.MachineName.ilike(pattern),
                MachineList.MainMachine.ilike(pattern),
                MachineList.Model.ilike(pattern),
                MachineList.Make.ilike(pattern),
                MachineList.SerialNo.ilike(pattern),
            )
        )

    effective_main_machine = main_machine or mainMachine or equipmentType
    has_main_filter = bool(
        effective_main_machine
        and effective_main_machine.strip()
        and effective_main_machine.strip().lower() != "all"
    )
    if has_main_filter and effective_main_machine is not None:
        query = query.filter(
            func.lower(MachineList.MainMachine)
            == effective_main_machine.strip().lower()
        )

    if category and category.strip() and category.strip().lower() != "all":
        query = query.filter(
            func.lower(MachineList.Category) == category.strip().lower()
        )

    if make and make.strip() and make.strip().lower() != "all":
        query = query.filter(func.lower(MachineList.Make) == make.strip().lower())

    total = int(query.count())
    total_pages = math.ceil(total / page_size) if total > 0 else 1
    offset = (page - 1) * page_size

    order_clauses = (
        _machine_order_clauses()
        if has_main_filter
        else (MachineList.MainMachine.asc(), *_machine_order_clauses())
    )
    rows = query.order_by(*order_clauses).offset(offset).limit(page_size).all()

    counts = (
        {}
        if include_sub_machines
        else _get_sub_machine_counts(db, [m.MachineId for m in rows])
    )

    distinct_main = [
        r[0]
        for r in db.query(MachineList.MainMachine)
        .filter(MachineList.MainMachine.isnot(None), MachineList.MainMachine != "")
        .distinct()
        .order_by(MachineList.MainMachine.asc())
        .all()
    ]
    distinct_categories = [
        r[0]
        for r in db.query(MachineList.Category)
        .filter(MachineList.Category.isnot(None), MachineList.Category != "")
        .distinct()
        .order_by(MachineList.Category.asc())
        .all()
    ]
    distinct_makes = [
        r[0]
        for r in db.query(MachineList.Make)
        .filter(MachineList.Make.isnot(None), MachineList.Make != "")
        .distinct()
        .order_by(MachineList.Make.asc())
        .all()
    ]
    distinct_sub_categories = [
        r[0]
        for r in db.query(SubMachineList.SubCategory)
        .filter(
            SubMachineList.SubCategory.isnot(None),
            SubMachineList.SubCategory != "",
        )
        .distinct()
        .order_by(SubMachineList.SubCategory.asc())
        .all()
    ]

    return MachineListResponse(
        success=True,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
        machines=[
            _serialize_machine(
                m,
                include_sub_machines=include_sub_machines,
                sub_machine_count=counts.get(m.MachineId, 0),
            )
            for m in rows
        ],
        filters=MachineFilterOptions(
            main_machines=distinct_main,
            categories=distinct_categories,
            makes=distinct_makes,
            sub_categories=distinct_sub_categories,
        ),
    )


@router.post(
    "",
    response_model=MachineMutationResponse,
    status_code=status.HTTP_201_CREATED,
)
@router.post(
    "/",
    response_model=MachineMutationResponse,
    status_code=status.HTTP_201_CREATED,
    include_in_schema=False,
)
def create_machine(
    payload: MachineCreate,
    db: Session = Depends(get_db),
    _: User = Depends(_require_add_machines),
) -> MachineMutationResponse:
    _check_machine_serial_unique(db, payload.SerialNo)

    machine = MachineList(
        MainMachine=payload.MainMachine,
        Sno=payload.Sno,
        MachineName=payload.MachineName,
        Category=payload.Category,
        Model=payload.Model,
        Make=payload.Make,
        Type=payload.Type,
        SerialNo=payload.SerialNo,
        YearOfManu=payload.YearOfManu,
        InstallDate=payload.InstallDate,
        MaxConnect=payload.MaxConnect,
        ApproxCostInr=payload.ApproxCostInr,
    )

    db.add(machine)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Machine could not be created due to a duplicate SerialNo or constraint violation.",
        )

    db.refresh(machine)
    return MachineMutationResponse(
        success=True,
        message=f"Machine '{machine.MachineName}' created successfully.",
        machine=_serialize_machine(machine, include_sub_machines=True),
    )


@router.get(
    "/{machine_id}/sub-machines",
    response_model=SubMachineListResponse,
    status_code=status.HTTP_200_OK,
)
def get_machine_sub_machines(
    machine_id: int,
    sub_category: Optional[str] = Query(default=None),
    subCategory: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(_require_view_machines),
) -> SubMachineListResponse:
    """Filter 3 API (nested route): Sub-machines for a specific MachineId (with safe non-null MachineSrNo fallback) and optional SubCategory."""
    parent_machine = _get_machine_or_404(db, machine_id)
    effective_sub_cat = sub_category if sub_category is not None else subCategory
    return _query_sub_machines(
        db,
        machine_id=machine_id,
        sub_category=effective_sub_cat,
        search=search,
        parent_machine=parent_machine,
    )


@router.post(
    "/{machine_id}/sub-machines",
    response_model=SubMachineMutationResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_machine_sub_machine(
    machine_id: int,
    payload: SubMachineNestedCreate,
    db: Session = Depends(get_db),
    _: User = Depends(_require_add_machines),
) -> SubMachineMutationResponse:
    parent = _get_machine_or_404(db, machine_id)

    sub_machine = SubMachineList(
        MachineId=parent.MachineId,
        SubCategory=payload.SubCategory,
        Sno=payload.Sno if payload.Sno is not None else parent.Sno,
        MachineName=payload.MachineName,
        Model=payload.Model,
        Make=payload.Make,
        Type=payload.Type,
        SerialNo=payload.SerialNo,
        YearOfManu=payload.YearOfManu,
        InstallDate=payload.InstallDate,
        MaxConnect=payload.MaxConnect,
        ApproxCostInr=payload.ApproxCostInr,
    )
    db.add(sub_machine)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Sub-machine could not be created due to a database constraint violation.",
        )

    db.refresh(sub_machine)
    return SubMachineMutationResponse(
        success=True,
        message=f"Sub-machine '{sub_machine.MachineName}' created successfully.",
        sub_machine=_serialize_sub_machine(sub_machine),
    )


def _build_history_card_machine_name_no(machine: MachineList) -> str:
    serial = (machine.SerialNo or "").strip()
    if serial:
        suffix = serial
    elif machine.Sno is not None:
        suffix = f"SR No: {machine.Sno}"
    else:
        suffix = str(machine.MachineId)
    return f"{machine.MachineName} / {suffix}"


@router.get(
    "/{machine_id}/history-card",
    response_model=MachineHistoryCardResponse,
    status_code=status.HTTP_200_OK,
)
def get_machine_history_card(
    machine_id: int,
    sub_machine_id: Optional[int] = Query(default=None, ge=1),
    subMachineId: Optional[int] = Query(default=None, ge=1),
    from_date: Optional[date] = Query(default=None),
    fromDate: Optional[date] = Query(default=None),
    to_date: Optional[date] = Query(default=None),
    toDate: Optional[date] = Query(default=None),
    search: Optional[str] = Query(default=None),
    sort_order: Literal["asc", "desc"] = Query(default="asc"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
    db: Session = Depends(get_db),
    _: User = Depends(_require_view_machines),
) -> MachineHistoryCardResponse:
    """Read-only Machine History Card (STD/MNT/F07) backed by dbo.vw_MachineHistoryCard."""
    machine = _get_machine_or_404(db, machine_id)

    effective_sub_id = sub_machine_id if sub_machine_id is not None else subMachineId
    effective_from = from_date if from_date is not None else fromDate
    effective_to = to_date if to_date is not None else toDate

    dialect_name = db.bind.dialect.name if db.bind is not None else "mssql"
    view_ref = "dbo.vw_MachineHistoryCard" if dialect_name == "mssql" else "vw_MachineHistoryCard"

    where_clauses = ["MachineId = :machine_id"]
    params: dict = {"machine_id": machine.MachineId}

    if effective_sub_id is not None:
        where_clauses.append("SubMachineId = :sub_machine_id")
        params["sub_machine_id"] = effective_sub_id

    if effective_from is not None:
        where_clauses.append("history_date >= :from_date")
        params["from_date"] = effective_from

    if effective_to is not None:
        where_clauses.append("history_date <= :to_date")
        params["to_date"] = effective_to

    if search and search.strip():
        where_clauses.append(
            "("
            "LOWER(COALESCE(problem, '')) LIKE :search "
            "OR LOWER(COALESCE(corrective_action, '')) LIKE :search "
            "OR LOWER(COALESCE(root_cause, '')) LIKE :search "
            "OR LOWER(COALESCE(preventive_action, '')) LIKE :search "
            "OR LOWER(COALESCE(spare_used, '')) LIKE :search "
            "OR LOWER(COALESCE(reported_by, '')) LIKE :search "
            "OR LOWER(COALESCE(attended_by, '')) LIKE :search "
            "OR LOWER(COALESCE(breakdown_code, '')) LIKE :search "
            "OR LOWER(COALESCE(rca_code, '')) LIKE :search"
            ")"
        )
        params["search"] = f"%{search.strip().lower()}%"

    where_sql = " AND ".join(where_clauses)
    order_dir = "DESC" if sort_order == "desc" else "ASC"
    offset = (page - 1) * page_size

    count_sql = f"SELECT COUNT(*) FROM {view_ref} WHERE {where_sql}"
    if dialect_name == "mssql":
        data_sql = (
            f"SELECT * FROM {view_ref} WHERE {where_sql} "
            f"ORDER BY s_no {order_dir} "
            f"OFFSET :offset ROWS FETCH NEXT :page_size ROWS ONLY"
        )
    else:
        data_sql = (
            f"SELECT * FROM {view_ref} WHERE {where_sql} "
            f"ORDER BY s_no {order_dir} "
            f"LIMIT :page_size OFFSET :offset"
        )

    try:
        total = int(db.execute(text(count_sql), params).scalar() or 0)
        page_params = {**params, "offset": offset, "page_size": page_size}
        rows = db.execute(text(data_sql), page_params).mappings().all()
    except (ProgrammingError, OperationalError) as exc:
        err_text = str(exc).lower()
        if "vw_machinehistorycard" in err_text and (
            "invalid object name" in err_text or "no such table" in err_text
        ):
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=(
                    "SQL view 'dbo.vw_MachineHistoryCard' was not found in the database. "
                    "Please execute the CREATE OR ALTER VIEW dbo.vw_MachineHistoryCard script in SankoMainDB first."
                ),
            )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to query Machine History Card view: {exc}",
        )

    total_pages = math.ceil(total / page_size) if total > 0 else 1
    items = [MachineHistoryCardItem(**dict(row)) for row in rows]

    return MachineHistoryCardResponse(
        success=True,
        format_no="STD/MNT/F07",
        revision_no="00",
        revision_date="2018-11-18",
        MachineId=machine.MachineId,
        MainMachine=machine.MainMachine,
        MachineName=machine.MachineName,
        MachineSerialNo=machine.SerialNo,
        machine_name_no=_build_history_card_machine_name_no(machine),
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
        items=items,
    )


@router.get(
    "/{machine_id}",
    response_model=MachineSingleResponse,
    status_code=status.HTTP_200_OK,
)
def get_machine(
    machine_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(_require_view_machines),
) -> MachineSingleResponse:
    machine = _get_machine_or_404(db, machine_id, load_sub_machines=True)
    return MachineSingleResponse(
        success=True,
        machine=_serialize_machine(machine, include_sub_machines=True),
    )


@router.put(
    "/{machine_id}",
    response_model=MachineMutationResponse,
    status_code=status.HTTP_200_OK,
)
def update_machine(
    machine_id: int,
    payload: MachineUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(_require_edit_machines),
) -> MachineMutationResponse:
    machine = _get_machine_or_404(db, machine_id, load_sub_machines=True)
    fields_set = payload.model_fields_set

    if "SerialNo" in fields_set:
        _check_machine_serial_unique(db, payload.SerialNo, exclude_machine_id=machine_id)
        machine.SerialNo = payload.SerialNo

    updatable_fields = (
        "MainMachine",
        "Sno",
        "MachineName",
        "Category",
        "Model",
        "Make",
        "Type",
        "YearOfManu",
        "InstallDate",
        "MaxConnect",
        "ApproxCostInr",
    )
    for field_name in updatable_fields:
        if field_name in fields_set:
            value = getattr(payload, field_name)
            if field_name in {"MainMachine", "MachineName"} and value is None:
                continue
            setattr(machine, field_name, value)

    machine.UpdatedAt = func.sysdatetime()

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Update conflicts with an existing unique SerialNo or database constraint.",
        )

    db.refresh(machine)
    return MachineMutationResponse(
        success=True,
        message=f"Machine '{machine.MachineName}' updated successfully.",
        machine=_serialize_machine(machine, include_sub_machines=True),
    )


@router.delete(
    "/{machine_id}",
    response_model=MachineDeleteResponse,
    status_code=status.HTTP_200_OK,
)
def delete_machine(
    machine_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(_require_edit_machines),
) -> MachineDeleteResponse:
    machine = _get_machine_or_404(db, machine_id)
    machine_name = machine.MachineName

    try:
        db.delete(machine)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot delete machine '{machine_name}' because it is referenced by other records.",
        )

    return MachineDeleteResponse(
        success=True,
        message=f"Machine '{machine_name}' deleted successfully.",
        deletedMachineId=machine_id,
    )
