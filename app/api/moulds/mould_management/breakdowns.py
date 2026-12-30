from datetime import datetime
import re
from typing import Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_
from sqlalchemy.orm import Session, joinedload, selectinload

from app.core.database import get_db
from app.core.security import get_current_user, require_permission
from app.models.moulds.mould_management.breakdown import (
    MouldBreakdown,
    MouldBreakdownSparePart,
)
from app.models.moulds.mould_management.mould import Mould
from app.models.moulds.mould_management.rca import MouldRCA
from app.models.moulds.moulds_inventory.spare_part import (
    MouldSparePart,
    MouldSparePartTransaction,
)
from app.models.user import RolePermission, User
from app.schemas.moulds.mould_management.breakdown import (
    MouldBreakdownCloseIn,
    MouldBreakdownCreate,
    MouldBreakdownDeleteResponse,
    MouldBreakdownListResponse,
    MouldBreakdownOut,
    MouldBreakdownResolveIn,
    MouldBreakdownSingleResponse,
    MouldBreakdownSparePartOut,
    MouldBreakdownUpdate,
)

router = APIRouter(prefix="/api/moulds/breakdowns", tags=["Moulds Breakdowns"])

# Moulds-only Minor/Major threshold (Maintenance remains 30 minutes and untouched)
_MOULD_RCA_THRESHOLD_MINUTES = 45

_require_view = require_permission("breakdowns.view")
_require_report = require_permission("breakdowns.report")
_require_update_repair = require_permission("breakdowns.update_repair")
_require_close = require_permission("breakdowns.close")


