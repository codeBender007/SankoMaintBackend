import calendar
from datetime import date, datetime, timedelta
import re
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import extract, func, or_
from sqlalchemy.orm import Session, joinedload, selectinload

from app.core.database import get_db
from app.core.security import get_current_user
from app.models.moulds.mould_management.mould import Mould
from app.models.moulds.moulds_pm.pm import (
    MouldPMChecksheetTemplate,
    MouldPMInspection,
    MouldPMResponse,
    MouldPMSchedule,
    MouldPMSparePart,
)
from app.models.moulds.moulds_inventory.spare_part import MouldSparePart
from app.models.user import User
from app.schemas.moulds.moulds_pm.pm import (
    MouldPMInspectionDraftIn,
    MouldPMInspectionListResponse,
    MouldPMInspectionOut,
    MouldPMInspectionSingleResponse,
    MouldPMRejectIn,
    MouldPMResponseOut,
    MouldPMScheduleCreate,
    MouldPMScheduleDeleteResponse,
    MouldPMScheduleListResponse,
    MouldPMScheduleOut,
    MouldPMScheduleSingleResponse,
    MouldPMScheduleUpdate,
    MouldPMSparePartOut,
    MouldPMTemplateListResponse,
    MouldPMTemplateOut,
)

router = APIRouter(prefix="/api/moulds/pm", tags=["Moulds PM"])

_SHORT_MPM_RE = re.compile(r"^MPM-(\d+)$", re.IGNORECASE)
_VALID_FREQUENCIES = ("Daily", "Quarterly", "Yearly")
_TECHNICIAN_EDITABLE_STATUSES = (
    "OPEN",
    "DRAFT",
    "REJECTED_BY_ENGINEER",
    "REJECTED_BY_ADMIN",
)


# ============================================================================
# Role Helpers (Admin, Engineer, Technician only; exclude Production Engineer)
# ============================================================================


def _role_name(user: User) -> str:
    if getattr(user, "role", None) is None:
        return ""
    return (
        str(
            getattr(user.role, "role_name", "")
            or getattr(user.role, "name", "")
        )
        .strip()
        .lower()
    )


def _is_admin(user: User) -> bool:
    return _role_name(user) == "admin" or bool(
        getattr(getattr(user, "role", None), "is_protected", False)
    )


def _is_engineer(user: User) -> bool:
    return _role_name(user) in (
        "engineer",
        "maintenance engineer",
        "mould engineer",
    )


def _is_technician(user: User) -> bool:
    return _role_name(user) == "technician"


def _is_production_engineer(user: User) -> bool:
    return _role_name(user) == "production engineer"


def _require_pm_access(current_user: User = Depends(get_current_user)) -> User:
    if _is_production_engineer(current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Production Engineer does not have access to Moulds Preventive Maintenance.",
        )
    if not (
        _is_admin(current_user)
        or _is_engineer(current_user)
        or _is_technician(current_user)
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only Admin, Engineer, or Technician can access Moulds Preventive Maintenance.",
        )
    return current_user


def _require_schedule_manager(
    current_user: User = Depends(_require_pm_access),
) -> User:
    if not (_is_admin(current_user) or _is_engineer(current_user)):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only Admin or Engineer can create, edit, or delete Mould PM schedules.",
        )
    return current_user


def _require_technician(
    current_user: User = Depends(_require_pm_access),
) -> User:
    if not _is_technician(current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only Technician can fill or submit Mould PM checksheets.",
        )
    return current_user


def _require_engineer(
    current_user: User = Depends(_require_pm_access),
) -> User:
    if not _is_engineer(current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only Engineer can verify Mould PM checksheets.",
        )
    return current_user


def _require_admin(
    current_user: User = Depends(_require_pm_access),
) -> User:
    if not _is_admin(current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only Admin can approve and close Mould PM checksheets.",
        )
    return current_user


