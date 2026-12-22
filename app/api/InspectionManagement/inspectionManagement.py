from datetime import datetime
import math
import re
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload, selectinload

from app.core.database import get_db
from app.core.security import get_current_user
from app.models.inspection import (
    InspectionCheckPoint,
    InspectionCheckSheet,
    InspectionDailyEntry,
    InspectionObservation,
)
from app.models.machine import MachineList, SubMachineList
from app.models.user import RolePermission, User
from app.schemas.inspection import (
    InspectionAdminApproveRequest,
    InspectionCheckPointListResponse,
    InspectionCheckPointOut,
    InspectionCreate,
    InspectionDailyEntryIn,
    InspectionDailyEntryOut,
    InspectionDeleteResponse,
    InspectionEngineerReviewRequest,
    InspectionFillSubmitRequest,
    InspectionListResponse,
    InspectionMutationResponse,
    InspectionObservationIn,
    InspectionObservationOut,
    InspectionOut,
    InspectionRejectRequest,
    InspectionScheduleUpdate,
    InspectionSingleResponse,
    InspectionUserRef,
)

router = APIRouter(prefix="/api/inspections", tags=["Machine Inspections (STD/MNT/F04)"])

_CODE_SEQ_RE = re.compile(r"(\d+)$")

_STAGE1_ALLOWED_STATUSES = {"OPEN", "DRAFT", "IN_PROGRESS", "REJECTED"}

_STATUS_DISPLAY_MAP = {
    "OPEN": "Open",
    "DRAFT": "Draft",
    "IN_PROGRESS": "In Progress",
    "PENDING_ENGINEER_REVIEW": "Pending Engineer Review",
    "PENDING_ADMIN_APPROVAL": "Pending Admin Approval",
    "REJECTED": "Rejected",
    "CLOSED": "Approved & Closed",
}

_STATUS_QUERY_ALIAS_MAP = {
    "open": "OPEN",
    "draft": "DRAFT",
    "in_progress": "IN_PROGRESS",
    "in progress": "IN_PROGRESS",
    "pending_engineer_review": "PENDING_ENGINEER_REVIEW",
    "pending engineer review": "PENDING_ENGINEER_REVIEW",
    "pending_admin_approval": "PENDING_ADMIN_APPROVAL",
    "pending admin approval": "PENDING_ADMIN_APPROVAL",
    "rejected": "REJECTED",
    "rework required": "REJECTED",
    "approved": "CLOSED",
    "closed": "CLOSED",
    "approved & closed": "CLOSED",
}


# ---------------------------------------------------------------------------
# Strict RBAC Helpers (Inspection Module Only)
# ---------------------------------------------------------------------------


def _role_name_lower(user: User) -> str:
    return (user.role.role_name or "").strip().lower() if user.role else ""


def _is_admin(user: User) -> bool:
    return bool(
        user.role and (_role_name_lower(user) == "admin" or bool(user.role.is_protected))
    )


def _is_maintenance_engineer(user: User) -> bool:
    return _role_name_lower(user) in {"engineer", "maintenance engineer"}


def _is_technician(user: User) -> bool:
    return _role_name_lower(user) == "technician"


def _has_any_permission(db: Session, user: User, permission_keys: tuple[str, ...]) -> bool:
    if _is_admin(user):
        return True
    return (
        db.query(RolePermission.role_permission_id)
        .filter(
            RolePermission.role_id == user.role_id,
            RolePermission.permission_key.in_(permission_keys),
        )
        .first()
        is not None
    )


def _require_inspection_view(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> User:
    if not _has_any_permission(db, current_user, ("inspections.view",)):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to view Machine Inspection checksheets.",
        )
    return current_user


def _require_inspection_creator(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> User:
    """Strictly allow Admin and Maintenance Engineer ONLY to create/add or edit Inspection checksheets."""
    if _is_admin(current_user):
        return current_user
    if _is_maintenance_engineer(current_user) and _has_any_permission(
        db, current_user, ("inspections.manage_schedule",)
    ):
        return current_user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Only Admin or Maintenance Engineer can create or modify Machine Inspection schedules.",
    )


def _require_inspection_stage1_technician(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> User:
    """Stage 1: Technician fills & submits STD/MNT/F04 checksheet."""
    if _is_technician(current_user) and _has_any_permission(
        db, current_user, ("inspections.fill_submit",)
    ):
        return current_user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Only a Technician with inspection checksheet permissions can fill and submit Stage 1 reports.",
    )


