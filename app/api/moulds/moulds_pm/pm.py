import calendar
from datetime import date, datetime, timedelta
from decimal import Decimal
import json
import re
from typing import Any, Dict, Optional
import uuid

from fastapi import APIRouter, Body, Depends, HTTPException, Query, status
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
from app.models.moulds.moulds_inventory.spare_part import (
    MouldSparePart,
    MouldSparePartTransaction,
)
from app.models.user import User
from app.schemas.moulds.moulds_pm.pm import (
    MouldPMDayActionIn,
    MouldPMDayStateOut,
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
_PERIOD_KEY_RE = re.compile(r"^(\d{4})-(\d{2})$")
_VALID_FREQUENCIES = ("Daily", "Quarterly", "Yearly")
_TECHNICIAN_EDITABLE_STATUSES = (
    "OPEN",
    "DRAFT",
    "REJECTED_BY_ENGINEER",
    "REJECTED_BY_ADMIN",
)
_LOCKED_DAY_STATUSES = (
    "PENDING_ENGINEER_REVIEW",
    "PENDING_ADMIN_APPROVAL",
    "CLOSED",
)


# ============================================================================
# Per-Day Metadata & Spare-Parts Deduction Helpers
# ============================================================================


def _extract_day_meta(observations: Optional[str]) -> Dict[str, Dict[str, Any]]:
    if not observations or not isinstance(observations, str):
        return {}
    try:
        parsed = json.loads(observations)
        if isinstance(parsed, dict):
            raw = parsed.get("__day_meta__")
            if isinstance(raw, dict):
                cleaned: Dict[str, Dict[str, Any]] = {}
                for k, v in raw.items():
                    if isinstance(v, dict):
                        cleaned[str(k)] = dict(v)
                return cleaned
    except Exception:
        pass
    return {}


def _merge_day_meta(
    observations: Optional[str],
    day_meta: Dict[str, Dict[str, Any]],
) -> str:
    base: Dict[str, Any] = {}
    if observations and isinstance(observations, str):
        try:
            parsed = json.loads(observations)
            if isinstance(parsed, dict):
                base = dict(parsed)
            else:
                base = {"notes": observations}
        except Exception:
            base = {"notes": observations}
    base["__day_meta__"] = day_meta
    return json.dumps(base, ensure_ascii=False)


def _resolve_target_day(
    record: MouldPMInspection,
    explicit_day: Optional[int] = None,
) -> int:
    if explicit_day is not None and 1 <= int(explicit_day) <= 31:
        return int(explicit_day)
    if record.inspection_date is not None:
        return int(record.inspection_date.day)
    if record.schedule is not None and record.schedule.scheduled_date is not None:
        return int(record.schedule.scheduled_date.day)
    return int(date.today().day)


def _build_date_for_day(record: MouldPMInspection, day_number: int) -> date:
    if record.period_key:
        m = _PERIOD_KEY_RE.match(str(record.period_key).strip())
        if m:
            year, month = int(m.group(1)), int(m.group(2))
            if 1 <= month <= 12:
                last_day = calendar.monthrange(year, month)[1]
                return date(year, month, min(max(1, day_number), last_day))
    base = (
        record.schedule.scheduled_date
        if record.schedule and record.schedule.scheduled_date
        else (record.inspection_date or date.today())
    )
    last_day = calendar.monthrange(base.year, base.month)[1]
    return date(base.year, base.month, min(max(1, day_number), last_day))


def _get_day_status(
    record: MouldPMInspection,
    day_meta: Dict[str, Dict[str, Any]],
    day_number: int,
) -> str:
    entry = day_meta.get(str(day_number))
    if entry and entry.get("status"):
        return str(entry["status"])
    # Backward compatibility: if inspection has no __day_meta__ yet and matches the single day
    if not day_meta:
        fallback_day = (
            record.inspection_date.day
            if record.inspection_date
            else (
                record.schedule.scheduled_date.day
                if record.schedule and record.schedule.scheduled_date
                else None
            )
        )
        if fallback_day == day_number:
            return record.status
    return "OPEN"


def _derive_stock_status(available_stock: int, min_stock: int) -> str:
    if available_stock <= 0:
        return "Out of Stock"
    if available_stock < min_stock:
        return "Low Stock"
    return "In Stock"


def _deduct_mould_pm_spare_parts(
    db: Session,
    record: MouldPMInspection,
    current_user: User,
    now: datetime,
    target_day: Optional[int],
) -> None:
    """Validate & atomically deduct Mould Spare Parts on PM submit.

    - Strictly queries dbo.moulds_spare_parts (never dbo.SpareParts).
    - Prevents negative stock (returns 400 if insufficient).
    - Idempotent per (inspection_id, day_number) via issued_to_reference so
      resubmitting after rejection only deducts incremental positive quantities.
    """
    is_daily = record.frequency == "Daily"
    relevant_parts = [
        sp
        for sp in (record.spare_parts or [])
        if (not is_daily)
        or (target_day is None)
        or (sp.day_number == target_day)
        or (sp.day_number is None)
    ]
    if not relevant_parts:
        return

    requested_by_part: Dict[int, int] = {}
    for sp in relevant_parts:
        qty_dec = Decimal(str(sp.quantity_used))
        if qty_dec <= 0 or qty_dec != qty_dec.to_integral_value():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Spare part ID {sp.part_id} quantity_used ({sp.quantity_used}) "
                    "must be a positive whole number."
                ),
            )
        requested_by_part[sp.part_id] = requested_by_part.get(sp.part_id, 0) + int(
            qty_dec
        )

    pm_code = record.schedule.pm_code if record.schedule else f"SCH-{record.schedule_id}"
    ref_key = (
        f"PM:{pm_code}|INS:{record.inspection_id}|DAY:{target_day}"
        if is_daily and target_day is not None
        else f"PM:{pm_code}|INS:{record.inspection_id}"
    )

    existing_txns = (
        db.query(
            MouldSparePartTransaction.PartId,
            func.coalesce(func.sum(MouldSparePartTransaction.quantity), 0),
        )
        .filter(
            MouldSparePartTransaction.issued_to_reference == ref_key,
            MouldSparePartTransaction.transaction_type.in_(["OUT", "DEDUCT"]),
        )
        .group_by(MouldSparePartTransaction.PartId)
        .all()
    )
    already_deducted: Dict[int, int] = {
        int(part_id): int(total_qty) for part_id, total_qty in existing_txns
    }

    mould_label = (
        f"{record.mould.part_no} - {record.mould.mould_name}"
        if record.mould
        else None
    )
    actor_name = _user_name(current_user)
    day_suffix = f" (Day {target_day})" if is_daily and target_day is not None else ""
    purpose_text = (
        f"Mould PM ({record.frequency}) {pm_code} / Inspection #{record.inspection_id}{day_suffix}"
    )

    for part_id, total_req_qty in requested_by_part.items():
        delta = total_req_qty - already_deducted.get(part_id, 0)
        if delta <= 0:
            continue

        part = (
            db.query(MouldSparePart)
            .filter(
                MouldSparePart.PartId == part_id,
                MouldSparePart.is_active == 1,
            )
            .first()
        )
        if part is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid or inactive Mould Spare Part ID: {part_id}",
            )

        previous_stock = int(part.AvailableStock or 0)
        if previous_stock < delta:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Insufficient stock for Mould Spare Part '{part.PartName}' "
                    f"(Available: {previous_stock}, Requested: {delta})."
                ),
            )

        updated_stock = previous_stock - delta
        part.AvailableStock = updated_stock
        part.Status = _derive_stock_status(updated_stock, int(part.MinStock or 0))
        part.updated_by = current_user.user_id
        part.updated_at = now

        txn = MouldSparePartTransaction(
            transaction_code=f"MTXN-{now.strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}",
            PartId=part.PartId,
            part_name=part.PartName,
            transaction_type="OUT",
            quantity=delta,
            previous_stock=previous_stock,
            updated_stock=updated_stock,
            mould_id=record.mould_id,
            mould_name=mould_label,
            issued_to_reference=ref_key,
            purpose=purpose_text,
            transaction_date=now,
            updated_by_user_id=current_user.user_id,
            updated_by_name=actor_name,
            created_by=current_user.user_id,
            updated_by=current_user.user_id,
            created_at=now,
            updated_at=now,
        )
        db.add(txn)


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


