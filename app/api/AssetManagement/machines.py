import math
from typing import Literal, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import require_permission
from app.models.machine import MachineList
from app.models.user import User
from app.schemas.machine import (
    ExcelUploadResponse,
    ExcelUploadRowIssue,
    MachineBulkDeleteRequest,
    MachineBulkDeleteResponse,
    MachineCreate,
    MachineDeleteResponse,
    MachineFilterOptions,
    MachineListResponse,
    MachineMutationResponse,
    MachineOut,
    MachineSingleResponse,
    MachineUpdate,
)
from app.utils.machine_excel_parser import parse_machine_excel

router = APIRouter(prefix="/api/machines", tags=["Machine Master"])

_require_view_machines = require_permission("machines.view_status")
_require_add_machines = require_permission("machines.add")
_require_edit_machines = require_permission("machines.edit")


def _serialize_machine(machine: MachineList) -> MachineOut:
    return MachineOut(
        MachineId=machine.MachineId,
        MainMachine=machine.MainMachine,
        Sno=machine.Sno,
        MachineName=machine.MachineName,
        Category=machine.Category,
        MachineSrNo=machine.MachineSrNo,
        Model=machine.Model,
        Make=machine.Make,
        Type=machine.Type,
        SerialNo=machine.SerialNo,
        YearOfManu=machine.YearOfManu,
        InstalLDate=machine.InstalLDate,
        MaxConnect=machine.MaxConnect,
        ApproxCostInr=(
            float(machine.ApproxCostInr)
            if machine.ApproxCostInr is not None
            else None
        ),
        CreatedAt=machine.CreatedAt,
        UpdatedAt=machine.UpdatedAt,
    )


def _get_machine_or_404(db: Session, machine_id: int) -> MachineList:
    machine = (
        db.query(MachineList).filter(MachineList.MachineId == machine_id).first()
    )
    if machine is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Machine with ID {machine_id} not found.",
        )
    return machine