def _require_inspection_stage2_engineer(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> User:
    """Stage 2: Maintenance Engineer reviews Technician-submitted checksheet and submits to Admin."""
    if _is_maintenance_engineer(current_user) and _has_any_permission(
        db, current_user, ("inspections.engineer_review",)
    ):
        return current_user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Only a Maintenance Engineer can review and submit Inspection reports to Admin (Stage 2).",
    )


def _require_inspection_stage3_admin(
    current_user: User = Depends(get_current_user),
) -> User:
    """Stage 3: Admin ONLY approves and closes reviewed Inspection checksheets."""
    if _is_admin(current_user):
        return current_user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Only an Admin can approve and close Inspection reports (Stage 3).",
    )


def _require_inspection_rejector(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> User:
    """Allow Maintenance Engineer (at Stage 2) or Admin (at Stage 3) ONLY to reject."""
    if _is_admin(current_user):
        return current_user
    if _is_maintenance_engineer(current_user) and _has_any_permission(
        db, current_user, ("inspections.engineer_review",)
    ):
        return current_user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Only a Maintenance Engineer (Stage 2) or Admin (Stage 3) can reject an Inspection checksheet.",
    )


# ---------------------------------------------------------------------------
# Internal Helpers
# ---------------------------------------------------------------------------


def _serialize_user_ref(user: Optional[User]) -> Optional[InspectionUserRef]:
    if user is None:
        return None
    return InspectionUserRef(
        user_id=user.user_id,
        employee_code=user.employee_code,
        full_name=user.full_name,
        department=user.department,
    )


def _serialize_inspection(item: InspectionCheckSheet) -> InspectionOut:
    machine = item.machine
    sub_machine = item.sub_machine

    daily_entries_out = [
        InspectionDailyEntryOut(
            entry_id=e.entry_id,
            inspection_id=e.inspection_id,
            checkpoint_id=e.checkpoint_id,
            s_no=e.checkpoint.s_no if e.checkpoint else None,
            check_point=e.checkpoint.check_point if e.checkpoint else None,
            day_of_month=e.day_of_month,
            value_text=e.value_text,
            status=e.status,
            performed_by_initial=e.performed_by_initial,
            verified_by_initial=e.verified_by_initial,
            created_at=e.created_at,
            updated_at=e.updated_at,
        )
        for e in sorted(
            item.daily_entries or [],
            key=lambda x: (
                x.checkpoint.s_no if x.checkpoint else x.checkpoint_id,
                x.day_of_month,
            ),
        )
    ]

    observations_out = [
        InspectionObservationOut(
            obs_id=o.obs_id,
            inspection_id=o.inspection_id,
            obs_date=o.obs_date,
            cp_no=o.cp_no,
            observation_and_action=o.observation_and_action,
            created_at=o.created_at,
        )
        for o in sorted(item.observations or [], key=lambda x: x.obs_id)
    ]

    rejection_reason: Optional[str] = None
    if item.status == "REJECTED":
        if item.reviewed_by_user_id is None and item.admin_remarks:
            rejection_reason = item.admin_remarks
        else:
            rejection_reason = item.engineer_remarks or item.admin_remarks

    return InspectionOut(
        inspection_id=item.inspection_id,
        inspection_code=item.inspection_code,
        doc_no=item.doc_no,
        rev_no=item.rev_no,
        rev_date=item.rev_date,
        machine_id=item.machine_id,
        machine_name=machine.MachineName if machine else "",
        main_machine=machine.MainMachine if machine else "",
        sub_machine_id=item.sub_machine_id,
        sub_machine_name=sub_machine.MachineName if sub_machine else None,
        sub_category=sub_machine.SubCategory if sub_machine else None,
        month_year=item.month_year,
        frequency=item.frequency,
        prepared_by=item.prepared_by,
        approved_by=item.approved_by,
        status=item.status,
        status_display=_STATUS_DISPLAY_MAP.get(item.status, item.status),
        created_by_user_id=item.created_by_user_id,
        created_by_user=_serialize_user_ref(item.created_by_user),
        assigned_technician_id=item.assigned_technician_id,
        assigned_technician_user=_serialize_user_ref(item.assigned_technician_user),
        assigned_engineer_id=item.assigned_engineer_id,
        assigned_engineer_user=_serialize_user_ref(item.assigned_engineer_user),
        submitted_by_user_id=item.submitted_by_user_id,
        submitted_by_user=_serialize_user_ref(item.submitted_by_user),
        submitted_at=item.submitted_at,
        technician_remarks=item.technician_remarks,
        reviewed_by_user_id=item.reviewed_by_user_id,
        reviewed_by_user=_serialize_user_ref(item.reviewed_by_user),
        reviewed_at=item.reviewed_at,
        engineer_remarks=item.engineer_remarks,
        approved_by_user_id=item.approved_by_user_id,
        approved_by_user=_serialize_user_ref(item.approved_by_user),
        approved_at=item.approved_at,
        closed_by_user_id=item.closed_by_user_id,
        closed_by_user=_serialize_user_ref(item.closed_by_user),
        closed_at=item.closed_at,
        admin_remarks=item.admin_remarks,
        rejection_reason=rejection_reason,
        daily_entries=daily_entries_out,
        observations=observations_out,
        created_at=item.created_at,
        updated_at=item.updated_at,
    )


