from datetime import date, datetime
import math
import re
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload, selectinload

from app.core.database import get_db
from app.core.security import get_current_user, require_permission
from app.models.machine.breakdown import MachineBreakdown
from app.models.machine.machine import MachineList, SubMachineList
from app.models.machine.rca import MachineRCA
from app.models.machine.spare_part import BreakdownSparePartUsed, SparePart
from app.models.user import RolePermission, User
from app.schemas.machine.breakdown import (
    BreakdownAdminUpdate,
    BreakdownClose,
    BreakdownCreate,
    BreakdownDeleteResponse,
    BreakdownListResponse,
    BreakdownMutationResponse,
    BreakdownOut,
    BreakdownResolve,
    BreakdownSingleResponse,
    BreakdownUserRef,
)
from app.schemas.machine.spare_part import (
    BreakdownSparePartUsedOut,
    compute_spare_part_status,
)
from app.utils.machine_excel_parser import (
    is_known_auxiliary_section,
    is_no_auxiliary_category,
)
from app.utils.spare_part_transactions import build_spare_part_transaction

router = APIRouter(prefix="/api/breakdowns", tags=["Machine Breakdowns"])

_require_view_breakdowns = require_permission("breakdowns.view")
_require_report_breakdowns = require_permission("breakdowns.report")
_require_update_repair = require_permission("breakdowns.update_repair")
_require_close_breakdowns = require_permission("breakdowns.close")

_RCA_THRESHOLD_MINUTES = 30
_CODE_SEQ_RE = re.compile(r"(\d+)$")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _is_admin_user(user: User) -> bool:
    return bool(
        user.role
        and (user.role.role_name == "Admin" or bool(user.role.is_protected))
    )


def _is_production_engineer(user: User) -> bool:
    return bool(
        user.role
        and (user.role.role_name or "").strip().lower() == "production engineer"
    )


def _has_close_permission(db: Session, user: User) -> bool:
    if _is_admin_user(user):
        return True
    return (
        db.query(RolePermission.role_permission_id)
        .filter(
            RolePermission.role_id == user.role_id,
            RolePermission.permission_key == "breakdowns.close",
        )
        .first()
        is not None
    )


def _derive_machine_sr_no(machine: Optional[MachineList]) -> Optional[str]:
    if machine is None or machine.Sno is None:
        return None
    if is_no_auxiliary_category(machine.MainMachine) or is_known_auxiliary_section(
        machine.MainMachine
    ):
        return None
    return str(machine.Sno)


def _build_machine_name_no(
    machine: MachineList,
    sub_machine: Optional[SubMachineList] = None,
) -> str:
    sr_no = _derive_machine_sr_no(machine)
    sr_suffix = f" (SR No: {sr_no})" if sr_no else ""
    base = f"{machine.MachineId} — {machine.MachineName}{sr_suffix}"
    if sub_machine is not None:
        return f"{base} / {sub_machine.MachineName}"
    return base


def _format_iso_minute(dt: Optional[datetime]) -> str:
    if dt is None:
        return ""
    return dt.strftime("%Y-%m-%dT%H:%M")


def _format_space_minute(dt: Optional[datetime]) -> str:
    if dt is None:
        return ""
    return dt.strftime("%Y-%m-%d %H:%M")


def _serialize_user_ref(user: Optional[User]) -> Optional[BreakdownUserRef]:
    if user is None:
        return None
    return BreakdownUserRef(
        user_id=user.user_id,
        employee_code=user.employee_code,
        full_name=user.full_name,
        department=user.department,
    )


def _compute_minutes(start_dt: datetime, end_dt: datetime) -> int:
    diff_seconds = (end_dt - start_dt).total_seconds()
    return max(0, int(round(diff_seconds / 60.0)))


def _compute_handover_downtime(
    raised_at: Optional[datetime], handover_at: Optional[datetime]
) -> Optional[int]:
    """Compute breakdown downtime strictly from Engineer's handover_at - raised_at."""
    if raised_at is None or handover_at is None:
        return None
    if handover_at < raised_at:
        return None
    return _compute_minutes(raised_at, handover_at)


