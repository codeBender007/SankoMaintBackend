from datetime import date
import secrets
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_
from sqlalchemy.orm import Session, joinedload

from app.core.database import get_db
from app.core.security import get_current_user
from app.models.machine.machine import MachineList, SubMachineList
from app.models.machine.pm import AuxiliaryPMCheckSheet, DailyPMCheckSheet, PMCheckSheet
from app.models.machine.qr_code import MachineQRCode
from app.models.user import User
from app.schemas.machine.qr_code import (
    MachineQRAuxCheckSheetItem,
    MachineQRAuxiliaryInfo,
    MachineQRCheckSheetItem,
    MachineQRGenerateRequest,
    MachineQRGenerateResponse,
    MachineQRListResponse,
    MachineQRMachineInfo,
    MachineQROut,
    MachineQRScanResponse,
)

router = APIRouter(
    prefix="/api/machine-qr",
    tags=["Machine QR Codes"],
)


def _role_name_lower(user: User) -> str:
    return (user.role.role_name or "").strip().lower() if user.role else ""


def _require_qr_generator(
    current_user: User = Depends(get_current_user),
) -> User:
    """Allow Admin and Maintenance Engineer ONLY to generate Machine QR codes."""
    role_lower = _role_name_lower(current_user)
    is_admin = bool(current_user.role and (role_lower == "admin" or bool(current_user.role.is_protected)))
    is_maint_eng = role_lower in {"engineer", "maintenance engineer"}
    if is_admin or is_maint_eng:
        return current_user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Only Admin or Maintenance Engineer can generate Machine QR codes.",
    )


def _generate_unique_qr_token(db: Session) -> str:
    for _ in range(10):
        candidate = f"SK-QR-{secrets.token_hex(4).upper()}"
        exists = (
            db.query(MachineQRCode.qr_id)
            .filter(MachineQRCode.qr_token == candidate)
            .first()
        )
        if exists is None:
            return candidate
    raise HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail="Unable to generate a unique QR token.",
    )


def _serialize_qr(record: MachineQRCode) -> MachineQROut:
    machine = record.machine
    sub_machine = record.sub_machine
    machine_sr_no = str(machine.Sno) if (machine and machine.Sno is not None) else None
    return MachineQROut(
        qr_id=record.qr_id,
        qr_token=record.qr_token,
        machine_id=record.machine_id,
        category=machine.MainMachine if machine else "",
        machine_name=machine.MachineName if machine else "",
        machine_sr_no=machine_sr_no,
        sub_machine_id=record.sub_machine_id,
        sub_machine_name=sub_machine.MachineName if sub_machine else None,
        sub_category=sub_machine.SubCategory if sub_machine else None,
        qr_label=record.qr_label,
        is_active=bool(record.is_active),
        created_by_user_id=record.created_by_user_id,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


def _base_qr_query(db: Session):
    return db.query(MachineQRCode).options(
        joinedload(MachineQRCode.machine),
        joinedload(MachineQRCode.sub_machine),
    )


@router.post(
    "/generate",
    response_model=MachineQRGenerateResponse,
    status_code=status.HTTP_200_OK,
)
def generate_machine_qr(
    payload: MachineQRGenerateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_qr_generator),
) -> MachineQRGenerateResponse:
    machine = (
        db.query(MachineList)
        .filter(MachineList.MachineId == payload.machine_id)
        .first()
    )
    if machine is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Machine with ID {payload.machine_id} not found.",
        )

    sub_machine: Optional[SubMachineList] = None
    if payload.sub_machine_id is not None:
        sub_machine = (
            db.query(SubMachineList)
            .filter(SubMachineList.SubMachineId == payload.sub_machine_id)
            .first()
        )
        if sub_machine is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Sub-machine with ID {payload.sub_machine_id} not found.",
            )
        if sub_machine.MachineId is not None and sub_machine.MachineId != machine.MachineId:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Sub-machine {payload.sub_machine_id} does not belong to MachineId {payload.machine_id}.",
            )

    existing_query = _base_qr_query(db).filter(
        MachineQRCode.machine_id == machine.MachineId,
        MachineQRCode.is_active == True,
    )
    if sub_machine is None:
        existing_query = existing_query.filter(MachineQRCode.sub_machine_id.is_(None))
    else:
        existing_query = existing_query.filter(
            MachineQRCode.sub_machine_id == sub_machine.SubMachineId
        )

    existing = existing_query.order_by(MachineQRCode.qr_id.desc()).first()
    if existing is not None:
        qr_out = _serialize_qr(existing)
        return MachineQRGenerateResponse(
            success=True,
            created=False,
            message=f"Active QR code '{qr_out.qr_token}' already exists.",
            qr_id=qr_out.qr_id,
            qr_token=qr_out.qr_token,
            machine_id=qr_out.machine_id,
            category=qr_out.category,
            machine_name=qr_out.machine_name,
            machine_sr_no=qr_out.machine_sr_no,
            sub_machine_id=qr_out.sub_machine_id,
            qr_label=qr_out.qr_label,
            is_active=qr_out.is_active,
            qr=qr_out,
        )

    qr_token = _generate_unique_qr_token(db)
    default_label = (
        f"{machine.MachineName} - {sub_machine.MachineName}"
        if sub_machine is not None
        else machine.MachineName
    )
    qr_label = (payload.qr_label or default_label)[:200]

    new_qr = MachineQRCode(
        qr_token=qr_token,
        machine_id=machine.MachineId,
        sub_machine_id=sub_machine.SubMachineId if sub_machine else None,
        qr_label=qr_label,
        is_active=True,
        created_by_user_id=current_user.user_id,
    )
    db.add(new_qr)
    db.commit()

    loaded = (
        _base_qr_query(db)
        .filter(MachineQRCode.qr_id == new_qr.qr_id)
        .first()
    )
    qr_out = _serialize_qr(loaded)
    return MachineQRGenerateResponse(
        success=True,
        created=True,
        message=f"QR code '{qr_out.qr_token}' generated successfully.",
        qr_id=qr_out.qr_id,
        qr_token=qr_out.qr_token,
        machine_id=qr_out.machine_id,
        category=qr_out.category,
        machine_name=qr_out.machine_name,
        machine_sr_no=qr_out.machine_sr_no,
        sub_machine_id=qr_out.sub_machine_id,
        qr_label=qr_out.qr_label,
        is_active=qr_out.is_active,
        qr=qr_out,
    )