def _is_admin_user(user: User) -> bool:
    return bool(
        user.role
        and (
            (user.role.role_name or "").strip().lower() == "admin"
            or bool(getattr(user.role, "is_protected", False))
        )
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


def _derive_part_category(available_stock: int, min_stock: int) -> str:
    return "Critical" if available_stock < min_stock else "Non-Critical"


def _derive_part_status(available_stock: int, min_stock: int) -> str:
    if available_stock <= 0:
        return "Out of Stock"
    if available_stock < min_stock:
        return "Low Stock"
    return "In Stock"


_SHORT_MBD_RE = re.compile(r"^MBD-(\d+)$", re.IGNORECASE)


def _generate_breakdown_code(db: Session) -> str:
    existing_codes = {
        str(row[0]).strip().upper()
        for row in db.query(MouldBreakdown.breakdown_code).all()
        if row[0]
    }
    max_seq = 0
    for code in existing_codes:
        match = _SHORT_MBD_RE.match(code)
        if match:
            max_seq = max(max_seq, int(match.group(1)))
    next_seq = max_seq + 1
    candidate = f"MBD-{next_seq:03d}"
    while candidate.upper() in existing_codes:
        next_seq += 1
        candidate = f"MBD-{next_seq:03d}"
    return candidate


def _generate_txn_code(now: datetime) -> str:
    return f"MTXN-{now.strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"


def _serialize_breakdown(item: MouldBreakdown) -> MouldBreakdownOut:
    used_parts = [
        MouldBreakdownSparePartOut(
            usage_id=u.usage_id,
            part_id=u.PartId,
            part_name=u.spare_part.PartName if u.spare_part else None,
            quantity_used=u.quantity_used,
            used_by_user_id=u.used_by_user_id,
            created_at=u.created_at,
        )
        for u in sorted(item.spare_parts_used or [], key=lambda x: x.usage_id)
    ]

    return MouldBreakdownOut(
        mould_breakdown_id=item.mould_breakdown_id,
        breakdown_code=item.breakdown_code,
        mould_id=item.mould_id,
        part_no=item.mould.part_no if item.mould else None,
        mould_name=item.mould.mould_name if item.mould else None,
        machine_id=item.machine_id,
        machine_name_no=item.machine_name_no,
        breakdown_date=item.breakdown_date,
        shift=item.shift,
        raised_at=item.raised_at,
        problem_description=item.problem_description,
        priority=item.priority,
        complain_by=item.complain_by,
        raised_by_user_id=item.raised_by_user_id,
        attended_by=item.attended_by,
        assigned_engineer_id=item.assigned_engineer_id,
        corrective_action=item.corrective_action,
        root_cause=item.root_cause,
        preventive_action=item.preventive_action,
        maintenance_remarks=item.maintenance_remarks,
        handover_at=item.handover_at,
        mould_start_time=item.mould_start_time,
        resolved_at=item.resolved_at,
        resolved_by_user_id=item.resolved_by_user_id,
        maintenance_incharge_sig=item.maintenance_incharge_sig,
        downtime_minutes=item.downtime_minutes,
        category=item.category,
        requires_rca=bool(item.requires_rca),
        production_incharge_sig=item.production_incharge_sig,
        actual_repair_completion_time=item.actual_repair_completion_time,
        closed_by_user_id=item.closed_by_user_id,
        closed_at=item.closed_at,
        admin_remarks=item.admin_remarks,
        status=item.status,
        is_active=bool(item.is_active),
        spare_parts_used=used_parts,
        created_at=item.created_at,
        updated_at=item.updated_at,
    )


def _load_breakdown_by_identifier(
    db: Session,
    identifier: str,
    *,
    include_inactive: bool = False,
) -> Optional[MouldBreakdown]:
    query = db.query(MouldBreakdown).options(
        joinedload(MouldBreakdown.mould),
        selectinload(MouldBreakdown.spare_parts_used).joinedload(
            MouldBreakdownSparePart.spare_part
        ),
    )
    if not include_inactive:
        query = query.filter(MouldBreakdown.is_active == 1)

    cleaned = str(identifier).strip()
    if cleaned.isdigit():
        return query.filter(
            MouldBreakdown.mould_breakdown_id == int(cleaned)
        ).first()
    return query.filter(
        func.lower(MouldBreakdown.breakdown_code) == cleaned.lower()
    ).first()


# ============================================================================
# List & Create (Stage 1)
# ============================================================================


@router.get("", response_model=MouldBreakdownListResponse)
def list_mould_breakdowns(
    search: Optional[str] = Query(default=None),
    breakdown_status: Optional[str] = Query(default=None, alias="status"),
    category: Optional[str] = Query(default=None),
    requires_rca: Optional[bool] = Query(default=None),
    mould_id: Optional[int] = Query(default=None, ge=1),
    include_inactive: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    _: User = Depends(_require_view),
) -> MouldBreakdownListResponse:
    query = (
        db.query(MouldBreakdown)
        .join(Mould, MouldBreakdown.mould_id == Mould.mould_id)
        .options(
            joinedload(MouldBreakdown.mould),
            selectinload(MouldBreakdown.spare_parts_used).joinedload(
                MouldBreakdownSparePart.spare_part
            ),
        )
    )

    if not include_inactive:
        query = query.filter(MouldBreakdown.is_active == 1)

    if mould_id is not None:
        query = query.filter(MouldBreakdown.mould_id == mould_id)

    if breakdown_status and breakdown_status.strip():
        query = query.filter(MouldBreakdown.status == breakdown_status.strip())

    if category and category.strip():
        query = query.filter(MouldBreakdown.category == category.strip())

    if requires_rca is not None:
        query = query.filter(
            MouldBreakdown.requires_rca == (1 if requires_rca else 0)
        )

    if search and search.strip():
        pattern = f"%{search.strip()}%"
        query = query.filter(
            or_(
                MouldBreakdown.breakdown_code.ilike(pattern),
                MouldBreakdown.problem_description.ilike(pattern),
                MouldBreakdown.complain_by.ilike(pattern),
                MouldBreakdown.attended_by.ilike(pattern),
                Mould.part_no.ilike(pattern),
                Mould.mould_name.ilike(pattern),
            )
        )

    total = query.count()
    items = (
        query.order_by(
            MouldBreakdown.breakdown_date.desc(),
            MouldBreakdown.raised_at.desc(),
            MouldBreakdown.mould_breakdown_id.desc(),
        )
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )

    return MouldBreakdownListResponse(
        success=True,
        total=total,
        page=page,
        page_size=page_size,
        items=[_serialize_breakdown(i) for i in items],
    )


@router.post(
    "",
    response_model=MouldBreakdownSingleResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_mould_breakdown(
    payload: MouldBreakdownCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_report),
) -> MouldBreakdownSingleResponse:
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
    bd_date = payload.breakdown_date or now.date()
    raised_at = payload.raised_at
    if raised_at is None:
        if payload.breakdown_time:
            hh, mm = map(int, payload.breakdown_time.split(":"))
            raised_at = datetime(bd_date.year, bd_date.month, bd_date.day, hh, mm)
        else:
            raised_at = now

    record = MouldBreakdown(
        breakdown_code=_generate_breakdown_code(db),
        mould_id=mould.mould_id,
        machine_id=payload.machine_id,
        machine_name_no=payload.machine_name_no,
        breakdown_date=bd_date,
        shift=payload.shift,
        raised_at=raised_at,
        problem_description=payload.problem_description,
        priority=payload.priority,
        complain_by=payload.complain_by
        or current_user.full_name
        or current_user.employee_code,
        raised_by_user_id=current_user.user_id,
        attended_by=payload.attended_by,
        assigned_engineer_id=payload.assigned_engineer_id,
        category="Minor",
        requires_rca=False,
        status="Pending Engineer Update",
        is_active=True,
        created_by=current_user.user_id,
        updated_by=current_user.user_id,
        created_at=now,
        updated_at=now,
    )

    try:
        db.add(record)
        db.commit()
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to create mould breakdown: {exc}",
        ) from exc

    loaded = _load_breakdown_by_identifier(db, str(record.mould_breakdown_id))
    return MouldBreakdownSingleResponse(
        success=True,
        message=f"Mould breakdown '{record.breakdown_code}' reported successfully.",
        data=_serialize_breakdown(loaded or record),
    )