def _base_inspection_query(db: Session):
    return db.query(InspectionCheckSheet).options(
        joinedload(InspectionCheckSheet.machine),
        joinedload(InspectionCheckSheet.sub_machine),
        joinedload(InspectionCheckSheet.created_by_user),
        joinedload(InspectionCheckSheet.assigned_technician_user),
        joinedload(InspectionCheckSheet.assigned_engineer_user),
        joinedload(InspectionCheckSheet.submitted_by_user),
        joinedload(InspectionCheckSheet.reviewed_by_user),
        joinedload(InspectionCheckSheet.approved_by_user),
        joinedload(InspectionCheckSheet.closed_by_user),
        selectinload(InspectionCheckSheet.daily_entries).joinedload(
            InspectionDailyEntry.checkpoint
        ),
        selectinload(InspectionCheckSheet.observations),
    )


def _get_inspection_or_404(db: Session, identifier: str) -> InspectionCheckSheet:
    cleaned = str(identifier or "").strip()
    query = _base_inspection_query(db)
    record: Optional[InspectionCheckSheet] = None
    if cleaned.isdigit():
        record = query.filter(InspectionCheckSheet.inspection_id == int(cleaned)).first()
    if record is None:
        record = query.filter(
            func.lower(InspectionCheckSheet.inspection_code) == cleaned.lower()
        ).first()
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Inspection checksheet '{identifier}' not found.",
        )
    return record


def _generate_next_inspection_code(db: Session, year: int) -> str:
    prefix = f"INS-{year}-"
    existing_codes = (
        db.query(InspectionCheckSheet.inspection_code)
        .filter(InspectionCheckSheet.inspection_code.like(f"{prefix}%"))
        .all()
    )
    max_seq = 0
    for (code,) in existing_codes:
        if not code:
            continue
        match = _CODE_SEQ_RE.search(code)
        if match:
            seq = int(match.group(1))
            if seq > max_seq:
                max_seq = seq
    return f"{prefix}{max_seq + 1:03d}"


def _validate_machine_and_sub_machine(
    db: Session, machine_id: int, sub_machine_id: Optional[int]
) -> tuple[MachineList, Optional[SubMachineList]]:
    machine = db.query(MachineList).filter(MachineList.MachineId == machine_id).first()
    if machine is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Machine with ID {machine_id} not found.",
        )
    sub_machine: Optional[SubMachineList] = None
    if sub_machine_id is not None:
        sub_machine = (
            db.query(SubMachineList)
            .filter(SubMachineList.SubMachineId == sub_machine_id)
            .first()
        )
        if sub_machine is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Sub-machine with ID {sub_machine_id} not found.",
            )
        if sub_machine.MachineId != machine.MachineId:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Sub-machine {sub_machine_id} does not belong to MachineId {machine_id}.",
            )
    return machine, sub_machine


def _validate_optional_user(db: Session, user_id: Optional[int], label: str) -> None:
    if user_id is None:
        return
    exists = db.query(User.user_id).filter(User.user_id == user_id).first()
    if exists is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"{label} user with ID {user_id} not found.",
        )