def _add_months_clamped(base_date: date, months: int) -> date:
    total_months = (base_date.month - 1) + months
    next_year = base_date.year + total_months // 12
    next_month = (total_months % 12) + 1
    last_day = calendar.monthrange(next_year, next_month)[1]
    return date(next_year, next_month, min(base_date.day, last_day))


def _compute_next_cycle_date(base_date: date, frequency: str) -> date:
    if frequency == "Daily":
        return base_date + timedelta(days=1)
    if frequency == "Quarterly":
        return _add_months_clamped(base_date, 3)
    # Yearly (+12 months, handles Feb 29 -> Feb 28 safely)
    return _add_months_clamped(base_date, 12)


def _compute_auto_schedule_dates(base_date: date, frequency: str) -> list[date]:
    """Return the list of upcoming cycle dates to auto-ensure alongside base_date.

    - Daily: all remaining days of base_date's month (base_date + 1 .. month_end).
    - Quarterly: next cycle at +3 months (clamped to month end, e.g., Jan 31 -> Apr 30).
    - Yearly: next cycle at +1 year (clamped to month end, e.g., Feb 29 -> Feb 28).
    """
    if frequency == "Daily":
        last_day = calendar.monthrange(base_date.year, base_date.month)[1]
        return [
            date(base_date.year, base_date.month, d)
            for d in range(base_date.day + 1, last_day + 1)
        ]
    if frequency == "Quarterly":
        return [_add_months_clamped(base_date, 3)]
    if frequency == "Yearly":
        return [_add_months_clamped(base_date, 12)]
    return []