def _generate_next_rca_code(db: Session, year: int) -> str:
    prefix = f"RCA-{year}-"
    existing_codes = (
        db.query(MachineRCA.rca_code)
        .filter(MachineRCA.rca_code.like(f"{prefix}%"))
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


def _sync_auto_rca_for_breakdown(
    db: Session,
    record: MachineBreakdown,
    acting_user: User,
    requires_rca: bool,
) -> Optional[MachineRCA]:
    """
    Trigger/auto-create a DRAFT MachineRCA sheet strictly when
    (handover_at - raised_at) > 30 minutes, auto-populated from
    breakdown.problem_description and breakdown.raised_at.
    If <= 30 minutes, do not create an RCA sheet (and remove any auto-draft).
    """
    existing = (
        db.query(MachineRCA)
        .filter(MachineRCA.breakdown_id == record.breakdown_id)
        .first()
    )
    if requires_rca:
        occurrence_date = (
            record.raised_at.date()
            if record.raised_at is not None
            else (record.breakdown_date or date.today())
        )
        problem_desc = (record.problem_description or "").strip() or (
            f"Breakdown {record.breakdown_code}"
        )
        if existing is None:
            rca = MachineRCA(
                rca_code=_generate_next_rca_code(db, occurrence_date.year),
                breakdown_id=record.breakdown_id,
                doc_no="STD/QA/F13",
                rev_no="01",
                problem_description=problem_desc,
                date_of_occurrence=occurrence_date,
                found_at="INPROCESS",
                status="DRAFT",
                prepared_by_user_id=acting_user.user_id,
                prepared_by_name=acting_user.full_name,
                prepared_at=datetime.now().replace(microsecond=0),
            )
            db.add(rca)
            return rca
        if existing.status == "DRAFT":
            if not (existing.problem_description or "").strip():
                existing.problem_description = problem_desc
            existing.date_of_occurrence = occurrence_date
            existing.updated_at = func.sysdatetime()
        return existing

    if existing is not None and existing.status == "DRAFT":
        db.delete(existing)
    return None


def _serialize_breakdown(item: MachineBreakdown) -> BreakdownOut:
    machine = item.machine
    sub_machine = item.sub_machine

    machine_name = machine.MachineName if machine else ""
    main_machine = machine.MainMachine if machine else ""
    machine_sr_no = _derive_machine_sr_no(machine)
    machine_name_no = item.machine_name_no or (
        _build_machine_name_no(machine, sub_machine) if machine else str(item.machine_id)
    )

    date_str = item.breakdown_date.isoformat() if item.breakdown_date else (
        item.raised_at.strftime("%Y-%m-%d") if item.raised_at else ""
    )
    time_str = item.raised_at.strftime("%H:%M") if item.raised_at else "00:00"
    start_iso = _format_iso_minute(item.raised_at)

    # Strictly derive downtime & RCA eligibility from Engineer's handover_at - raised_at
    handover_downtime = _compute_handover_downtime(item.raised_at, item.handover_at)
    if handover_downtime is not None:
        effective_downtime = handover_downtime
        requires_rca = handover_downtime > _RCA_THRESHOLD_MINUTES
        category = "Major" if requires_rca else "Minor"
    else:
        effective_downtime = None
        requires_rca = False
        category = "Minor"

    attended_by_str = item.attended_by or (
        item.assigned_engineer_user.full_name
        if item.assigned_engineer_user
        else ""
    )
    closed_by_str = (
        item.closed_by_user.full_name if item.closed_by_user else ""
    )

    used_parts_out = [
        BreakdownSparePartUsedOut(
            usage_id=u.usage_id,
            breakdown_id=u.breakdown_id,
            PartId=u.PartId,
            partId=u.PartId,
            partCode=str(u.PartId),
            PartName=u.spare_part.PartName if u.spare_part else "",
            partName=u.spare_part.PartName if u.spare_part else "",
            quantity_used=u.quantity_used,
            quantityUsed=u.quantity_used,
            used_by_user_id=u.used_by_user_id,
            created_at=u.created_at,
        )
        for u in sorted(item.spare_parts_used or [], key=lambda x: x.usage_id)
    ]

    return BreakdownOut(
        breakdown_id=item.breakdown_id,
        id=item.breakdown_code,
        breakdownId=item.breakdown_code,
        machineId=item.machine_id,
        machineName=machine_name,
        mainMachine=main_machine,
        machineSrNo=machine_sr_no,
        subMachineId=item.sub_machine_id,
        subMachineName=sub_machine.MachineName if sub_machine else None,
        subCategory=sub_machine.SubCategory if sub_machine else None,
        machineNameNo=machine_name_no,
        date=date_str,
        time=time_str,
        startTime=start_iso,
        breakdownDate=date_str,
        breakdownStartTime=start_iso,
        raised_at=item.raised_at,
        problemDescription=item.problem_description or "",
        priority=item.priority or "Medium",
        complainBy=item.complain_by or "",
        raised_by_user_id=item.raised_by_user_id,
        raisedByUser=_serialize_user_ref(item.raised_by_user),
        attendedBy=attended_by_str,
        assignedEngineer=attended_by_str or "Unassigned",
        assigned_engineer_id=item.assigned_engineer_id,
        assignedEngineerUser=_serialize_user_ref(item.assigned_engineer_user),
        correctiveAction=item.corrective_action or "",
        rootCause=item.root_cause,
        preventiveAction=item.preventiveAction,
        preventive_action=item.preventiveAction,
        maintenanceRemarks=item.maintenance_remarks,
        handoverDateTime=_format_space_minute(item.handover_at or item.resolved_at),
        handover_at=item.handover_at,
        machineHandoverTime=item.handover_at,
        machineStartTime=item.machineStartTime,
        machine_start_time=item.machineStartTime,
        resolved_at=item.resolved_at,
        resolved_by_user_id=item.resolved_by_user_id,
        resolvedByUser=_serialize_user_ref(item.resolved_by_user),
        maintenanceInchargeSig=item.maintenance_incharge_sig or "",
        downtime_minutes=effective_downtime,
        downtimeMinutes=effective_downtime,
        category=category,
        requires_rca=requires_rca,
        requiresRca=requires_rca,
        productionInchargeSig=item.production_incharge_sig or "",
        actualRepairCompletionTime=_format_space_minute(
            item.actual_repair_completion_time
        ),
        closed_by_user_id=item.closed_by_user_id,
        closedBy=closed_by_str,
        closedByUser=_serialize_user_ref(item.closed_by_user),
        closed_at=item.closed_at,
        closedAt=_format_space_minute(item.closed_at),
        adminRemarks=item.admin_remarks or "",
        spare_parts_used=used_parts_out,
        sparePartsUsed=used_parts_out,
        status=item.status,
        created_at=item.created_at,
        updated_at=item.updated_at,
    )


def _base_breakdown_query(db: Session):
    return db.query(MachineBreakdown).options(
        joinedload(MachineBreakdown.machine),
        joinedload(MachineBreakdown.sub_machine),
        joinedload(MachineBreakdown.raised_by_user),
        joinedload(MachineBreakdown.assigned_engineer_user),
        joinedload(MachineBreakdown.resolved_by_user),
        joinedload(MachineBreakdown.closed_by_user),
        selectinload(MachineBreakdown.spare_parts_used).joinedload(
            BreakdownSparePartUsed.spare_part
        ),
    )


def _get_breakdown_or_404(db: Session, identifier: str) -> MachineBreakdown:
    cleaned = str(identifier or "").strip()
    query = _base_breakdown_query(db)
    record: Optional[MachineBreakdown] = None
    if cleaned.isdigit():
        record = query.filter(MachineBreakdown.breakdown_id == int(cleaned)).first()
    if record is None:
        record = query.filter(
            func.lower(MachineBreakdown.breakdown_code) == cleaned.lower()
        ).first()
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Breakdown '{identifier}' not found.",
        )
    return record