def _require_reviewer(
    current_user: User = Depends(_require_pm_access),
) -> User:
    if not (_is_engineer(current_user) or _is_admin(current_user)):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only Engineer or Admin can reject Mould PM checksheets.",
        )
    return current_user


# ============================================================================
# Code Generation, Date Recurrence & Serializers
# ============================================================================


def _generate_pm_code(db: Session) -> str:
    existing_codes = {
        str(row[0]).strip().upper()
        for row in db.query(MouldPMSchedule.pm_code).all()
        if row[0]
    }
    max_seq = 0
    for code in existing_codes:
        match = _SHORT_MPM_RE.match(code)
        if match:
            max_seq = max(max_seq, int(match.group(1)))
    next_seq = max_seq + 1
    candidate = f"MPM-{next_seq:03d}"
    while candidate.upper() in existing_codes:
        next_seq += 1
        candidate = f"MPM-{next_seq:03d}"
    return candidate


def _compute_next_cycle_date(base_date: date, frequency: str) -> date:
    if frequency == "Daily":
        return base_date + timedelta(days=1)
    if frequency == "Quarterly":
        total_months = base_date.month - 1 + 3
        next_year = base_date.year + total_months // 12
        next_month = (total_months % 12) + 1
        last_day = calendar.monthrange(next_year, next_month)[1]
        return date(next_year, next_month, min(base_date.day, last_day))
    # Yearly
    next_year = base_date.year + 1
    last_day = calendar.monthrange(next_year, base_date.month)[1]
    return date(next_year, base_date.month, min(base_date.day, last_day))


def _user_name(user: Optional[User]) -> Optional[str]:
    if user is None:
        return None
    return (
        str(getattr(user, "full_name", "") or "").strip()
        or str(getattr(user, "employee_code", "") or "").strip()
        or f"User #{user.user_id}"
    )


def _serialize_schedule(item: MouldPMSchedule) -> MouldPMScheduleOut:
    return MouldPMScheduleOut(
        schedule_id=item.schedule_id,
        pm_code=item.pm_code,
        mould_id=item.mould_id,
        part_no=item.mould.part_no if item.mould else None,
        mould_name=item.mould.mould_name if item.mould else None,
        frequency=item.frequency,
        scheduled_date=item.scheduled_date,
        status=item.status,
        created_by=item.created_by,
        is_active=bool(item.is_active),
        created_at=item.created_at,
        updated_at=item.updated_at,
    )


def _serialize_inspection(item: MouldPMInspection) -> MouldPMInspectionOut:
    return MouldPMInspectionOut(
        inspection_id=item.inspection_id,
        schedule_id=item.schedule_id,
        pm_code=item.schedule.pm_code if item.schedule else None,
        mould_id=item.mould_id,
        part_no=item.mould.part_no if item.mould else None,
        mould_name=item.mould.mould_name if item.mould else None,
        frequency=item.frequency,
        period_key=item.period_key,
        status=item.status,
        scheduled_date=item.schedule.scheduled_date if item.schedule else None,
        inspection_date=item.inspection_date,
        start_time=item.start_time,
        end_time=item.end_time,
        observations=item.observations,
        rejection_remarks=item.rejection_remarks,
        performed_by=item.performed_by,
        performed_by_name=_user_name(item.performer),
        verified_by=item.verified_by,
        verified_by_name=_user_name(item.verifier),
        approved_by=item.approved_by,
        approved_by_name=_user_name(item.approver),
        submitted_at=item.submitted_at,
        verified_at=item.verified_at,
        approved_at=item.approved_at,
        is_active=bool(item.is_active),
        created_at=item.created_at,
        updated_at=item.updated_at,
        responses=[
            MouldPMResponseOut.model_validate(r)
            for r in sorted(item.responses or [], key=lambda x: x.response_id)
        ],
        spare_parts=[
            MouldPMSparePartOut(
                pm_spare_id=sp.pm_spare_id,
                part_id=sp.part_id,
                part_name=sp.spare_part.PartName if sp.spare_part else None,
                quantity_used=float(sp.quantity_used),
                day_number=sp.day_number,
            )
            for sp in sorted(item.spare_parts or [], key=lambda x: x.pm_spare_id)
        ],
    )