# ============================================================================
# Single Fetch & Edit
# ============================================================================


@router.get("/{breakdown_identifier}", response_model=MouldBreakdownSingleResponse)
def get_mould_breakdown(
    breakdown_identifier: str,
    include_inactive: bool = Query(default=False),
    db: Session = Depends(get_db),
    _: User = Depends(_require_view),
) -> MouldBreakdownSingleResponse:
    record = _load_breakdown_by_identifier(
        db, breakdown_identifier, include_inactive=include_inactive
    )
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Mould breakdown '{breakdown_identifier}' not found.",
        )

    return MouldBreakdownSingleResponse(
        success=True,
        message="Mould breakdown fetched successfully.",
        data=_serialize_breakdown(record),
    )


@router.put("/{breakdown_identifier}", response_model=MouldBreakdownSingleResponse)
def update_mould_breakdown(
    breakdown_identifier: str,
    payload: MouldBreakdownUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_update_repair),
) -> MouldBreakdownSingleResponse:
    record = _load_breakdown_by_identifier(db, breakdown_identifier)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Mould breakdown '{breakdown_identifier}' not found.",
        )

    updates = payload.model_dump(exclude_unset=True)
    for field_name, val in updates.items():
        setattr(record, field_name, val)

    if "downtime_minutes" in updates and updates["downtime_minutes"] is not None:
        mins = updates["downtime_minutes"]
        record.requires_rca = mins > _MOULD_RCA_THRESHOLD_MINUTES
        record.category = "Major" if record.requires_rca else "Minor"

    record.updated_by = current_user.user_id
    record.updated_at = datetime.now()
    db.commit()

    loaded = _load_breakdown_by_identifier(db, str(record.mould_breakdown_id))
    return MouldBreakdownSingleResponse(
        success=True,
        message="Mould breakdown updated successfully.",
        data=_serialize_breakdown(loaded or record),
    )