def _generate_next_breakdown_code(db: Session, year: int) -> str:
    prefix = f"BD-{year}-"
    existing_codes = (
        db.query(MachineBreakdown.breakdown_code)
        .filter(MachineBreakdown.breakdown_code.like(f"{prefix}%"))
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


def _resolve_assigned_engineer(
    db: Session,
    assigned_engineer_id: Optional[int],
    attended_by: Optional[str],
) -> tuple[Optional[int], Optional[str]]:
    if assigned_engineer_id is not None:
        eng = db.query(User).filter(User.user_id == assigned_engineer_id).first()
        if eng is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Assigned engineer user with ID {assigned_engineer_id} not found.",
            )
        return eng.user_id, (attended_by or eng.full_name)

    if attended_by and attended_by.strip():
        name_lower = attended_by.strip().lower()
        matched_user = (
            db.query(User)
            .filter(
                or_(
                    func.lower(User.full_name) == name_lower,
                    func.lower(User.employee_code) == name_lower,
                )
            )
            .first()
        )
        if matched_user is not None:
            return matched_user.user_id, attended_by.strip()
        return None, attended_by.strip()

    return None, None


def _validate_machine_and_sub_machine(
    db: Session,
    machine_id: int,
    sub_machine_id: Optional[int],
) -> tuple[MachineList, Optional[SubMachineList]]:
    machine = (
        db.query(MachineList).filter(MachineList.MachineId == machine_id).first()
    )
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
                detail=(
                    f"Sub-machine {sub_machine_id} belongs to MachineId {sub_machine.MachineId}, "
                    f"not MachineId {machine.MachineId}."
                ),
            )

    return machine, sub_machine


# ---------------------------------------------------------------------------
# 1. Stage 1 — Raise a New Breakdown (Production Engineer / Admin)
# ---------------------------------------------------------------------------