def _load_schedule_by_identifier(
    db: Session,
    identifier: str,
    *,
    include_inactive: bool = False,
) -> Optional[MouldPMSchedule]:
    query = db.query(MouldPMSchedule).options(joinedload(MouldPMSchedule.mould))
    if not include_inactive:
        query = query.filter(MouldPMSchedule.is_active == 1)
    cleaned = str(identifier).strip()
    if cleaned.isdigit():
        return query.filter(MouldPMSchedule.schedule_id == int(cleaned)).first()
    return query.filter(
        func.lower(MouldPMSchedule.pm_code) == cleaned.lower()
    ).first()


def _base_inspection_query(db: Session, *, include_inactive: bool = False):
    query = db.query(MouldPMInspection).options(
        joinedload(MouldPMInspection.schedule),
        joinedload(MouldPMInspection.mould),
        joinedload(MouldPMInspection.performer),
        joinedload(MouldPMInspection.verifier),
        joinedload(MouldPMInspection.approver),
        selectinload(MouldPMInspection.responses),
        selectinload(MouldPMInspection.spare_parts).joinedload(
            MouldPMSparePart.spare_part
        ),
    )
    if not include_inactive:
        query = query.filter(MouldPMInspection.is_active == 1)
    return query


# ============================================================================
# 1. Schedules Endpoints (/api/moulds/pm/schedules)
# ============================================================================


@router.get("/schedules", response_model=MouldPMScheduleListResponse)
def list_mould_pm_schedules(
    search: Optional[str] = Query(default=None),
    mould_id: Optional[int] = Query(default=None, ge=1),
    frequency: Optional[str] = Query(default=None),
    pm_status: Optional[str] = Query(default=None, alias="status"),
    month: Optional[int] = Query(default=None, ge=1, le=12),
    year: Optional[int] = Query(default=None, ge=2000, le=2100),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=200, ge=1, le=500),
    db: Session = Depends(get_db),
    _: User = Depends(_require_pm_access),
) -> MouldPMScheduleListResponse:
    query = (
        db.query(MouldPMSchedule)
        .options(joinedload(MouldPMSchedule.mould))
        .filter(MouldPMSchedule.is_active == 1)
    )

    if mould_id is not None:
        query = query.filter(MouldPMSchedule.mould_id == mould_id)

    if frequency and frequency.strip() in _VALID_FREQUENCIES:
        query = query.filter(MouldPMSchedule.frequency == frequency.strip())

    if pm_status and pm_status.strip():
        query = query.filter(
            MouldPMSchedule.status == pm_status.strip().upper()
        )

    if year is not None:
        query = query.filter(extract("year", MouldPMSchedule.scheduled_date) == year)

    if month is not None:
        query = query.filter(
            extract("month", MouldPMSchedule.scheduled_date) == month
        )

    if search and search.strip():
        like_term = f"%{search.strip()}%"
        query = query.outerjoin(Mould, MouldPMSchedule.mould_id == Mould.mould_id)
        query = query.filter(
            or_(
                MouldPMSchedule.pm_code.ilike(like_term),
                MouldPMSchedule.frequency.ilike(like_term),
                MouldPMSchedule.status.ilike(like_term),
                Mould.part_no.ilike(like_term),
                Mould.mould_name.ilike(like_term),
            )
        )

    total = query.count()
    items = (
        query.order_by(
            MouldPMSchedule.scheduled_date.desc(),
            MouldPMSchedule.schedule_id.desc(),
        )
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )

    return MouldPMScheduleListResponse(
        success=True,
        total=total,
        page=page,
        page_size=page_size,
        items=[_serialize_schedule(i) for i in items],
    )