@router.get(
    "/list",
    response_model=MachineQRListResponse,
    status_code=status.HTTP_200_OK,
)
def list_machine_qr_codes(
    machine_id: Optional[int] = Query(default=None, ge=1),
    sub_machine_id: Optional[int] = Query(default=None, ge=1),
    is_active: Optional[bool] = Query(default=None),
    search: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> MachineQRListResponse:
    query = _base_qr_query(db)

    if machine_id is not None:
        query = query.filter(MachineQRCode.machine_id == machine_id)
    if sub_machine_id is not None:
        query = query.filter(MachineQRCode.sub_machine_id == sub_machine_id)
    if is_active is not None:
        query = query.filter(MachineQRCode.is_active == bool(is_active))
    if search and search.strip():
        term = f"%{search.strip().lower()}%"
        query = (
            query.outerjoin(MachineQRCode.machine)
            .outerjoin(MachineQRCode.sub_machine)
            .filter(
                or_(
                    func.lower(MachineQRCode.qr_token).like(term),
                    func.lower(MachineQRCode.qr_label).like(term),
                    func.lower(MachineList.MachineName).like(term),
                    func.lower(MachineList.MainMachine).like(term),
                    func.lower(SubMachineList.MachineName).like(term),
                )
            )
        )

    rows = query.order_by(MachineQRCode.qr_id.desc()).all()
    items = [_serialize_qr(r) for r in rows]
    return MachineQRListResponse(success=True, total=len(items), items=items)


@router.get(
    "/scan/{qr_token}",
    response_model=MachineQRScanResponse,
    status_code=status.HTTP_200_OK,
)
def scan_machine_qr(
    qr_token: str,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> MachineQRScanResponse:
    cleaned_token = str(qr_token or "").strip()
    qr_record = (
        _base_qr_query(db)
        .filter(
            func.lower(MachineQRCode.qr_token) == cleaned_token.lower(),
            MachineQRCode.is_active == True,
        )
        .first()
    )
    if qr_record is None or qr_record.machine is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"QR code '{cleaned_token}' is invalid or inactive.",
        )

    machine = qr_record.machine
    today = date.today()
    today_ym = today.strftime("%Y-%m")

    # Linked auxiliaries from dbo.SubMachineList (MachineId == machine_id)
    aux_rows = (
        db.query(SubMachineList)
        .filter(SubMachineList.MachineId == machine.MachineId)
        .order_by(
            SubMachineList.SubCategory.asc(),
            SubMachineList.Sno.asc(),
            SubMachineList.SubMachineId.asc(),
        )
        .all()
    )
    aux_ids = {a.SubMachineId for a in aux_rows}
    if qr_record.sub_machine is not None and qr_record.sub_machine.SubMachineId not in aux_ids:
        aux_rows.append(qr_record.sub_machine)
        aux_ids.add(qr_record.sub_machine.SubMachineId)

    auxiliaries_out = [
        MachineQRAuxiliaryInfo(
            sub_machine_id=a.SubMachineId,
            sub_category=a.SubCategory,
            machine_name=a.MachineName,
        )
        for a in aux_rows
    ]

    # 1. Machine Daily / Weekly / Monthly CheckSheets (dbo.DailyPMCheckSheets — read-only)
    daily_rows = (
        db.query(DailyPMCheckSheet)
        .filter(DailyPMCheckSheet.machine_id == machine.MachineId)
        .order_by(DailyPMCheckSheet.month_year.desc(), DailyPMCheckSheet.daily_pm_id.desc())
        .all()
    )

    # 2. Machine Quarterly / Half-Yearly / Yearly CheckSheets (dbo.PMCheckSheets — read-only)
    periodic_rows = (
        db.query(PMCheckSheet)
        .filter(PMCheckSheet.machine_id == machine.MachineId)
        .order_by(PMCheckSheet.date_of_insp.desc(), PMCheckSheet.pm_id.desc())
        .all()
    )

    machine_checksheets_out: list[MachineQRCheckSheetItem] = []
    for r in daily_rows:
        machine_checksheets_out.append(
            MachineQRCheckSheetItem(
                sheet_type="DAILY_PM",
                id=r.daily_pm_id,
                code=r.pm_code,
                frequency=r.frequency,
                date_or_month=r.month_year,
                status=r.status,
                is_due_today=bool(r.status != "CLOSED" and r.month_year == today_ym),
            )
        )
    for r in periodic_rows:
        machine_checksheets_out.append(
            MachineQRCheckSheetItem(
                sheet_type="PERIODIC_PM",
                id=r.pm_id,
                code=r.pm_code,
                frequency=r.frequency,
                date_or_month=r.date_of_insp.isoformat(),
                status=r.status,
                is_due_today=bool(r.status != "CLOSED" and r.date_of_insp == today),
            )
        )

    # 3. Auxiliary CheckSheets linked to this machine_id (dbo.AuxiliaryPMCheckSheets — read-only)
    aux_pm_rows = (
        db.query(AuxiliaryPMCheckSheet)
        .filter(AuxiliaryPMCheckSheet.machine_id == machine.MachineId)
        .order_by(
            AuxiliaryPMCheckSheet.month_year.desc(),
            AuxiliaryPMCheckSheet.aux_pm_id.desc(),
        )
        .all()
    )
    auxiliary_checksheets_out = [
        MachineQRAuxCheckSheetItem(
            aux_pm_id=r.aux_pm_id,
            aux_pm_code=r.aux_pm_code,
            auxiliary_type=r.auxiliary_type,
            equipment_name=r.equipment_name,
            sub_machine_id=r.sub_machine_id,
            frequency=r.frequency,
            month_year=r.month_year,
            status=r.status,
            is_due_today=bool(r.status != "CLOSED" and r.month_year == today_ym),
        )
        for r in aux_pm_rows
    ]

    qr_out = _serialize_qr(qr_record)
    return MachineQRScanResponse(
        success=True,
        qr=qr_out,
        machine=MachineQRMachineInfo(
            category=machine.MainMachine,
            machine_id=machine.MachineId,
            machine_name=machine.MachineName,
            machine_sr_no=str(machine.Sno) if machine.Sno is not None else None,
        ),
        auxiliaries=auxiliaries_out,
        machine_checksheets=machine_checksheets_out,
        auxiliary_checksheets=auxiliary_checksheets_out,
    )