# ============================================================================
# Stage 2: Resolve / Repair Update (45-Min Rule + Atomic Spare Parts Deduction)
# ============================================================================


def _resolve_breakdown_impl(
    breakdown_identifier: str,
    payload: MouldBreakdownResolveIn,
    db: Session,
    current_user: User,
) -> MouldBreakdownSingleResponse:
    record = _load_breakdown_by_identifier(db, breakdown_identifier)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Mould breakdown '{breakdown_identifier}' not found.",
        )
    if record.status == "Closed":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Closed mould breakdowns cannot be modified.",
        )

    now = datetime.now()
    handover_at = payload.handover_at or now

    if payload.downtime_minutes is not None:
        downtime_minutes = payload.downtime_minutes
    else:
        delta_seconds = (handover_at - record.raised_at).total_seconds()
        downtime_minutes = max(0, int(round(delta_seconds / 60.0)))

    requires_rca = downtime_minutes > _MOULD_RCA_THRESHOLD_MINUTES
    category = "Major" if requires_rca else "Minor"

    record.corrective_action = payload.corrective_action
    record.root_cause = payload.root_cause
    record.preventive_action = payload.preventive_action
    record.maintenance_remarks = payload.maintenance_remarks
    record.attended_by = (
        payload.attended_by
        or record.attended_by
        or current_user.full_name
        or current_user.employee_code
    )
    record.maintenance_incharge_sig = (
        payload.maintenance_incharge_sig
        or current_user.full_name
        or current_user.employee_code
    )
    record.handover_at = handover_at
    record.resolved_at = now
    record.resolved_by_user_id = current_user.user_id
    record.downtime_minutes = downtime_minutes
    record.category = category
    record.requires_rca = requires_rca
    record.status = "Pending RCA" if requires_rca else "Pending Prod Eng Sign-off"
    record.updated_by = current_user.user_id
    record.updated_at = now

    mould_label = (
        f"{record.mould.part_no} — {record.mould.mould_name}"
        if record.mould
        else f"Mould #{record.mould_id}"
    )

    try:
        for item in payload.spare_parts_used:
            part = (
                db.query(MouldSparePart)
                .filter(
                    MouldSparePart.PartId == item.part_id,
                    MouldSparePart.is_active == 1,
                )
                .first()
            )
            if part is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Active mould spare part with PartId {item.part_id} not found.",
                )
            if part.AvailableStock < item.quantity_used:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        f"Insufficient stock for mould spare part '{part.PartName}' "
                        f"(PartId {part.PartId}): requested {item.quantity_used}, "
                        f"available {part.AvailableStock}."
                    ),
                )

            previous_stock = part.AvailableStock
            updated_stock = previous_stock - item.quantity_used
            part.AvailableStock = updated_stock
            part.Category = _derive_part_category(updated_stock, part.MinStock)
            part.Status = _derive_part_status(updated_stock, part.MinStock)
            part.updated_by = current_user.user_id
            part.updated_at = now

            db.add(
                MouldBreakdownSparePart(
                    mould_breakdown_id=record.mould_breakdown_id,
                    PartId=part.PartId,
                    quantity_used=item.quantity_used,
                    used_by_user_id=current_user.user_id,
                    created_at=now,
                )
            )
            db.add(
                MouldSparePartTransaction(
                    transaction_code=_generate_txn_code(now),
                    PartId=part.PartId,
                    part_name=part.PartName,
                    transaction_type="DEDUCT",
                    quantity=item.quantity_used,
                    previous_stock=previous_stock,
                    updated_stock=updated_stock,
                    mould_id=record.mould_id,
                    mould_name=mould_label,
                    mould_breakdown_id=record.mould_breakdown_id,
                    issued_to_reference=record.breakdown_code,
                    purpose="Mould Breakdown Repair",
                    transaction_date=handover_at,
                    updated_by_user_id=current_user.user_id,
                    updated_by_name=current_user.full_name or current_user.employee_code,
                    created_by=current_user.user_id,
                    updated_by=current_user.user_id,
                    created_at=now,
                    updated_at=now,
                )
            )

        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to resolve mould breakdown: {exc}",
        ) from exc

    loaded = _load_breakdown_by_identifier(db, str(record.mould_breakdown_id))
    msg = (
        f"Breakdown '{record.breakdown_code}' repair submitted "
        f"({downtime_minutes} mins > {_MOULD_RCA_THRESHOLD_MINUTES} mins — Major / Pending RCA)."
        if requires_rca
        else f"Breakdown '{record.breakdown_code}' repair submitted "
        f"({downtime_minutes} mins <= {_MOULD_RCA_THRESHOLD_MINUTES} mins — Minor / Pending Prod Eng Sign-off)."
    )
    return MouldBreakdownSingleResponse(
        success=True,
        message=msg,
        data=_serialize_breakdown(loaded or record),
    )