@router.get(
    "/schedules/{schedule_identifier}",
    response_model=MouldPMScheduleSingleResponse,
)
def get_mould_pm_schedule(
    schedule_identifier: str,
    db: Session = Depends(get_db),
    _: User = Depends(_require_pm_access),
) -> MouldPMScheduleSingleResponse:
    record = _load_schedule_by_identifier(db, schedule_identifier)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Mould PM schedule '{schedule_identifier}' not found.",
        )
    return MouldPMScheduleSingleResponse(
        success=True,
        message="Mould PM schedule fetched successfully.",
        data=_serialize_schedule(record),
    )


@router.post(
    "/schedules",
    response_model=MouldPMScheduleSingleResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_mould_pm_schedule(
    payload: MouldPMScheduleCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_schedule_manager),
) -> MouldPMScheduleSingleResponse:
    mould = (
        db.query(Mould)
        .filter(Mould.mould_id == payload.mould_id, Mould.is_active == 1)
        .first()
    )
    if mould is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Active mould with ID {payload.mould_id} not found.",
        )

    now = datetime.now()
    record = MouldPMSchedule(
        pm_code=_generate_pm_code(db),
        mould_id=mould.mould_id,
        frequency=payload.frequency,
        scheduled_date=payload.scheduled_date,
        status="OPEN",
        created_by=current_user.user_id,
        is_active=True,
        created_at=now,
        updated_at=now,
    )
    db.add(record)
    db.commit()

    loaded = _load_schedule_by_identifier(db, str(record.schedule_id))
    return MouldPMScheduleSingleResponse(
        success=True,
        message=f"Mould PM schedule '{record.pm_code}' created successfully.",
        data=_serialize_schedule(loaded or record),
    )


def _update_schedule_impl(
    schedule_identifier: str,
    payload: MouldPMScheduleUpdate,
    db: Session,
) -> MouldPMScheduleSingleResponse:
    record = _load_schedule_by_identifier(db, schedule_identifier)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Mould PM schedule '{schedule_identifier}' not found.",
        )

    if payload.mould_id is not None:
        mould = (
            db.query(Mould)
            .filter(Mould.mould_id == payload.mould_id, Mould.is_active == 1)
            .first()
        )
        if mould is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Active mould with ID {payload.mould_id} not found.",
            )
        record.mould_id = mould.mould_id

    if payload.frequency is not None:
        record.frequency = payload.frequency
    if payload.scheduled_date is not None:
        record.scheduled_date = payload.scheduled_date

    record.updated_at = datetime.now()
    db.commit()

    loaded = _load_schedule_by_identifier(db, str(record.schedule_id))
    return MouldPMScheduleSingleResponse(
        success=True,
        message=f"Mould PM schedule '{record.pm_code}' updated successfully.",
        data=_serialize_schedule(loaded or record),
    )


@router.put(
    "/schedules/{schedule_identifier}",
    response_model=MouldPMScheduleSingleResponse,
)
def update_mould_pm_schedule_put(
    schedule_identifier: str,
    payload: MouldPMScheduleUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(_require_schedule_manager),
) -> MouldPMScheduleSingleResponse:
    return _update_schedule_impl(schedule_identifier, payload, db)


@router.patch(
    "/schedules/{schedule_identifier}",
    response_model=MouldPMScheduleSingleResponse,
)
def update_mould_pm_schedule_patch(
    schedule_identifier: str,
    payload: MouldPMScheduleUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(_require_schedule_manager),
) -> MouldPMScheduleSingleResponse:
    return _update_schedule_impl(schedule_identifier, payload, db)


@router.delete(
    "/schedules/{schedule_identifier}",
    response_model=MouldPMScheduleDeleteResponse,
)
def delete_mould_pm_schedule(
    schedule_identifier: str,
    db: Session = Depends(get_db),
    _: User = Depends(_require_schedule_manager),
) -> MouldPMScheduleDeleteResponse:
    record = _load_schedule_by_identifier(db, schedule_identifier)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Mould PM schedule '{schedule_identifier}' not found.",
        )

    record.is_active = False
    record.updated_at = datetime.now()
    db.commit()

    return MouldPMScheduleDeleteResponse(
        success=True,
        message=f"Mould PM schedule '{record.pm_code}' deleted successfully.",
        schedule_id=record.schedule_id,
        pm_code=record.pm_code,
    )