def _upsert_daily_entries(
    db: Session,
    checksheet: InspectionCheckSheet,
    entries: list[InspectionDailyEntryIn],
) -> None:
    if not entries:
        return

    all_cps = db.query(InspectionCheckPoint).all()
    cp_by_id = {cp.checkpoint_id: cp for cp in all_cps}
    cp_by_sno = {cp.s_no: cp for cp in all_cps}

    existing_map = {
        (e.checkpoint_id, e.day_of_month): e
        for e in db.query(InspectionDailyEntry)
        .filter(InspectionDailyEntry.inspection_id == checksheet.inspection_id)
        .all()
    }

    for entry in entries:
        cp = None
        if entry.checkpoint_id is not None:
            cp = cp_by_id.get(entry.checkpoint_id)
        elif entry.s_no is not None:
            cp = cp_by_sno.get(entry.s_no)

        if cp is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=(
                    f"Inspection checkpoint not found (checkpoint_id={entry.checkpoint_id}, "
                    f"s_no={entry.s_no})."
                ),
            )

        key = (cp.checkpoint_id, entry.day_of_month)
        existing = existing_map.get(key)
        if existing is not None:
            existing.value_text = entry.value_text
            existing.status = entry.status
            if entry.performed_by_initial is not None:
                existing.performed_by_initial = entry.performed_by_initial
            if entry.verified_by_initial is not None:
                existing.verified_by_initial = entry.verified_by_initial
            existing.updated_at = func.sysdatetime()
        else:
            new_entry = InspectionDailyEntry(
                inspection_id=checksheet.inspection_id,
                checkpoint_id=cp.checkpoint_id,
                day_of_month=entry.day_of_month,
                value_text=entry.value_text,
                status=entry.status,
                performed_by_initial=entry.performed_by_initial,
                verified_by_initial=entry.verified_by_initial,
            )
            db.add(new_entry)
            existing_map[key] = new_entry


def _replace_observations(
    db: Session,
    checksheet: InspectionCheckSheet,
    observations: list[InspectionObservationIn],
) -> None:
    db.query(InspectionObservation).filter(
        InspectionObservation.inspection_id == checksheet.inspection_id
    ).delete(synchronize_session=False)
    for obs in observations:
        db.add(
            InspectionObservation(
                inspection_id=checksheet.inspection_id,
                obs_date=obs.obs_date,
                cp_no=obs.cp_no,
                observation_and_action=obs.observation_and_action,
            )
        )


# ---------------------------------------------------------------------------
# 0. Master Checkpoints Template (STD/MNT/F04 — S.No 1..27)
# ---------------------------------------------------------------------------


@router.get(
    "/checkpoints",
    response_model=InspectionCheckPointListResponse,
    status_code=status.HTTP_200_OK,
)
def list_inspection_checkpoints(
    frequency: Optional[str] = Query(default=None),
    active_only: bool = Query(default=True),
    db: Session = Depends(get_db),
    _: User = Depends(_require_inspection_view),
) -> InspectionCheckPointListResponse:
    query = db.query(InspectionCheckPoint)
    if active_only:
        query = query.filter(InspectionCheckPoint.is_active == True)
    if frequency and frequency.strip() and frequency.strip().lower() != "all":
        query = query.filter(
            func.lower(InspectionCheckPoint.frequency) == frequency.strip().lower()
        )
    rows = query.order_by(InspectionCheckPoint.s_no.asc()).all()
    return InspectionCheckPointListResponse(
        success=True,
        total=len(rows),
        checkpoints=[
            InspectionCheckPointOut(
                checkpoint_id=r.checkpoint_id,
                s_no=r.s_no,
                check_point=r.check_point,
                where_to_check_spec=r.where_to_check_spec,
                how_to_check=r.how_to_check,
                reaction_plan=r.reaction_plan,
                frequency=r.frequency,
                is_active=bool(r.is_active),
            )
            for r in rows
        ],
    )


# ---------------------------------------------------------------------------
# 1. Create / Schedule Inspection CheckSheet (Admin & Maintenance Engineer ONLY)
# ---------------------------------------------------------------------------


@router.post(
    "",
    response_model=InspectionMutationResponse,
    status_code=status.HTTP_201_CREATED,
)
@router.post(
    "/",
    response_model=InspectionMutationResponse,
    status_code=status.HTTP_201_CREATED,
    include_in_schema=False,
)
def create_inspection_checksheet(
    payload: InspectionCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_inspection_creator),
) -> InspectionMutationResponse:
    machine, sub_machine = _validate_machine_and_sub_machine(
        db, payload.machine_id, payload.sub_machine_id
    )
    _validate_optional_user(db, payload.assigned_technician_id, "Assigned technician")
    _validate_optional_user(db, payload.assigned_engineer_id, "Assigned engineer")

    year_val = int(payload.month_year.split("-", 1)[0])
    inspection_code = _generate_next_inspection_code(db, year_val)

    record = InspectionCheckSheet(
        inspection_code=inspection_code,
        doc_no=payload.doc_no,
        rev_no=payload.rev_no,
        rev_date=payload.rev_date,
        machine_id=machine.MachineId,
        sub_machine_id=sub_machine.SubMachineId if sub_machine else None,
        month_year=payload.month_year,
        frequency=payload.frequency,
        prepared_by=payload.prepared_by,
        approved_by=payload.approved_by,
        assigned_technician_id=payload.assigned_technician_id,
        assigned_engineer_id=payload.assigned_engineer_id,
        status="OPEN",
        created_by_user_id=current_user.user_id,
    )

    try:
        db.add(record)
        db.flush()
        if payload.daily_entries:
            _upsert_daily_entries(db, record, payload.daily_entries)
        if payload.observations:
            _replace_observations(db, record, payload.observations)
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Unable to create Inspection checksheet due to a database constraint ({exc.orig}).",
        )

    loaded = _get_inspection_or_404(db, str(record.inspection_id))
    return InspectionMutationResponse(
        success=True,
        message=f"Inspection checksheet '{loaded.inspection_code}' created successfully.",
        inspection=_serialize_inspection(loaded),
    )