@router.post(
    "",
    response_model=BreakdownMutationResponse,
    status_code=status.HTTP_201_CREATED,
)
@router.post(
    "/",
    response_model=BreakdownMutationResponse,
    status_code=status.HTTP_201_CREATED,
    include_in_schema=False,
)
def raise_breakdown(
    payload: BreakdownCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_report_breakdowns),
) -> BreakdownMutationResponse:
    machine, sub_machine = _validate_machine_and_sub_machine(
        db, payload.machine_id, payload.sub_machine_id
    )

    now_dt = datetime.now().replace(microsecond=0)
    if payload.raised_at is not None:
        raised_at = payload.raised_at.replace(microsecond=0)
        breakdown_date = payload.breakdown_date or raised_at.date()
    elif payload.breakdown_date is not None and payload.breakdown_time is not None:
        hh, mm = (int(p) for p in payload.breakdown_time.split(":"))
        raised_at = datetime(
            payload.breakdown_date.year,
            payload.breakdown_date.month,
            payload.breakdown_date.day,
            hh,
            mm,
            0,
        )
        breakdown_date = payload.breakdown_date
    elif payload.breakdown_date is not None:
        raised_at = datetime(
            payload.breakdown_date.year,
            payload.breakdown_date.month,
            payload.breakdown_date.day,
            now_dt.hour,
            now_dt.minute,
            0,
        )
        breakdown_date = payload.breakdown_date
    else:
        raised_at = now_dt
        breakdown_date = now_dt.date()

    assigned_eng_id, attended_by_name = _resolve_assigned_engineer(
        db, payload.assigned_engineer_id, payload.attended_by
    )

    breakdown_code = _generate_next_breakdown_code(db, breakdown_date.year)
    machine_name_no = payload.machine_name_no or _build_machine_name_no(
        machine, sub_machine
    )
    complain_by = payload.complain_by or current_user.full_name

    # RCA eligibility is determined strictly after Engineer submits handover_at
    record = MachineBreakdown(
        breakdown_code=breakdown_code,
        machine_id=machine.MachineId,
        sub_machine_id=sub_machine.SubMachineId if sub_machine else None,
        machine_name_no=machine_name_no,
        breakdown_date=breakdown_date,
        raised_at=raised_at,
        problem_description=payload.problem_description,
        priority=payload.priority,
        complain_by=complain_by,
        raised_by_user_id=current_user.user_id,
        attended_by=attended_by_name,
        assigned_engineer_id=assigned_eng_id,
        machineStartTime=(
            payload.machineStartTime.replace(microsecond=0)
            if payload.machineStartTime is not None
            else None
        ),
        preventiveAction=payload.preventiveAction,
        category="Minor",
        requires_rca=False,
        status="Pending Engineer Update",
    )

    db.add(record)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Unable to raise breakdown due to a database constraint conflict ({exc.orig}).",
        )

    loaded = _get_breakdown_or_404(db, str(record.breakdown_id))
    return BreakdownMutationResponse(
        success=True,
        message=f"Breakdown '{loaded.breakdown_code}' raised successfully.",
        breakdown=_serialize_breakdown(loaded),
    )


# ---------------------------------------------------------------------------
# 2. List Breakdowns (with Filters & Pagination)
# ---------------------------------------------------------------------------