# ============================================================================
# 2. Checksheet Templates (Empty-Safe — 0 rows until seeded)
# ============================================================================


@router.get("/templates", response_model=MouldPMTemplateListResponse)
def list_mould_pm_templates(
    frequency: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(_require_pm_access),
) -> MouldPMTemplateListResponse:
    query = db.query(MouldPMChecksheetTemplate).filter(
        MouldPMChecksheetTemplate.is_active == 1
    )
    if frequency and frequency.strip():
        freq_clean = frequency.strip()
        if freq_clean not in _VALID_FREQUENCIES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Frequency must be one of: Daily, Quarterly, Yearly.",
            )
        query = query.filter(MouldPMChecksheetTemplate.frequency == freq_clean)

    items = query.order_by(
        MouldPMChecksheetTemplate.sr_no.asc(),
        MouldPMChecksheetTemplate.template_id.asc(),
    ).all()
    return MouldPMTemplateListResponse(
        success=True,
        total=len(items),
        items=[MouldPMTemplateOut.model_validate(t) for t in items],
    )


# ============================================================================
# 3. History & Inspection Lookups
# ============================================================================


@router.get("/history", response_model=MouldPMInspectionListResponse)
def list_mould_pm_history(
    search: Optional[str] = Query(default=None),
    mould_id: Optional[int] = Query(default=None, ge=1),
    frequency: Optional[str] = Query(default=None),
    pm_status: Optional[str] = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=200, ge=1, le=500),
    db: Session = Depends(get_db),
    _: User = Depends(_require_pm_access),
) -> MouldPMInspectionListResponse:
    query = _base_inspection_query(db).filter(
        MouldPMInspection.status != "OPEN"
    )

    if mould_id is not None:
        query = query.filter(MouldPMInspection.mould_id == mould_id)

    if frequency and frequency.strip() in _VALID_FREQUENCIES:
        query = query.filter(MouldPMInspection.frequency == frequency.strip())

    if pm_status and pm_status.strip():
        query = query.filter(
            MouldPMInspection.status == pm_status.strip().upper()
        )

    if search and search.strip():
        like_term = f"%{search.strip()}%"
        query = query.outerjoin(
            Mould, MouldPMInspection.mould_id == Mould.mould_id
        ).outerjoin(
            MouldPMSchedule,
            MouldPMInspection.schedule_id == MouldPMSchedule.schedule_id,
        )
        query = query.filter(
            or_(
                MouldPMSchedule.pm_code.ilike(like_term),
                MouldPMInspection.frequency.ilike(like_term),
                MouldPMInspection.status.ilike(like_term),
                Mould.part_no.ilike(like_term),
                Mould.mould_name.ilike(like_term),
            )
        )

    total = query.count()
    items = (
        query.order_by(
            MouldPMInspection.updated_at.desc(),
            MouldPMInspection.inspection_id.desc(),
        )
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )

    return MouldPMInspectionListResponse(
        success=True,
        total=total,
        page=page,
        page_size=page_size,
        items=[_serialize_inspection(i) for i in items],
    )


@router.get(
    "/inspections/by-schedule/{schedule_identifier}",
    response_model=MouldPMInspectionListResponse,
)
def get_mould_pm_inspections_by_schedule(
    schedule_identifier: str,
    period_key: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(_require_pm_access),
) -> MouldPMInspectionListResponse:
    schedule = _load_schedule_by_identifier(db, schedule_identifier)
    if schedule is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Mould PM schedule '{schedule_identifier}' not found.",
        )

    query = _base_inspection_query(db).filter(
        MouldPMInspection.schedule_id == schedule.schedule_id
    )
    if period_key and period_key.strip():
        query = query.filter(MouldPMInspection.period_key == period_key.strip())

    items = query.order_by(MouldPMInspection.inspection_id.desc()).all()
    return MouldPMInspectionListResponse(
        success=True,
        total=len(items),
        page=1,
        page_size=len(items) or 1,
        items=[_serialize_inspection(i) for i in items],
    )