@router.put("/{breakdown_identifier}/resolve", response_model=MouldBreakdownSingleResponse)
def resolve_mould_breakdown_put(
    breakdown_identifier: str,
    payload: MouldBreakdownResolveIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_update_repair),
) -> MouldBreakdownSingleResponse:
    return _resolve_breakdown_impl(breakdown_identifier, payload, db, current_user)


@router.patch("/{breakdown_identifier}/resolve", response_model=MouldBreakdownSingleResponse)
def resolve_mould_breakdown_patch(
    breakdown_identifier: str,
    payload: MouldBreakdownResolveIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_update_repair),
) -> MouldBreakdownSingleResponse:
    return _resolve_breakdown_impl(breakdown_identifier, payload, db, current_user)


# ============================================================================
# Stage 3: Close / Production Sign-Off
# ============================================================================


def _close_breakdown_impl(
    breakdown_identifier: str,
    payload: MouldBreakdownCloseIn,
    db: Session,
    current_user: User,
) -> MouldBreakdownSingleResponse:
    record = _load_breakdown_by_identifier(db, breakdown_identifier)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Mould breakdown '{breakdown_identifier}' not found.",
        )

    # Exact Maintenance parity: allow Admin / breakdowns.close, Production Engineer, or raising engineer
    is_admin = _has_close_permission(db, current_user)
    is_prod_engineer = _is_production_engineer(current_user)
    is_raising_engineer = current_user.user_id == record.raised_by_user_id

    if not is_admin and not is_prod_engineer and not is_raising_engineer:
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
            detail="Mould breakdown is already closed.",
        )

    if record.handover_at is None and record.resolved_at is None and not is_admin:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Mould breakdown must be resolved by an Engineer before sign-off.",
        )

    # 45-Minute Moulds RCA Closure Gate: Major (> 45 min) requires CLOSED RCA before final sign-off
    is_major = bool(record.requires_rca) or (
        record.downtime_minutes is not None
        and record.downtime_minutes > _MOULD_RCA_THRESHOLD_MINUTES
    )
    if is_major:
        linked_rca = (
            db.query(MouldRCA)
            .filter(
                MouldRCA.mould_breakdown_id == record.mould_breakdown_id,
                MouldRCA.is_active == 1,
            )
            .first()
        )
        if linked_rca is None or (linked_rca.status or "").strip().upper() != "CLOSED":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Breakdown '{record.breakdown_code}' exceeded {_MOULD_RCA_THRESHOLD_MINUTES} minutes. "
                    "RCA must be submitted by Engineer and approved/closed by Admin before Production Engineer sign-off."
                ),
            )

    now = datetime.now()
    record.production_incharge_sig = (
        payload.production_incharge_sig
        or record.production_incharge_sig
        or current_user.full_name
        or current_user.employee_code
    )
    if payload.mould_start_time is not None:
        record.mould_start_time = payload.mould_start_time
        record.actual_repair_completion_time = payload.mould_start_time
    elif record.actual_repair_completion_time is None:
        record.actual_repair_completion_time = now

    if payload.admin_remarks is not None:
        record.admin_remarks = payload.admin_remarks

    record.closed_by_user_id = current_user.user_id
    record.closed_at = now
    record.status = "Closed"
    record.updated_by = current_user.user_id
    record.updated_at = now

    db.commit()
    loaded = _load_breakdown_by_identifier(db, str(record.mould_breakdown_id))
    return MouldBreakdownSingleResponse(
        success=True,
        message=f"Mould breakdown '{record.breakdown_code}' closed successfully.",
        data=_serialize_breakdown(loaded or record),
    )