def _ensure_schedule_dates(
    db: Session,
    *,
    mould_id: int,
    frequency: str,
    target_dates: list[date],
    created_by: int,
    now: datetime,
) -> list[MouldPMSchedule]:
    """Idempotently ensure active schedules exist for every date in target_dates.

    Never creates duplicate active rows for the same (mould_id, frequency, scheduled_date).
    """
    if not target_dates:
        return []

    unique_dates = sorted(set(target_dates))
    existing_rows = (
        db.query(MouldPMSchedule)
        .filter(
            MouldPMSchedule.mould_id == mould_id,
            MouldPMSchedule.frequency == frequency,
            MouldPMSchedule.scheduled_date.in_(unique_dates),
            MouldPMSchedule.is_active == 1,
        )
        .all()
    )
    existing_by_date = {row.scheduled_date: row for row in existing_rows}

    created_rows: list[MouldPMSchedule] = []
    for d in unique_dates:
        if d in existing_by_date:
            continue
        sched = MouldPMSchedule(
            pm_code=_generate_pm_code(db),
            mould_id=mould_id,
            frequency=frequency,
            scheduled_date=d,
            status="OPEN",
            created_by=created_by,
            is_active=True,
            created_at=now,
            updated_at=now,
        )
        db.add(sched)
        db.flush()
        existing_by_date[d] = sched
        created_rows.append(sched)

    return [existing_by_date[d] for d in unique_dates]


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
    day_meta = _extract_day_meta(item.observations)
    day_statuses: Dict[str, str] = {}
    day_verified_by: Dict[str, str] = {}
    day_approved_by: Dict[str, str] = {}
    day_rejection_remarks: Dict[str, str] = {}
    day_details: Dict[str, MouldPMDayStateOut] = {}

    for day_key, entry in day_meta.items():
        st = str(entry.get("status") or "OPEN")
        day_statuses[day_key] = st
        if entry.get("verified_by_name"):
            day_verified_by[day_key] = str(entry["verified_by_name"])
        if entry.get("approved_by_name"):
            day_approved_by[day_key] = str(entry["approved_by_name"])
        if entry.get("rejection_remarks"):
            day_rejection_remarks[day_key] = str(entry["rejection_remarks"])
        day_details[day_key] = MouldPMDayStateOut(
            status=st,
            performed_by=entry.get("performed_by"),
            performed_by_name=entry.get("performed_by_name"),
            verified_by=entry.get("verified_by"),
            verified_by_name=entry.get("verified_by_name"),
            approved_by=entry.get("approved_by"),
            approved_by_name=entry.get("approved_by_name"),
            rejection_remarks=entry.get("rejection_remarks"),
            submitted_at=entry.get("submitted_at"),
            verified_at=entry.get("verified_at"),
            approved_at=entry.get("approved_at"),
        )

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
        day_statuses=day_statuses,
        day_verified_by=day_verified_by,
        day_approved_by=day_approved_by,
        day_rejection_remarks=day_rejection_remarks,
        day_details=day_details,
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
    existing_primary = (
        db.query(MouldPMSchedule)
        .filter(
            MouldPMSchedule.mould_id == mould.mould_id,
            MouldPMSchedule.frequency == payload.frequency,
            MouldPMSchedule.scheduled_date == payload.scheduled_date,
            MouldPMSchedule.is_active == 1,
        )
        .first()
    )

    if existing_primary is not None:
        record = existing_primary
    else:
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
        db.flush()

    # Cycle-based automatic scheduling (idempotent — no duplicates for same mould+frequency+date)
    follow_up_dates = _compute_auto_schedule_dates(
        payload.scheduled_date, payload.frequency
    )
    ensured_follow_ups = _ensure_schedule_dates(
        db,
        mould_id=mould.mould_id,
        frequency=payload.frequency,
        target_dates=follow_up_dates,
        created_by=current_user.user_id,
        now=now,
    )
    db.commit()

    loaded = _load_schedule_by_identifier(db, str(record.schedule_id))
    extra_note = (
        f" (+{len(ensured_follow_ups)} cycle occurrence(s) ensured)"
        if ensured_follow_ups
        else ""
    )
    return MouldPMScheduleSingleResponse(
        success=True,
        message=f"Mould PM schedule '{record.pm_code}' saved successfully{extra_note}.",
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

    if schedule.frequency == "Daily":
        effective_period = (
            period_key.strip()
            if period_key and period_key.strip()
            else (
                schedule.scheduled_date.strftime("%Y-%m")
                if schedule.scheduled_date
                else None
            )
        )
        query = _base_inspection_query(db).filter(
            MouldPMInspection.mould_id == schedule.mould_id,
            MouldPMInspection.frequency == "Daily",
        )
        if effective_period:
            query = query.filter(
                MouldPMInspection.period_key == effective_period
            )
        all_month_items = query.order_by(
            MouldPMInspection.inspection_id.desc()
        ).all()
        own_items = [
            i for i in all_month_items if i.schedule_id == schedule.schedule_id
        ]
        sibling_items = [
            i for i in all_month_items if i.schedule_id != schedule.schedule_id
        ]
        items = own_items + sibling_items
    else:
        query = _base_inspection_query(db).filter(
            MouldPMInspection.schedule_id == schedule.schedule_id
        )
        if period_key and period_key.strip():
            query = query.filter(
                MouldPMInspection.period_key == period_key.strip()
            )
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
    is_daily = schedule.frequency == "Daily"
    existing_day_meta: Dict[str, Dict[str, Any]] = {}
    target_day: Optional[int] = None

    if record is not None:
        existing_day_meta = _extract_day_meta(record.observations)
        if is_daily:
            target_day = payload.day_number or (
                payload.inspection_date.day if payload.inspection_date else None
            )
            if target_day is not None:
                day_status = _get_day_status(record, existing_day_meta, target_day)
                if day_status not in _TECHNICIAN_EDITABLE_STATUSES:
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail=(
                            f"Day {target_day} of inspection {record.inspection_id} is "
                            f"'{day_status}' and cannot be edited by Technician."
                        ),
                    )
            elif record.status not in _TECHNICIAN_EDITABLE_STATUSES and not existing_day_meta:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"Inspection {record.inspection_id} is '{record.status}' and cannot be edited by Technician.",
                )
        else:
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
                if is_daily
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
        if is_daily:
            target_day = payload.day_number or (
                payload.inspection_date.day
                if payload.inspection_date
                else schedule.scheduled_date.day
            )

    if is_daily:
        if target_day is not None:
            day_key = str(target_day)
            prev_entry = dict(existing_day_meta.get(day_key) or {})
            prev_entry["status"] = "DRAFT"
            prev_entry["performed_by"] = current_user.user_id
            prev_entry["performed_by_name"] = _user_name(current_user)
            existing_day_meta[day_key] = prev_entry
        if record.status in _TECHNICIAN_EDITABLE_STATUSES:
            record.status = "DRAFT"
    else:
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
        record.observations = (
            _merge_day_meta(payload.observations, existing_day_meta)
            if is_daily and existing_day_meta
            else payload.observations
        )
    elif is_daily and existing_day_meta:
        record.observations = _merge_day_meta(record.observations, existing_day_meta)

    record.updated_at = now

    if payload.responses is not None:
        if is_daily and target_day is not None:
            locked_days = {
                int(k)
                for k, v in existing_day_meta.items()
                if k.isdigit() and v.get("status") in _LOCKED_DAY_STATUSES
            }
            payload_days = {
                r.day_number for r in payload.responses if r.day_number is not None
            }
            if payload_days and payload_days == {target_day}:
                # Scoped draft for target_day only — keep all other days intact
                preserved = [
                    r for r in (record.responses or []) if r.day_number != target_day
                ]
                updated_day_rows = [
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
                record.responses = preserved + updated_day_rows
            else:
                # Full-grid draft — preserve locked days, update unlocked days
                preserved_locked = [
                    r
                    for r in (record.responses or [])
                    if r.day_number is not None and int(r.day_number) in locked_days
                ]
                incoming_unlocked = [
                    MouldPMResponse(
                        template_id=r.template_id,
                        day_number=r.day_number,
                        observation=r.observation,
                        judge=r.judge,
                        action_taken=r.action_taken,
                        decision=r.decision,
                    )
                    for r in payload.responses
                    if r.day_number is None or int(r.day_number) not in locked_days
                ]
                record.responses = preserved_locked + incoming_unlocked
        else:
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
        if is_daily and target_day is not None:
            locked_days = {
                int(k)
                for k, v in existing_day_meta.items()
                if k.isdigit() and v.get("status") in _LOCKED_DAY_STATUSES
            }
            payload_sp_days = {
                sp.day_number for sp in payload.spare_parts if sp.day_number is not None
            }
            if payload_sp_days and payload_sp_days == {target_day}:
                preserved_sp = [
                    sp
                    for sp in (record.spare_parts or [])
                    if sp.day_number != target_day
                ]
                record.spare_parts = preserved_sp + [
                    MouldPMSparePart(
                        part_id=sp.part_id,
                        quantity_used=sp.quantity_used,
                        day_number=sp.day_number or target_day,
                    )
                    for sp in payload.spare_parts
                ]
            else:
                preserved_locked_sp = [
                    sp
                    for sp in (record.spare_parts or [])
                    if sp.day_number is not None and int(sp.day_number) in locked_days
                ]
                incoming_unlocked_sp = [
                    MouldPMSparePart(
                        part_id=sp.part_id,
                        quantity_used=sp.quantity_used,
                        day_number=sp.day_number or target_day,
                    )
                    for sp in payload.spare_parts
                    if sp.day_number is None or int(sp.day_number) not in locked_days
                ]
                record.spare_parts = preserved_locked_sp + incoming_unlocked_sp
        else:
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
    payload: Optional[MouldPMDayActionIn] = Body(default=None),
    day_number: Optional[int] = Query(default=None, ge=1, le=31),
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

    is_daily = record.frequency == "Daily"
    day_meta = _extract_day_meta(record.observations)
    explicit_day = (payload.day_number if payload else None) or day_number
    target_day = _resolve_target_day(record, explicit_day) if is_daily else None

    if is_daily:
        day_status = _get_day_status(record, day_meta, target_day)
        if day_status not in _TECHNICIAN_EDITABLE_STATUSES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Day {target_day} of inspection {inspection_id} cannot be "
                    f"submitted from status '{day_status}'."
                ),
            )
    else:
        if record.status not in _TECHNICIAN_EDITABLE_STATUSES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Inspection {inspection_id} cannot be submitted from status '{record.status}'.",
            )

    # If submit payload carries spare_parts, merge them before deducting stock
    if payload is not None and payload.spare_parts is not None:
        if is_daily and target_day is not None:
            preserved_sp = [
                sp for sp in (record.spare_parts or []) if sp.day_number != target_day
            ]
            record.spare_parts = preserved_sp + [
                MouldPMSparePart(
                    part_id=sp.part_id,
                    quantity_used=sp.quantity_used,
                    day_number=sp.day_number or target_day,
                )
                for sp in payload.spare_parts
            ]
        else:
            record.spare_parts = [
                MouldPMSparePart(
                    part_id=sp.part_id,
                    quantity_used=sp.quantity_used,
                    day_number=sp.day_number,
                )
                for sp in payload.spare_parts
            ]

    now = datetime.now()
    # Atomic Mould Spare Parts validation & stock deduction (rolls back on 400)
    _deduct_mould_pm_spare_parts(db, record, current_user, now, target_day)

    if is_daily and target_day is not None:
        day_key = str(target_day)
        entry = dict(day_meta.get(day_key) or {})
        entry.update(
            {
                "status": "PENDING_ENGINEER_REVIEW",
                "performed_by": current_user.user_id,
                "performed_by_name": _user_name(current_user),
                "submitted_at": now.isoformat(timespec="seconds"),
                "rejection_remarks": None,
            }
        )
        day_meta[day_key] = entry
        record.observations = _merge_day_meta(record.observations, day_meta)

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
    msg = (
        f"Mould PM checksheet (Day {target_day}) submitted for Engineer review."
        if is_daily and target_day is not None
        else "Mould PM checksheet submitted for Engineer review."
    )
    return MouldPMInspectionSingleResponse(
        success=True,
        message=msg,
        data=_serialize_inspection(loaded or record),
    )