@router.get(
    "/inspections/{inspection_id}",
    response_model=MouldPMInspectionSingleResponse,
)
def get_mould_pm_inspection(
    inspection_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(_require_pm_access),
) -> MouldPMInspectionSingleResponse:
    record = (
        _base_inspection_query(db)
        .filter(MouldPMInspection.inspection_id == inspection_id)
        .first()
    )
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Mould PM inspection {inspection_id} not found.",
        )
    return MouldPMInspectionSingleResponse(
        success=True,
        message="Mould PM inspection fetched successfully.",
        data=_serialize_inspection(record),
    )


# ============================================================================
# 4. Inspection Workflow: Draft -> Submit -> Verify -> Approve / Reject
# ============================================================================


@router.post(
    "/inspections/draft",
    response_model=MouldPMInspectionSingleResponse,
)
def save_mould_pm_inspection_draft(
    payload: MouldPMInspectionDraftIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_technician),
) -> MouldPMInspectionSingleResponse:
    schedule = (
        db.query(MouldPMSchedule)
        .filter(
            MouldPMSchedule.schedule_id == payload.schedule_id,
            MouldPMSchedule.is_active == 1,
        )
        .first()
    )
    if schedule is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Active Mould PM schedule {payload.schedule_id} not found.",
        )

    # Validate spare parts strictly against dbo.moulds_spare_parts(PartId)
    if payload.spare_parts is not None:
        part_ids = {sp.part_id for sp in payload.spare_parts}
        if part_ids:
            valid_ids = {
                row[0]
                for row in db.query(MouldSparePart.PartId)
                .filter(
                    MouldSparePart.PartId.in_(part_ids),
                    MouldSparePart.is_active == 1,
                )
                .all()
            }
            missing = sorted(part_ids - valid_ids)
            if missing:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Invalid or inactive Mould Spare Part ID(s): {missing}",
                )

    record = None
    if payload.inspection_id is not None:
        record = (
            _base_inspection_query(db)
            .filter(MouldPMInspection.inspection_id == payload.inspection_id)
            .first()
        )
        if record is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Mould PM inspection {payload.inspection_id} not found.",
            )
    else:
        existing_q = _base_inspection_query(db).filter(
            MouldPMInspection.schedule_id == schedule.schedule_id
        )
        if payload.period_key:
            existing_q = existing_q.filter(
                MouldPMInspection.period_key == payload.period_key
            )
        record = existing_q.order_by(
            MouldPMInspection.inspection_id.desc()
        ).first()

    now = datetime.now()
    if record is not None:
        if record.status not in _TECHNICIAN_EDITABLE_STATUSES:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Inspection {record.inspection_id} is '{record.status}' and cannot be edited by Technician.",
            )
    else:
        default_period = (
            payload.period_key
            or (
                schedule.scheduled_date.strftime("%Y-%m")
                if schedule.frequency == "Daily"
                else None
            )
        )
        record = MouldPMInspection(
            schedule_id=schedule.schedule_id,
            mould_id=schedule.mould_id,
            frequency=schedule.frequency,
            period_key=default_period,
            status="DRAFT",
            is_active=True,
            created_at=now,
            updated_at=now,
        )
        db.add(record)

    record.status = "DRAFT"
    record.performed_by = current_user.user_id
    if payload.inspection_date is not None:
        record.inspection_date = payload.inspection_date
    elif record.inspection_date is None:
        record.inspection_date = schedule.scheduled_date
    if payload.start_time is not None:
        record.start_time = payload.start_time
    if payload.end_time is not None:
        record.end_time = payload.end_time
    if payload.observations is not None:
        record.observations = payload.observations
    record.updated_at = now

    if payload.responses is not None:
        record.responses = [
            MouldPMResponse(
                template_id=r.template_id,
                day_number=r.day_number,
                observation=r.observation,
                judge=r.judge,
                action_taken=r.action_taken,
                decision=r.decision,
            )
            for r in payload.responses
        ]

    if payload.spare_parts is not None:
        record.spare_parts = [
            MouldPMSparePart(
                part_id=sp.part_id,
                quantity_used=sp.quantity_used,
                day_number=sp.day_number,
            )
            for sp in payload.spare_parts
        ]

    if schedule.status in _TECHNICIAN_EDITABLE_STATUSES:
        schedule.status = "DRAFT"
        schedule.updated_at = now

    db.commit()
    loaded = (
        _base_inspection_query(db)
        .filter(MouldPMInspection.inspection_id == record.inspection_id)
        .first()
    )
    return MouldPMInspectionSingleResponse(
        success=True,
        message="Mould PM checksheet draft saved successfully.",
        data=_serialize_inspection(loaded or record),
    )