@router.get("", response_model=BreakdownListResponse, status_code=status.HTTP_200_OK)
@router.get(
    "/",
    response_model=BreakdownListResponse,
    status_code=status.HTTP_200_OK,
    include_in_schema=False,
)
def list_breakdowns(
    search: Optional[str] = Query(default=None),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    priority: Optional[str] = Query(default=None),
    category: Optional[str] = Query(default=None),
    requires_rca: Optional[bool] = Query(default=None),
    requiresRca: Optional[bool] = Query(default=None),
    machine_id: Optional[int] = Query(default=None, ge=1),
    machineId: Optional[int] = Query(default=None, ge=1),
    sub_machine_id: Optional[int] = Query(default=None, ge=1),
    subMachineId: Optional[int] = Query(default=None, ge=1),
    breakdown_date: Optional[date] = Query(default=None),
    date_filter: Optional[date] = Query(default=None, alias="date"),
    date_from: Optional[date] = Query(default=None),
    date_to: Optional[date] = Query(default=None),
    raised_by_user_id: Optional[int] = Query(default=None, ge=1),
    raisedByUserId: Optional[int] = Query(default=None, ge=1),
    resolved_by_user_id: Optional[int] = Query(default=None, ge=1),
    resolvedByUserId: Optional[int] = Query(default=None, ge=1),
    assigned_engineer_id: Optional[int] = Query(default=None, ge=1),
    assignedEngineerId: Optional[int] = Query(default=None, ge=1),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
    db: Session = Depends(get_db),
    _: User = Depends(_require_view_breakdowns),
) -> BreakdownListResponse:
    query = _base_breakdown_query(db)

    if search and search.strip():
        pattern = f"%{search.strip()}%"
        query = query.outerjoin(
            MachineList, MachineBreakdown.machine_id == MachineList.MachineId
        ).outerjoin(
            SubMachineList,
            MachineBreakdown.sub_machine_id == SubMachineList.SubMachineId,
        ).filter(
            or_(
                MachineBreakdown.breakdown_code.ilike(pattern),
                MachineBreakdown.problem_description.ilike(pattern),
                MachineBreakdown.corrective_action.ilike(pattern),
                MachineBreakdown.complain_by.ilike(pattern),
                MachineBreakdown.attended_by.ilike(pattern),
                MachineBreakdown.machine_name_no.ilike(pattern),
                MachineList.MachineName.ilike(pattern),
                MachineList.MainMachine.ilike(pattern),
                SubMachineList.MachineName.ilike(pattern),
            )
        )

    if (
        status_filter
        and status_filter.strip()
        and status_filter.strip().lower() not in {"all", "all status"}
    ):
        query = query.filter(
            func.lower(MachineBreakdown.status) == status_filter.strip().lower()
        )

    if (
        priority
        and priority.strip()
        and priority.strip().lower() not in {"all", "all priorities"}
    ):
        query = query.filter(
            func.lower(MachineBreakdown.priority) == priority.strip().lower()
        )

    if category and category.strip() and category.strip().lower() != "all":
        query = query.filter(
            func.lower(MachineBreakdown.category) == category.strip().lower()
        )

    effective_requires_rca = (
        requires_rca if requires_rca is not None else requiresRca
    )
    if effective_requires_rca is not None:
        query = query.filter(MachineBreakdown.requires_rca == effective_requires_rca)

    effective_machine_id = machine_id if machine_id is not None else machineId
    if effective_machine_id is not None:
        query = query.filter(MachineBreakdown.machine_id == effective_machine_id)

    effective_sub_id = (
        sub_machine_id if sub_machine_id is not None else subMachineId
    )
    if effective_sub_id is not None:
        query = query.filter(MachineBreakdown.sub_machine_id == effective_sub_id)

    effective_date = breakdown_date if breakdown_date is not None else date_filter
    if effective_date is not None:
        query = query.filter(MachineBreakdown.breakdown_date == effective_date)
    if date_from is not None:
        query = query.filter(MachineBreakdown.breakdown_date >= date_from)
    if date_to is not None:
        query = query.filter(MachineBreakdown.breakdown_date <= date_to)

    effective_raised_by = (
        raised_by_user_id if raised_by_user_id is not None else raisedByUserId
    )
    if effective_raised_by is not None:
        query = query.filter(MachineBreakdown.raised_by_user_id == effective_raised_by)

    effective_resolved_by = (
        resolved_by_user_id if resolved_by_user_id is not None else resolvedByUserId
    )
    if effective_resolved_by is not None:
        query = query.filter(
            MachineBreakdown.resolved_by_user_id == effective_resolved_by
        )

    effective_assigned_eng = (
        assigned_engineer_id
        if assigned_engineer_id is not None
        else assignedEngineerId
    )
    if effective_assigned_eng is not None:
        query = query.filter(
            MachineBreakdown.assigned_engineer_id == effective_assigned_eng
        )

    total = int(query.count())
    total_pages = math.ceil(total / page_size) if total > 0 else 1
    offset = (page - 1) * page_size

    rows = (
        query.order_by(
            MachineBreakdown.raised_at.desc(),
            MachineBreakdown.breakdown_id.desc(),
        )
        .offset(offset)
        .limit(page_size)
        .all()
    )

    return BreakdownListResponse(
        success=True,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
        breakdowns=[_serialize_breakdown(r) for r in rows],
    )


# ---------------------------------------------------------------------------
# 3. Get Single Breakdown Details
# ---------------------------------------------------------------------------


@router.get(
    "/{breakdown_identifier}",
    response_model=BreakdownSingleResponse,
    status_code=status.HTTP_200_OK,
)
def get_breakdown(
    breakdown_identifier: str,
    db: Session = Depends(get_db),
    _: User = Depends(_require_view_breakdowns),
) -> BreakdownSingleResponse:
    record = _get_breakdown_or_404(db, breakdown_identifier)
    return BreakdownSingleResponse(
        success=True,
        breakdown=_serialize_breakdown(record),
    )


# ---------------------------------------------------------------------------
# 4. Stage 2 — Resolve / Fix Breakdown (Maintenance Engineer)
# ---------------------------------------------------------------------------