# ---------------------------------------------------------------------------
# 2. List & Get Single Inspection CheckSheet
# ---------------------------------------------------------------------------


@router.get(
    "",
    response_model=InspectionListResponse,
    status_code=status.HTTP_200_OK,
)
@router.get(
    "/",
    response_model=InspectionListResponse,
    status_code=status.HTTP_200_OK,
    include_in_schema=False,
)
def list_inspection_checksheets(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    machine_id: Optional[int] = Query(default=None, ge=1),
    month_year: Optional[str] = Query(default=None),
    frequency: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    db: Session = Depends(get_db),
    _: User = Depends(_require_inspection_view),
) -> InspectionListResponse:
    query = _base_inspection_query(db)

    if status_filter and status_filter.strip() and status_filter.strip().lower() not in {"all", "all status"}:
        normalized = _STATUS_QUERY_ALIAS_MAP.get(
            status_filter.strip().lower(),
            status_filter.strip().upper(),
        )
        query = query.filter(InspectionCheckSheet.status == normalized)

    if machine_id is not None:
        query = query.filter(InspectionCheckSheet.machine_id == machine_id)

    if month_year and month_year.strip():
        query = query.filter(InspectionCheckSheet.month_year == month_year.strip())

    if frequency and frequency.strip() and frequency.strip().lower() != "all":
        query = query.filter(
            func.lower(InspectionCheckSheet.frequency) == frequency.strip().lower()
        )

    if search and search.strip():
        term = f"%{search.strip().lower()}%"
        query = query.outerjoin(InspectionCheckSheet.machine).filter(
            or_(
                func.lower(InspectionCheckSheet.inspection_code).like(term),
                func.lower(InspectionCheckSheet.doc_no).like(term),
                func.lower(InspectionCheckSheet.month_year).like(term),
                func.lower(MachineList.MachineName).like(term),
            )
        )

    total = int(query.count())
    total_pages = math.ceil(total / page_size) if total > 0 else 1
    offset = (page - 1) * page_size

    rows = (
        query.order_by(
            InspectionCheckSheet.month_year.desc(),
            InspectionCheckSheet.inspection_id.desc(),
        )
        .offset(offset)
        .limit(page_size)
        .all()
    )

    return InspectionListResponse(
        success=True,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
        items=[_serialize_inspection(r) for r in rows],
    )


@router.get(
    "/{inspection_identifier}",
    response_model=InspectionSingleResponse,
    status_code=status.HTTP_200_OK,
)
def get_inspection_checksheet(
    inspection_identifier: str,
    db: Session = Depends(get_db),
    _: User = Depends(_require_inspection_view),
) -> InspectionSingleResponse:
    record = _get_inspection_or_404(db, inspection_identifier)
    return InspectionSingleResponse(
        success=True,
        inspection=_serialize_inspection(record),
    )


# ---------------------------------------------------------------------------
# 3. Edit / Delete Inspection Schedule (Admin & Maintenance Engineer ONLY)
# ---------------------------------------------------------------------------