@router.post(
    "/inspections/{inspection_id}/submit",
    response_model=MouldPMInspectionSingleResponse,
)
def submit_mould_pm_inspection(
    inspection_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_technician),
) -> MouldPMInspectionSingleResponse:
    record = (
        _base_inspection_query(db)
        .filter(MouldPMInspection.inspection_id == inspection_id)
        .first()
    )
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Mould PM inspection {inspection_id} not found.",
        )

    if record.status not in _TECHNICIAN_EDITABLE_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Inspection {inspection_id} cannot be submitted from status '{record.status}'.",
        )

    now = datetime.now()
    record.status = "PENDING_ENGINEER_REVIEW"
    record.performed_by = current_user.user_id
    record.submitted_at = now
    record.rejection_remarks = None
    record.updated_at = now

    if record.schedule:
        record.schedule.status = "PENDING_ENGINEER_REVIEW"
        record.schedule.updated_at = now

    db.commit()
    loaded = (
        _base_inspection_query(db)
        .filter(MouldPMInspection.inspection_id == record.inspection_id)
        .first()
    )
    return MouldPMInspectionSingleResponse(
        success=True,
        message="Mould PM checksheet submitted for Engineer review.",
        data=_serialize_inspection(loaded or record),
    )


@router.post(
    "/inspections/{inspection_id}/verify",
    response_model=MouldPMInspectionSingleResponse,
)
def verify_mould_pm_inspection(
    inspection_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_engineer),
) -> MouldPMInspectionSingleResponse:
    record = (
        _base_inspection_query(db)
        .filter(MouldPMInspection.inspection_id == inspection_id)
        .first()
    )
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Mould PM inspection {inspection_id} not found.",
        )

    if record.status != "PENDING_ENGINEER_REVIEW":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Only PENDING_ENGINEER_REVIEW inspections can be verified (current status: '{record.status}').",
        )

    now = datetime.now()
    record.status = "PENDING_ADMIN_APPROVAL"
    record.verified_by = current_user.user_id
    record.verified_at = now
    record.updated_at = now

    if record.schedule:
        record.schedule.status = "PENDING_ADMIN_APPROVAL"
        record.schedule.updated_at = now

    db.commit()
    loaded = (
        _base_inspection_query(db)
        .filter(MouldPMInspection.inspection_id == record.inspection_id)
        .first()
    )
    return MouldPMInspectionSingleResponse(
        success=True,
        message="Mould PM checksheet verified by Engineer and sent for Admin approval.",
        data=_serialize_inspection(loaded or record),
    )