@router.put(
    "/{breakdown_identifier}/resolve",
    response_model=BreakdownMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.patch(
    "/{breakdown_identifier}/resolve",
    response_model=BreakdownMutationResponse,
    status_code=status.HTTP_200_OK,
)
def resolve_breakdown(
    breakdown_identifier: str,
    payload: BreakdownResolve,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_update_repair),
) -> BreakdownMutationResponse:
    record = _get_breakdown_or_404(db, breakdown_identifier)

    if record.status == "Closed":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Breakdown '{record.breakdown_code}' is already closed.",
        )

    # Engineer's Handover Time strictly governs downtime & the 30-minute RCA rule
    if payload.handover_at is not None:
        handover_at = payload.handover_at.replace(microsecond=0)
    elif payload.resolved_at is not None:
        handover_at = payload.resolved_at.replace(microsecond=0)
    else:
        handover_at = datetime.now().replace(microsecond=0)

    resolved_at = (
        payload.resolved_at.replace(microsecond=0)
        if payload.resolved_at is not None
        else handover_at
    )

    if record.raised_at is not None and handover_at < record.raised_at:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Handover timestamp cannot be earlier than the breakdown raised timestamp.",
        )

    downtime_minutes = _compute_minutes(record.raised_at, handover_at)
    requires_rca = downtime_minutes > _RCA_THRESHOLD_MINUTES

    record.corrective_action = payload.corrective_action
    if payload.root_cause is not None:
        record.root_cause = payload.root_cause
    if payload.preventiveAction is not None:
        record.preventiveAction = payload.preventiveAction
    if payload.maintenance_remarks is not None:
        record.maintenance_remarks = payload.maintenance_remarks

    record.handover_at = handover_at
    record.resolved_at = resolved_at
    if payload.machineStartTime is not None:
        record.machineStartTime = payload.machineStartTime.replace(microsecond=0)
    record.resolved_by_user_id = current_user.user_id
    record.maintenance_incharge_sig = (
        payload.maintenance_incharge_sig or current_user.full_name
    )

    if payload.attended_by:
        record.attended_by = payload.attended_by
    elif not record.attended_by:
        record.attended_by = current_user.full_name

    if record.assigned_engineer_id is None:
        record.assigned_engineer_id = current_user.user_id

    record.downtime_minutes = downtime_minutes
    record.requires_rca = requires_rca
    record.category = "Major" if requires_rca else "Minor"
    # > 30 mins (Major): requires RCA submission & Admin RCA closure before Prod Eng sign-off
    # <= 30 mins (Minor): unchanged — goes directly to Production Engineer sign-off
    record.status = "Pending RCA" if requires_rca else "Pending Prod Eng Sign-off"
    record.updated_at = func.sysdatetime()

    # Atomically record spare parts used, deduct stock, recalculate status, and log DEDUCT transactions
    spare_items = [
        item
        for item in (payload.spare_parts_used or [])
        if item.PartId is not None and item.quantity_used is not None
    ]
    machine_name_label = record.machine.MachineName if record.machine else None

    try:
        for item in spare_items:
            part = (
                db.query(SparePart)
                .filter(SparePart.PartId == item.PartId)
                .first()
            )
            if part is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Spare part with PartId {item.PartId} not found.",
                )
            if part.AvailableStock < item.quantity_used:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        f"Insufficient stock for spare part '{part.PartName}' "
                        f"(PartId {part.PartId}): requested {item.quantity_used}, "
                        f"available {part.AvailableStock}."
                    ),
                )

            previous_stock = part.AvailableStock
            updated_stock = previous_stock - item.quantity_used
            part.AvailableStock = updated_stock
            part.Status = compute_spare_part_status(updated_stock, part.MinStock)
            part.UpdatedAt = func.sysdatetime()

            db.add(
                BreakdownSparePartUsed(
                    breakdown_id=record.breakdown_id,
                    PartId=part.PartId,
                    quantity_used=item.quantity_used,
                    used_by_user_id=current_user.user_id,
                )
            )
            build_spare_part_transaction(
                db,
                part_id=part.PartId,
                part_name=part.PartName,
                transaction_type="DEDUCT",
                quantity=item.quantity_used,
                previous_stock=previous_stock,
                updated_stock=updated_stock,
                machine_id=record.machine_id,
                machine_name=machine_name_label,
                breakdown_id=record.breakdown_id,
                issued_to_reference=record.breakdown_code,
                purpose="Breakdown Repair",
                transaction_date=handover_at,
                updated_by_user_id=current_user.user_id,
                updated_by_name=current_user.full_name,
            )

        _sync_auto_rca_for_breakdown(db, record, current_user, requires_rca)

        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Failed to record spare parts usage due to a database constraint ({exc.orig}).",
        )
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to complete breakdown repair update: {exc}",
        )

    loaded = _get_breakdown_or_404(db, str(record.breakdown_id))

    if requires_rca:
        msg = (
            f"Breakdown '{loaded.breakdown_code}' repair submitted ({downtime_minutes} mins > 30 mins — "
            "flagged for RCA). Maintenance Engineer must submit RCA and Admin must close it before Production Engineer sign-off."
        )
    else:
        msg = (
            f"Breakdown '{loaded.breakdown_code}' repair submitted ({downtime_minutes} mins <= 30 mins). "
            "Ready for direct closure by the Production Engineer."
        )

    return BreakdownMutationResponse(
        success=True,
        message=msg,
        breakdown=_serialize_breakdown(loaded),
    )


# ---------------------------------------------------------------------------
# 5. Stage 3 — 30-Minute Closure Rule / Production Sign-Off
# ---------------------------------------------------------------------------