@router.post(
    "/inspections/{inspection_id}/verify",
    response_model=MouldPMInspectionSingleResponse,
)
def verify_mould_pm_inspection(
    inspection_id: int,
    payload: Optional[MouldPMDayActionIn] = Body(default=None),
    day_number: Optional[int] = Query(default=None, ge=1, le=31),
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

    is_daily = record.frequency == "Daily"
    day_meta = _extract_day_meta(record.observations)
    explicit_day = (payload.day_number if payload else None) or day_number
    target_day = _resolve_target_day(record, explicit_day) if is_daily else None

    if is_daily:
        day_status = _get_day_status(record, day_meta, target_day)
        if day_status != "PENDING_ENGINEER_REVIEW":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Only PENDING_ENGINEER_REVIEW days can be verified "
                    f"(Day {target_day} status: '{day_status}')."
                ),
            )
    else:
        if record.status != "PENDING_ENGINEER_REVIEW":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Only PENDING_ENGINEER_REVIEW inspections can be verified (current status: '{record.status}').",
            )

    now = datetime.now()
    if is_daily and target_day is not None:
        day_key = str(target_day)
        entry = dict(day_meta.get(day_key) or {})
        entry.update(
            {
                "status": "PENDING_ADMIN_APPROVAL",
                "verified_by": current_user.user_id,
                "verified_by_name": _user_name(current_user),
                "verified_at": now.isoformat(timespec="seconds"),
            }
        )
        day_meta[day_key] = entry
        record.observations = _merge_day_meta(record.observations, day_meta)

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
    msg = (
        f"Mould PM checksheet (Day {target_day}) verified by Engineer and sent for Admin approval."
        if is_daily and target_day is not None
        else "Mould PM checksheet verified by Engineer and sent for Admin approval."
    )
    return MouldPMInspectionSingleResponse(
        success=True,
        message=msg,
        data=_serialize_inspection(loaded or record),
    )