@router.post(
    "/inspections/{inspection_id}/approve",
    response_model=MouldPMInspectionSingleResponse,
)
def approve_mould_pm_inspection(
    inspection_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_admin),
) -> MouldPMInspectionSingleResponse:
    record = (
        _base_inspection_query(db)
        .filter(MouldPMInspection.inspection_id == inspection_id)
        .first()
    )
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Mould PM inspection {inspection_id} not found.",
        )

    if record.status != "PENDING_ADMIN_APPROVAL":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Only PENDING_ADMIN_APPROVAL inspections can be approved (current status: '{record.status}').",
        )

    now = datetime.now()
    record.status = "CLOSED"
    record.approved_by = current_user.user_id
    record.approved_at = now
    record.rejection_remarks = None
    record.updated_at = now

    base_date = (
        record.schedule.scheduled_date
        if record.schedule and record.schedule.scheduled_date
        else (record.inspection_date or now.date())
    )
    if record.schedule:
        record.schedule.status = "CLOSED"
        record.schedule.updated_at = now

    # Auto-create next cycle schedule (idempotent): Daily +1d, Quarterly +3m, Yearly +1y
    next_date = _compute_next_cycle_date(base_date, record.frequency)
    existing_next = (
        db.query(MouldPMSchedule)
        .options(joinedload(MouldPMSchedule.mould))
        .filter(
            MouldPMSchedule.mould_id == record.mould_id,
            MouldPMSchedule.frequency == record.frequency,
            MouldPMSchedule.scheduled_date == next_date,
            MouldPMSchedule.is_active == 1,
        )
        .first()
    )
    if existing_next is None:
        next_sched = MouldPMSchedule(
            pm_code=_generate_pm_code(db),
            mould_id=record.mould_id,
            frequency=record.frequency,
            scheduled_date=next_date,
            status="OPEN",
            created_by=current_user.user_id,
            is_active=True,
            created_at=now,
            updated_at=now,
        )
        db.add(next_sched)
        db.flush()
        next_sched_id = next_sched.schedule_id
    else:
        next_sched_id = existing_next.schedule_id

    db.commit()

    loaded = (
        _base_inspection_query(db)
        .filter(MouldPMInspection.inspection_id == record.inspection_id)
        .first()
    )
    loaded_next = _load_schedule_by_identifier(db, str(next_sched_id))
    return MouldPMInspectionSingleResponse(
        success=True,
        message=(
            f"Mould PM checksheet approved & closed. "
            f"Next {record.frequency} cycle scheduled for {next_date.isoformat()}."
        ),
        data=_serialize_inspection(loaded or record),
        next_schedule=_serialize_schedule(loaded_next) if loaded_next else None,
    )


@router.post(
    "/inspections/{inspection_id}/reject",
    response_model=MouldPMInspectionSingleResponse,
)
def reject_mould_pm_inspection(
    inspection_id: int,
    payload: MouldPMRejectIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_reviewer),
) -> MouldPMInspectionSingleResponse:
    record = (
        _base_inspection_query(db)
        .filter(MouldPMInspection.inspection_id == inspection_id)
        .first()
    )
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Mould PM inspection {inspection_id} not found.",
        )

    if record.status == "CLOSED":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Inspection {inspection_id} is already CLOSED and cannot be rejected.",
        )

    remarks = payload.rejection_remarks.strip()
    if not remarks:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Rejection remarks are required.",
        )

    now = datetime.now()
    next_status = (
        "REJECTED_BY_ADMIN" if _is_admin(current_user) else "REJECTED_BY_ENGINEER"
    )
    record.status = next_status
    record.rejection_remarks = remarks
    record.updated_at = now

    if record.schedule:
        record.schedule.status = next_status
        record.schedule.updated_at = now

    db.commit()
    loaded = (
        _base_inspection_query(db)
        .filter(MouldPMInspection.inspection_id == record.inspection_id)
        .first()
    )
    return MouldPMInspectionSingleResponse(
        success=True,
        message=f"Mould PM checksheet rejected ({next_status}) and returned to Technician.",
        data=_serialize_inspection(loaded or record),
    )