@router.put(
    "/{breakdown_identifier}/close",
    response_model=BreakdownMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.patch(
    "/{breakdown_identifier}/close",
    response_model=BreakdownMutationResponse,
    status_code=status.HTTP_200_OK,
)
def close_breakdown(
    breakdown_identifier: str,
    payload: BreakdownClose,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> BreakdownMutationResponse:
    record = _get_breakdown_or_404(db, breakdown_identifier)

    is_admin = _has_close_permission(db, current_user)
    is_raising_engineer = current_user.user_id == record.raised_by_user_id
    is_prod_engineer = _is_production_engineer(current_user)

    if not is_admin and not is_raising_engineer and not is_prod_engineer:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Only a Production Engineer (or an Admin) "
                "can close or sign off this breakdown."
            ),
        )

    if record.status == "Closed":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Breakdown '{record.breakdown_code}' is already closed.",
        )

    if record.handover_at is None and record.resolved_at is None and not is_admin:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Breakdown must be resolved by a Maintenance Engineer before closing.",
        )

    close_ts = (
        payload.closed_at.replace(microsecond=0)
        if payload.closed_at is not None
        else datetime.now().replace(microsecond=0)
    )

    handover_downtime = _compute_handover_downtime(record.raised_at, record.handover_at)
    if handover_downtime is not None:
        downtime_minutes = handover_downtime
    elif record.downtime_minutes is not None:
        downtime_minutes = record.downtime_minutes
    else:
        downtime_minutes = 0

    record.downtime_minutes = downtime_minutes
    exceeds_30 = downtime_minutes > _RCA_THRESHOLD_MINUTES

    # Rule: > 30 minutes -> RCA must be submitted by Engineer & closed by Admin BEFORE Production Engineer final sign-off closes the breakdown
    if exceeds_30:
        record.requires_rca = True
        record.category = "Major"

        linked_rca = (
            db.query(MachineRCA)
            .filter(MachineRCA.breakdown_id == record.breakdown_id)
            .first()
        )
        if linked_rca is None or linked_rca.status != "CLOSED":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Downtime is {downtime_minutes} minutes (> 30 minutes). "
                    "The RCA must be submitted by the Maintenance Engineer and closed by an Admin "
                    "before Production Engineer final sign-off can close this breakdown."
                ),
            )

        record.production_incharge_sig = (
            payload.production_incharge_sig
            or record.production_incharge_sig
            or current_user.full_name
        )
        if payload.admin_remarks:
            record.admin_remarks = payload.admin_remarks
        if payload.preventiveAction is not None:
            record.preventiveAction = payload.preventiveAction
        if payload.machineStartTime is not None:
            record.machineStartTime = payload.machineStartTime.replace(microsecond=0)
        record.closed_by_user_id = current_user.user_id
        record.closed_at = close_ts
        record.actual_repair_completion_time = record.resolved_at or close_ts
        record.status = "Closed"
        record.updated_at = func.sysdatetime()
        db.commit()
        loaded = _get_breakdown_or_404(db, str(record.breakdown_id))
        return BreakdownMutationResponse(
            success=True,
            message=(
                f"Major breakdown '{loaded.breakdown_code}' ({downtime_minutes} mins) "
                "signed off by Production Engineer and formally closed."
            ),
            breakdown=_serialize_breakdown(loaded),
        )

    # Rule: <= 30 minutes -> Direct closure by raising Production Engineer (or Admin)
    record.production_incharge_sig = (
        payload.production_incharge_sig
        or record.production_incharge_sig
        or current_user.full_name
    )
    if payload.admin_remarks:
        record.admin_remarks = payload.admin_remarks
    if payload.preventiveAction is not None:
        record.preventiveAction = payload.preventiveAction
    if payload.machineStartTime is not None:
        record.machineStartTime = payload.machineStartTime.replace(microsecond=0)
    record.requires_rca = False
    record.category = "Minor"
    record.closed_by_user_id = current_user.user_id
    record.closed_at = close_ts
    record.actual_repair_completion_time = record.resolved_at or close_ts
    record.status = "Closed"
    record.updated_at = func.sysdatetime()

    db.commit()
    loaded = _get_breakdown_or_404(db, str(record.breakdown_id))
    return BreakdownMutationResponse(
        success=True,
        message=(
            f"Breakdown '{loaded.breakdown_code}' closed directly within 30 minutes "
            f"({downtime_minutes} mins)."
        ),
        breakdown=_serialize_breakdown(loaded),
    )


# ---------------------------------------------------------------------------
# 6. Admin Edit & Delete Endpoints (Matching BreakdownManagement.jsx)
# ---------------------------------------------------------------------------