@router.put("/{breakdown_identifier}/close", response_model=MouldBreakdownSingleResponse)
def close_mould_breakdown_put(
    breakdown_identifier: str,
    payload: MouldBreakdownCloseIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> MouldBreakdownSingleResponse:
    return _close_breakdown_impl(breakdown_identifier, payload, db, current_user)


@router.patch("/{breakdown_identifier}/close", response_model=MouldBreakdownSingleResponse)
def close_mould_breakdown_patch(
    breakdown_identifier: str,
    payload: MouldBreakdownCloseIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> MouldBreakdownSingleResponse:
    return _close_breakdown_impl(breakdown_identifier, payload, db, current_user)


# ============================================================================
# Soft-Delete (is_active = 0) + Restore Deducted Spare Parts Stock (RETURN)
# ============================================================================


@router.delete("/{breakdown_identifier}", response_model=MouldBreakdownDeleteResponse)
def delete_mould_breakdown(
    breakdown_identifier: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_close),
) -> MouldBreakdownDeleteResponse:
    record = _load_breakdown_by_identifier(db, breakdown_identifier)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Mould breakdown '{breakdown_identifier}' not found.",
        )

    now = datetime.now()
    mould_label = (
        f"{record.mould.part_no} — {record.mould.mould_name}"
        if record.mould
        else f"Mould #{record.mould_id}"
    )
    restored_count = 0

    try:
        for usage in list(record.spare_parts_used or []):
            part = (
                db.query(MouldSparePart)
                .filter(MouldSparePart.PartId == usage.PartId)
                .first()
            )
            if part is not None:
                previous_stock = part.AvailableStock
                updated_stock = previous_stock + usage.quantity_used
                part.AvailableStock = updated_stock
                part.Category = _derive_part_category(updated_stock, part.MinStock)
                part.Status = _derive_part_status(updated_stock, part.MinStock)
                part.updated_by = current_user.user_id
                part.updated_at = now

                db.add(
                    MouldSparePartTransaction(
                        transaction_code=_generate_txn_code(now),
                        PartId=part.PartId,
                        part_name=part.PartName,
                        transaction_type="RETURN",
                        quantity=usage.quantity_used,
                        previous_stock=previous_stock,
                        updated_stock=updated_stock,
                        mould_id=record.mould_id,
                        mould_name=mould_label,
                        mould_breakdown_id=record.mould_breakdown_id,
                        issued_to_reference=record.breakdown_code,
                        purpose="Stock restored on Mould Breakdown deletion",
                        transaction_date=now,
                        updated_by_user_id=current_user.user_id,
                        updated_by_name=current_user.full_name or current_user.employee_code,
                        created_by=current_user.user_id,
                        updated_by=current_user.user_id,
                        created_at=now,
                        updated_at=now,
                    )
                )
                restored_count += 1

        record.is_active = False
        record.updated_by = current_user.user_id
        record.updated_at = now
        db.commit()
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to delete mould breakdown: {exc}",
        ) from exc

    return MouldBreakdownDeleteResponse(
        success=True,
        message=f"Mould breakdown '{record.breakdown_code}' deleted successfully.",
        mould_breakdown_id=record.mould_breakdown_id,
        restored_parts_count=restored_count,
    )