@router.put(
    "/{inspection_identifier}",
    response_model=InspectionMutationResponse,
    status_code=status.HTTP_200_OK,
)
def update_inspection_schedule(
    inspection_identifier: str,
    payload: InspectionScheduleUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(_require_inspection_creator),
) -> InspectionMutationResponse:
    record = _get_inspection_or_404(db, inspection_identifier)
    if record.status == "CLOSED":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Inspection checksheet '{record.inspection_code}' is already closed and cannot be edited.",
        )

    fields_set = payload.model_fields_set
    if "machine_id" in fields_set or "sub_machine_id" in fields_set:
        target_machine_id = (
            payload.machine_id
            if "machine_id" in fields_set and payload.machine_id is not None
            else record.machine_id
        )
        target_sub_id = (
            payload.sub_machine_id if "sub_machine_id" in fields_set else record.sub_machine_id
        )
        machine, sub_machine = _validate_machine_and_sub_machine(
            db, target_machine_id, target_sub_id
        )
        record.machine_id = machine.MachineId
        record.sub_machine_id = sub_machine.SubMachineId if sub_machine else None

    if "assigned_technician_id" in fields_set:
        _validate_optional_user(db, payload.assigned_technician_id, "Assigned technician")
        record.assigned_technician_id = payload.assigned_technician_id

    if "assigned_engineer_id" in fields_set:
        _validate_optional_user(db, payload.assigned_engineer_id, "Assigned engineer")
        record.assigned_engineer_id = payload.assigned_engineer_id

    for attr in ("doc_no", "rev_no", "rev_date", "month_year", "frequency", "prepared_by", "approved_by"):
        if attr in fields_set:
            val = getattr(payload, attr)
            if attr in {"doc_no", "rev_no", "month_year", "frequency"} and val is None:
                continue
            setattr(record, attr, val)

    record.updated_at = func.sysdatetime()
    db.commit()

    loaded = _get_inspection_or_404(db, str(record.inspection_id))
    return InspectionMutationResponse(
        success=True,
        message=f"Inspection checksheet '{loaded.inspection_code}' updated successfully.",
        inspection=_serialize_inspection(loaded),
    )


@router.delete(
    "/{inspection_identifier}",
    response_model=InspectionDeleteResponse,
    status_code=status.HTTP_200_OK,
)
def delete_inspection_schedule(
    inspection_identifier: str,
    db: Session = Depends(get_db),
    _: User = Depends(_require_inspection_creator),
) -> InspectionDeleteResponse:
    record = _get_inspection_or_404(db, inspection_identifier)
    deleted_id = record.inspection_id
    deleted_code = record.inspection_code
    db.delete(record)
    db.commit()
    return InspectionDeleteResponse(
        success=True,
        message=f"Inspection checksheet '{deleted_code}' deleted successfully.",
        deleted_inspection_id=deleted_id,
        deleted_inspection_code=deleted_code,
    )


# ---------------------------------------------------------------------------
# 4. Stage 1 — Technician Fills & Submits Daily Grid + Observations
#    (OPEN/DRAFT/IN_PROGRESS -> PENDING_ENGINEER_REVIEW)
# ---------------------------------------------------------------------------


@router.put(
    "/{inspection_identifier}/fill",
    response_model=InspectionMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.patch(
    "/{inspection_identifier}/fill",
    response_model=InspectionMutationResponse,
    status_code=status.HTTP_200_OK,
)
def fill_inspection_checksheet(
    inspection_identifier: str,
    payload: InspectionFillSubmitRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_inspection_stage1_technician),
) -> InspectionMutationResponse:
    record = _get_inspection_or_404(db, inspection_identifier)
    if record.status not in _STAGE1_ALLOWED_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Inspection checksheet '{record.inspection_code}' is in '{record.status}' status "
                "and cannot be edited in Stage 1."
            ),
        )

    try:
        if payload.prepared_by is not None:
            record.prepared_by = payload.prepared_by
        if payload.technician_remarks is not None:
            record.technician_remarks = payload.technician_remarks
        if payload.daily_entries is not None:
            _upsert_daily_entries(db, record, payload.daily_entries)
        if payload.observations is not None:
            _replace_observations(db, record, payload.observations)
        record.submitted_by_user_id = current_user.user_id
        record.status = "IN_PROGRESS"
        record.updated_at = func.sysdatetime()
        db.commit()
    except HTTPException:
        db.rollback()
        raise

    loaded = _get_inspection_or_404(db, str(record.inspection_id))
    return InspectionMutationResponse(
        success=True,
        message=f"Inspection checksheet '{loaded.inspection_code}' progress saved by Technician.",
        inspection=_serialize_inspection(loaded),
    )