def _check_serial_unique(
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


@router.post(
    "/upload-excel",
    response_model=ExcelUploadResponse,
    status_code=status.HTTP_200_OK,
)
async def upload_machines_excel(
    file: UploadFile = File(...),
    sheet_name: Optional[str] = Query(default=None),
    duplicate_mode: Literal["skip", "nullify_duplicate_serial"] = Query(
        default="skip",
        description=(
            "'skip' skips rows whose non-empty SerialNo duplicates an existing record or earlier row; "
            "'nullify_duplicate_serial' inserts the row with SerialNo set to NULL and logs a warning."
        ),
    ),
    db: Session = Depends(get_db),
    _: User = Depends(_require_add_machines),
) -> ExcelUploadResponse:
    filename = file.filename or ""
    if not filename.lower().endswith((".xlsx", ".xls", ".xlsm")):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid file type. Please upload an Excel file (.xlsx or .xls).",
        )

    file_bytes = await file.read()
    if not file_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded Excel file is empty.",
        )

    try:
        parsed = parse_machine_excel(
            file_bytes=file_bytes,
            filename=filename,
            requested_sheet=sheet_name,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unable to parse Excel file: {exc}",
        )

    if not parsed.rows and not parsed.errors:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No machine rows were detected in the uploaded Excel sheet.",
        )

    existing_serial_rows = (
        db.query(MachineList.SerialNo)
        .filter(MachineList.SerialNo.isnot(None), MachineList.SerialNo != "")
        .all()
    )
    existing_serials = {row[0].strip().lower() for row in existing_serial_rows if row[0]}
    seen_file_serials: set[str] = set()

    warnings = [
        ExcelUploadRowIssue(
            row_number=w.row_number,
            main_machine=w.main_machine,
            machine_name=w.machine_name,
            serial_no=w.serial_no,
            reason=w.reason,
        )
        for w in parsed.warnings
    ]
    errors = [
        ExcelUploadRowIssue(
            row_number=e.row_number,
            main_machine=e.main_machine,
            machine_name=e.machine_name,
            serial_no=e.serial_no,
            reason=e.reason,
        )
        for e in parsed.errors
    ]

    records_to_insert: list[MachineList] = []
    skipped_count = len(errors)

    for row in parsed.rows:
        serial_value = row.SerialNo
        if serial_value:
            serial_key = serial_value.lower()
            in_db = serial_key in existing_serials
            in_file = serial_key in seen_file_serials

            if in_db or in_file:
                dup_source = (
                    "already exists in dbo.MachineList"
                    if in_db
                    else "appeared earlier in this uploaded file"
                )
                if duplicate_mode == "skip":
                    skipped_count += 1
                    warnings.append(
                        ExcelUploadRowIssue(
                            row_number=row.row_number,
                            main_machine=row.MainMachine,
                            machine_name=row.MachineName,
                            serial_no=serial_value,
                            reason=f"Skipped duplicate SerialNo '{serial_value}' ({dup_source}).",
                        )
                    )
                    continue
                else:
                    warnings.append(
                        ExcelUploadRowIssue(
                            row_number=row.row_number,
                            main_machine=row.MainMachine,
                            machine_name=row.MachineName,
                            serial_no=serial_value,
                            reason=(
                                f"Duplicate SerialNo '{serial_value}' ({dup_source}); "
                                "inserted with SerialNo=NULL."
                            ),
                        )
                    )
                    serial_value = None
            else:
                seen_file_serials.add(serial_key)

        records_to_insert.append(
            MachineList(
                MainMachine=row.MainMachine,
                Sno=row.Sno,
                MachineName=row.MachineName,
                Category=row.Category,
                MachineSrNo=row.MachineSrNo,
                Model=row.Model,
                Make=row.Make,
                Type=row.Type,
                SerialNo=serial_value,
                YearOfManu=row.YearOfManu,
                InstalLDate=row.InstalLDate,
                MaxConnect=row.MaxConnect,
                ApproxCostInr=row.ApproxCostInr,
            )
        )

    if records_to_insert:
        try:
            db.add_all(records_to_insert)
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
    inserted_count = len(records_to_insert)

    return ExcelUploadResponse(
        success=True,
        message=(
            f"Processed {total_parsed} row(s) from sheet '{parsed.sheet_name}': "
            f"{inserted_count} inserted, {skipped_count} skipped."
        ),
        sheet_name=parsed.sheet_name,
        total_rows_parsed=total_parsed,
        inserted_count=inserted_count,
        skipped_count=skipped_count,
        detected_main_machines=parsed.detected_main_machines,
        warnings=warnings,
        errors=errors,
    )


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
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
    db: Session = Depends(get_db),
    _: User = Depends(_require_view_machines),
) -> MachineListResponse:
    query = db.query(MachineList)

    if search and search.strip():
        pattern = f"%{search.strip()}%"
        query = query.filter(
            or_(
                MachineList.MachineName.ilike(pattern),
                MachineList.MainMachine.ilike(pattern),
                MachineList.Model.ilike(pattern),
                MachineList.Make.ilike(pattern),
                MachineList.SerialNo.ilike(pattern),
                MachineList.MachineSrNo.ilike(pattern),
            )
        )

    effective_main_machine = main_machine or mainMachine or equipmentType
    if effective_main_machine and effective_main_machine.strip() and effective_main_machine.strip().lower() != "all":
        query = query.filter(
            func.lower(MachineList.MainMachine) == effective_main_machine.strip().lower()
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

    rows = (
        query.order_by(MachineList.MachineId.asc())
        .offset(offset)
        .limit(page_size)
        .all()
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

    return MachineListResponse(
        success=True,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
        machines=[_serialize_machine(m) for m in rows],
        filters=MachineFilterOptions(
            main_machines=distinct_main,
            categories=distinct_categories,
            makes=distinct_makes,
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
    _check_serial_unique(db, payload.SerialNo)

    machine = MachineList(
        MainMachine=payload.MainMachine,
        Sno=payload.Sno,
        MachineName=payload.MachineName,
        Category=payload.Category,
        MachineSrNo=payload.MachineSrNo,
        Model=payload.Model,
        Make=payload.Make,
        Type=payload.Type,
        SerialNo=payload.SerialNo,
        YearOfManu=payload.YearOfManu,
        InstalLDate=payload.InstalLDate,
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
        machine=_serialize_machine(machine),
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
    machine = _get_machine_or_404(db, machine_id)
    return MachineSingleResponse(
        success=True,
        machine=_serialize_machine(machine),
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
    machine = _get_machine_or_404(db, machine_id)
    fields_set = payload.model_fields_set

    if "SerialNo" in fields_set:
        _check_serial_unique(db, payload.SerialNo, exclude_machine_id=machine_id)
        machine.SerialNo = payload.SerialNo

    updatable_fields = (
        "MainMachine",
        "Sno",
        "MachineName",
        "Category",
        "MachineSrNo",
        "Model",
        "Make",
        "Type",
        "YearOfManu",
        "InstalLDate",
        "MaxConnect",
        "ApproxCostInr",
    )
    for field_name in updatable_fields:
        if field_name in fields_set:
            value = getattr(payload, field_name)
            if field_name == "MachineName" and value is None:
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
        machine=_serialize_machine(machine),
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