@router.post(
    "/inspections/{inspection_id}/approve",
    response_model=MouldPMInspectionSingleResponse,
)
def approve_mould_pm_inspection(
    inspection_id: int,
    payload: Optional[MouldPMDayActionIn] = Body(default=None),
    day_number: Optional[int] = Query(default=None, ge=1, le=31),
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

    is_daily = record.frequency == "Daily"
    day_meta = _extract_day_meta(record.observations)
    explicit_day = (payload.day_number if payload else None) or day_number
    target_day = _resolve_target_day(record, explicit_day) if is_daily else None

    if is_daily:
        day_status = _get_day_status(record, day_meta, target_day)
        if day_status != "PENDING_ADMIN_APPROVAL":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Only PENDING_ADMIN_APPROVAL days can be approved "
                    f"(Day {target_day} status: '{day_status}')."
                ),
            )
    else:
        if record.status != "PENDING_ADMIN_APPROVAL":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Only PENDING_ADMIN_APPROVAL inspections can be approved (current status: '{record.status}').",
            )

    now = datetime.now()
    if is_daily and target_day is not None:
        day_key = str(target_day)
        entry = dict(day_meta.get(day_key) or {})
        entry.update(
            {
                "status": "CLOSED",
                "approved_by": current_user.user_id,
                "approved_by_name": _user_name(current_user),
                "approved_at": now.isoformat(timespec="seconds"),
                "rejection_remarks": None,
            }
        )
        day_meta[day_key] = entry
        record.observations = _merge_day_meta(record.observations, day_meta)

    record.status = "CLOSED"
    record.approved_by = current_user.user_id
    record.approved_at = now
    record.rejection_remarks = None
    record.updated_at = now

    if is_daily and target_day is not None:
        base_date = _build_date_for_day(record, target_day)
    else:
        base_date = (
            record.schedule.scheduled_date
            if record.schedule and record.schedule.scheduled_date
            else (record.inspection_date or now.date())
        )

    if record.schedule:
        record.schedule.status = "CLOSED"
        record.schedule.updated_at = now

    # Auto-create next cycle schedule (idempotent):
    # - Daily: +1 day (and if crossing into a new month, ensure remaining days of the new month)
    # - Quarterly: +3 months (month-end clamped, e.g. Jan 31 -> Apr 30)
    # - Yearly: +1 year (month-end clamped, e.g. Feb 29 -> Feb 28)
    next_date = _compute_next_cycle_date(base_date, record.frequency)
    dates_to_ensure = [next_date]
    if record.frequency == "Daily" and next_date.month != base_date.month:
        dates_to_ensure.extend(_compute_auto_schedule_dates(next_date, "Daily"))

    ensured_next = _ensure_schedule_dates(
        db,
        mould_id=record.mould_id,
        frequency=record.frequency,
        target_dates=dates_to_ensure,
        created_by=current_user.user_id,
        now=now,
    )
    next_sched_id = ensured_next[0].schedule_id if ensured_next else None

    db.commit()

    loaded = (
        _base_inspection_query(db)
        .filter(MouldPMInspection.inspection_id == record.inspection_id)
        .first()
    )
    loaded_next = (
        _load_schedule_by_identifier(db, str(next_sched_id))
        if next_sched_id is not None
        else None
    )
    day_prefix = f" (Day {target_day})" if is_daily and target_day is not None else ""
    return MouldPMInspectionSingleResponse(
        success=True,
        message=(
            f"Mould PM checksheet{day_prefix} approved & closed. "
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
    day_number: Optional[int] = Query(default=None, ge=1, le=31),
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

    is_daily = record.frequency == "Daily"
    day_meta = _extract_day_meta(record.observations)
    explicit_day = payload.day_number or day_number
    target_day = _resolve_target_day(record, explicit_day) if is_daily else None

    if is_daily:
        day_status = _get_day_status(record, day_meta, target_day)
        if day_status == "CLOSED":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Day {target_day} of inspection {inspection_id} is already CLOSED and cannot be rejected.",
            )
    else:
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

    if is_daily and target_day is not None:
        day_key = str(target_day)
        entry = dict(day_meta.get(day_key) or {})
        entry.update(
            {
                "status": next_status,
                "rejection_remarks": remarks,
            }
        )
        day_meta[day_key] = entry
        record.observations = _merge_day_meta(record.observations, day_meta)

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
    day_prefix = f" (Day {target_day})" if is_daily and target_day is not None else ""
    return MouldPMInspectionSingleResponse(
        success=True,
        message=f"Mould PM checksheet{day_prefix} rejected ({next_status}) and returned to Technician.",
        data=_serialize_inspection(loaded or record),
    )