@router.post(
    "/{inspection_identifier}/submit",
    response_model=InspectionMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.put(
    "/{inspection_identifier}/submit",
    response_model=InspectionMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.patch(
    "/{inspection_identifier}/submit",
    response_model=InspectionMutationResponse,
    status_code=status.HTTP_200_OK,
)
def submit_inspection_checksheet(
    inspection_identifier: str,
    payload: Optional[InspectionFillSubmitRequest] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_inspection_stage1_technician),
) -> InspectionMutationResponse:
    record = _get_inspection_or_404(db, inspection_identifier)
    if record.status not in _STAGE1_ALLOWED_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Inspection checksheet '{record.inspection_code}' is currently '{record.status}'. "
                "Only OPEN, DRAFT, IN_PROGRESS, or REJECTED checksheets can be submitted by Technician."
            ),
        )

    try:
        if payload is not None:
            if payload.prepared_by is not None:
                record.prepared_by = payload.prepared_by
            if payload.technician_remarks is not None:
                record.technician_remarks = payload.technician_remarks
            if payload.daily_entries is not None:
                _upsert_daily_entries(db, record, payload.daily_entries)
            if payload.observations is not None:
                _replace_observations(db, record, payload.observations)

        if not record.prepared_by:
            record.prepared_by = current_user.full_name
        record.submitted_by_user_id = current_user.user_id
        record.submitted_at = datetime.now().replace(microsecond=0)
        record.status = "PENDING_ENGINEER_REVIEW"
        record.updated_at = func.sysdatetime()
        db.commit()
    except HTTPException:
        db.rollback()
        raise

    loaded = _get_inspection_or_404(db, str(record.inspection_id))
    return InspectionMutationResponse(
        success=True,
        message=f"Inspection checksheet '{loaded.inspection_code}' submitted for Maintenance Engineer review.",
        inspection=_serialize_inspection(loaded),
    )


# ---------------------------------------------------------------------------
# 5. Stage 2 — Maintenance Engineer Reviews & Submits to Admin
#    (PENDING_ENGINEER_REVIEW -> PENDING_ADMIN_APPROVAL)
# ---------------------------------------------------------------------------


@router.post(
    "/{inspection_identifier}/review",
    response_model=InspectionMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.put(
    "/{inspection_identifier}/review",
    response_model=InspectionMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.patch(
    "/{inspection_identifier}/review",
    response_model=InspectionMutationResponse,
    status_code=status.HTTP_200_OK,
)
def engineer_review_inspection_checksheet(
    inspection_identifier: str,
    payload: Optional[InspectionEngineerReviewRequest] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_inspection_stage2_engineer),
) -> InspectionMutationResponse:
    record = _get_inspection_or_404(db, inspection_identifier)
    if record.status != "PENDING_ENGINEER_REVIEW":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Inspection checksheet '{record.inspection_code}' is currently '{record.status}'. "
                "Stage 2 review requires status 'PENDING_ENGINEER_REVIEW' (Technician must submit Stage 1 first)."
            ),
        )

    record.reviewed_by_user_id = current_user.user_id
    record.reviewed_at = datetime.now().replace(microsecond=0)
    if payload is not None:
        if payload.engineer_remarks is not None:
            record.engineer_remarks = payload.engineer_remarks
        if payload.verified_by_initial:
            db.query(InspectionDailyEntry).filter(
                InspectionDailyEntry.inspection_id == record.inspection_id,
                InspectionDailyEntry.verified_by_initial.is_(None),
            ).update(
                {InspectionDailyEntry.verified_by_initial: payload.verified_by_initial},
                synchronize_session=False,
            )

    record.status = "PENDING_ADMIN_APPROVAL"
    record.updated_at = func.sysdatetime()
    db.commit()

    loaded = _get_inspection_or_404(db, str(record.inspection_id))
    return InspectionMutationResponse(
        success=True,
        message=(
            f"Inspection checksheet '{loaded.inspection_code}' reviewed by Maintenance Engineer "
            "and forwarded to Admin for approval."
        ),
        inspection=_serialize_inspection(loaded),
    )


# ---------------------------------------------------------------------------
# 6. Stage 3 — Admin Approves & Closes (PENDING_ADMIN_APPROVAL -> CLOSED)
# ---------------------------------------------------------------------------