@router.put(
    "/{breakdown_identifier}",
    response_model=BreakdownMutationResponse,
    status_code=status.HTTP_200_OK,
)
def admin_update_breakdown(
    breakdown_identifier: str,
    payload: BreakdownAdminUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_close_breakdowns),
) -> BreakdownMutationResponse:
    record = _get_breakdown_or_404(db, breakdown_identifier)
    fields_set = payload.model_fields_set

    target_machine_id = (
        payload.machine_id if "machine_id" in fields_set and payload.machine_id is not None else record.machine_id
    )
    target_sub_id = (
        payload.sub_machine_id if "sub_machine_id" in fields_set else record.sub_machine_id
    )
    if "machine_id" in fields_set or "sub_machine_id" in fields_set:
        machine, sub_machine = _validate_machine_and_sub_machine(
            db, target_machine_id, target_sub_id
        )
        record.machine_id = machine.MachineId
        record.sub_machine_id = sub_machine.SubMachineId if sub_machine else None
        if "machine_name_no" not in fields_set:
            record.machine_name_no = _build_machine_name_no(machine, sub_machine)

    if "machine_name_no" in fields_set and payload.machine_name_no is not None:
        record.machine_name_no = payload.machine_name_no

    if "raised_at" in fields_set and payload.raised_at is not None:
        record.raised_at = payload.raised_at.replace(microsecond=0)
        record.breakdown_date = payload.breakdown_date or record.raised_at.date()
    elif "breakdown_date" in fields_set or "breakdown_time" in fields_set:
        new_date = payload.breakdown_date or record.breakdown_date
        time_str = payload.breakdown_time or record.raised_at.strftime("%H:%M")
        hh, mm = (int(p) for p in time_str.split(":"))
        record.breakdown_date = new_date
        record.raised_at = datetime(new_date.year, new_date.month, new_date.day, hh, mm, 0)

    if "assigned_engineer_id" in fields_set or "attended_by" in fields_set:
        eng_id, eng_name = _resolve_assigned_engineer(
            db,
            payload.assigned_engineer_id if "assigned_engineer_id" in fields_set else None,
            payload.attended_by if "attended_by" in fields_set else record.attended_by,
        )
        record.assigned_engineer_id = eng_id
        record.attended_by = eng_name

    direct_fields = (
        "problem_description",
        "priority",
        "complain_by",
        "corrective_action",
        "root_cause",
        "preventiveAction",
        "maintenance_remarks",
        "maintenance_incharge_sig",
        "production_incharge_sig",
        "admin_remarks",
        "status",
    )
    for field_name in direct_fields:
        if field_name in fields_set:
            val = getattr(payload, field_name)
            if field_name in {"problem_description", "priority", "complain_by", "status"} and val is None:
                continue
            setattr(record, field_name, val)

    if "handover_at" in fields_set:
        record.handover_at = (
            payload.handover_at.replace(microsecond=0)
            if payload.handover_at is not None
            else None
        )
        record.resolved_at = record.handover_at

    if "machineStartTime" in fields_set:
        record.machineStartTime = (
            payload.machineStartTime.replace(microsecond=0)
            if payload.machineStartTime is not None
            else None
        )

    if record.handover_at is not None and record.raised_at is not None:
        if record.handover_at < record.raised_at:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Handover time cannot be earlier than breakdown raised time.",
            )
        mins = _compute_minutes(record.raised_at, record.handover_at)
        record.downtime_minutes = mins
        record.requires_rca = mins > _RCA_THRESHOLD_MINUTES
        record.category = "Major" if record.requires_rca else "Minor"
        _sync_auto_rca_for_breakdown(db, record, current_user, record.requires_rca)
    elif "handover_at" in fields_set and record.handover_at is None:
        record.downtime_minutes = None
        record.requires_rca = False
        record.category = "Minor"
        _sync_auto_rca_for_breakdown(db, record, current_user, False)

    record.updated_at = func.sysdatetime()
    db.commit()

    loaded = _get_breakdown_or_404(db, str(record.breakdown_id))
    return BreakdownMutationResponse(
        success=True,
        message=f"Breakdown '{loaded.breakdown_code}' updated successfully.",
        breakdown=_serialize_breakdown(loaded),
    )


@router.delete(
    "/{breakdown_identifier}",
    response_model=BreakdownDeleteResponse,
    status_code=status.HTTP_200_OK,
)
def delete_breakdown(
    breakdown_identifier: str,
    db: Session = Depends(get_db),
    _: User = Depends(_require_close_breakdowns),
) -> BreakdownDeleteResponse:
    record = _get_breakdown_or_404(db, breakdown_identifier)
    deleted_id = record.breakdown_id
    deleted_code = record.breakdown_code

    try:
        db.delete(record)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot delete breakdown '{deleted_code}' because it is referenced by other records.",
        )

    return BreakdownDeleteResponse(
        success=True,
        message=f"Breakdown '{deleted_code}' deleted successfully.",
        deletedBreakdownId=deleted_id,
        deletedBreakdownCode=deleted_code,
    )