@router.post(
    "/{inspection_identifier}/approve",
    response_model=InspectionMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.put(
    "/{inspection_identifier}/approve",
    response_model=InspectionMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.patch(
    "/{inspection_identifier}/approve",
    response_model=InspectionMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.post(
    "/{inspection_identifier}/close",
    response_model=InspectionMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.put(
    "/{inspection_identifier}/close",
    response_model=InspectionMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.patch(
    "/{inspection_identifier}/close",
    response_model=InspectionMutationResponse,
    status_code=status.HTTP_200_OK,
)
def admin_approve_close_inspection_checksheet(
    inspection_identifier: str,
    payload: Optional[InspectionAdminApproveRequest] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_inspection_stage3_admin),
) -> InspectionMutationResponse:
    record = _get_inspection_or_404(db, inspection_identifier)
    if record.status != "PENDING_ADMIN_APPROVAL":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Inspection checksheet '{record.inspection_code}' is currently '{record.status}'. "
                "Stage 3 approval requires status 'PENDING_ADMIN_APPROVAL' "
                "(Technician Stage 1 submission and Maintenance Engineer Stage 2 review must be completed first)."
            ),
        )

    now_dt = datetime.now().replace(microsecond=0)
    record.approved_by_user_id = current_user.user_id
    record.approved_at = now_dt
    record.closed_by_user_id = current_user.user_id
    record.closed_at = now_dt
    if payload is not None and payload.approved_by:
        record.approved_by = payload.approved_by
    elif not record.approved_by:
        record.approved_by = current_user.full_name
    if payload is not None and payload.admin_remarks is not None:
        record.admin_remarks = payload.admin_remarks
    record.status = "CLOSED"
    record.updated_at = func.sysdatetime()
    db.commit()

    loaded = _get_inspection_or_404(db, str(record.inspection_id))
    return InspectionMutationResponse(
        success=True,
        message=f"Inspection checksheet '{loaded.inspection_code}' approved and closed by Admin.",
        inspection=_serialize_inspection(loaded),
    )


# ---------------------------------------------------------------------------
# 7. Reject Action — Maintenance Engineer (Stage 2) or Admin (Stage 3)
#    Transitions back to REJECTED so Technician can edit & restart full flow
# ---------------------------------------------------------------------------


@router.post(
    "/{inspection_identifier}/reject",
    response_model=InspectionMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.put(
    "/{inspection_identifier}/reject",
    response_model=InspectionMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.patch(
    "/{inspection_identifier}/reject",
    response_model=InspectionMutationResponse,
    status_code=status.HTTP_200_OK,
)
def reject_inspection_checksheet(
    inspection_identifier: str,
    payload: Optional[InspectionRejectRequest] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_inspection_rejector),
) -> InspectionMutationResponse:
    record = _get_inspection_or_404(db, inspection_identifier)
    now_dt = datetime.now().replace(microsecond=0)
    reason = payload.rejection_reason if payload is not None else None

    if _is_admin(current_user):
        if record.status != "PENDING_ADMIN_APPROVAL":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Inspection checksheet '{record.inspection_code}' is currently '{record.status}'. "
                    "Admin can only reject checksheets in 'PENDING_ADMIN_APPROVAL' status."
                ),
            )
        final_reason = reason or "Rejected by Admin."
        record.status = "REJECTED"
        record.admin_remarks = final_reason
        # Clear prior Stage 2 review & Stage 3 approval stamps so Technician -> Engineer -> Admin restarts cleanly
        record.reviewed_by_user_id = None
        record.reviewed_at = None
        record.approved_by = None
        record.approved_by_user_id = None
        record.approved_at = None
        record.closed_by_user_id = None
        record.closed_at = None
        rejected_by_label = "Admin"
    else:
        # Maintenance Engineer reject at Stage 2
        if record.status != "PENDING_ENGINEER_REVIEW":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Inspection checksheet '{record.inspection_code}' is currently '{record.status}'. "
                    "Maintenance Engineer can only reject checksheets in 'PENDING_ENGINEER_REVIEW' status."
                ),
            )
        final_reason = reason or "Rejected by Maintenance Engineer."
        record.status = "REJECTED"
        record.reviewed_by_user_id = current_user.user_id
        record.reviewed_at = now_dt
        record.engineer_remarks = final_reason
        record.admin_remarks = None
        rejected_by_label = "Maintenance Engineer"

    record.updated_at = func.sysdatetime()

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        err_text = str(exc.orig or exc)
        if "CHK_InspectionCheckSheets_status" in err_text or "CHECK constraint" in err_text:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=(
                    "Database CHECK constraint 'CHK_InspectionCheckSheets_status' on dbo.InspectionCheckSheets "
                    "does not yet allow status 'REJECTED'. Please run the ALTER TABLE script in SSMS."
                ),
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Unable to reject Inspection checksheet due to a database constraint ({err_text}).",
        )

    loaded = _get_inspection_or_404(db, str(record.inspection_id))
    return InspectionMutationResponse(
        success=True,
        message=(
            f"Inspection checksheet '{loaded.inspection_code}' rejected by {rejected_by_label}. "
            "Returned to Technician for revision and resubmission."
        ),
        inspection=_serialize_inspection(loaded),
    )
