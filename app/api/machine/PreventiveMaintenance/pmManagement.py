import calendar
from datetime import date, datetime, timedelta
import json
import math
import re
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, inspect as sa_inspect, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload, selectinload
from sqlalchemy.orm.attributes import flag_modified

from app.api.machine.PreventiveMaintenance.auxiliary_pm_checkpoints import (
    AUXILIARY_PM_TEMPLATES,
)
from app.api.machine.PreventiveMaintenance.daily_pm_checkpoints import (
    STD_MNT_F04_CHECKPOINTS,
)
from app.api.machine.PreventiveMaintenance.f06_pm_checkpoints import (
    STD_MNT_F06_CHECKPOINTS,
    normalize_f06_area,
    resolve_f06_area_from_sub_machine,
)
from app.core.database import get_db
from app.core.security import get_current_user
from app.models.machine.machine import MachineList, SubMachineList
from app.models.machine.pm import (
    AuxiliaryPMCheckPoint,
    AuxiliaryPMCheckSheet,
    AuxiliaryPMObservation,
    DailyPMCheckSheet,
    PMCheckItem,
    PMCheckSheet,
)
from app.models.machine.spare_part import SparePart, SparePartTransaction
from app.models.user import RolePermission, User
from app.schemas.machine.spare_part import compute_spare_part_status
from app.utils.spare_part_transactions import build_spare_part_transaction
from app.schemas.machine.pm import (
    AuxiliaryPMAdminApproveRequest,
    AuxiliaryPMCheckPointIn,
    AuxiliaryPMCheckPointOut,
    AuxiliaryPMCheckPointTemplateListResponse,
    AuxiliaryPMCheckPointTemplateOut,
    AuxiliaryPMCreate,
    AuxiliaryPMDeleteResponse,
    AuxiliaryPMEngineerReviewRequest,
    AuxiliaryPMFillSubmitRequest,
    AuxiliaryPMListResponse,
    AuxiliaryPMMutationResponse,
    AuxiliaryPMObservationIn,
    AuxiliaryPMObservationOut,
    AuxiliaryPMOut,
    AuxiliaryPMRejectRequest,
    AuxiliaryPMScheduleUpdate,
    AuxiliaryPMSingleResponse,
    DailyPMAdminApproveRequest,
    DailyPMCheckPointListResponse,
    DailyPMCheckPointOut,
    DailyPMCreate,
    DailyPMDeleteResponse,
    DailyPMEngineerReviewRequest,
    DailyPMFillSubmitRequest,
    DailyPMListResponse,
    DailyPMMutationResponse,
    DailyPMOut,
    DailyPMRejectRequest,
    PMSparePartUsedIn,
    PMSparePartUsedOut,
    DailyPMScheduleUpdate,
    DailyPMSingleResponse,
    PMAdminApproveRequest,
    PMCheckItemIn,
    PMCheckItemOut,
    PMCheckPointTemplateListResponse,
    PMCheckPointTemplateOut,
    PMCreate,
    PMDeleteResponse,
    PMEngineerReviewRequest,
    PMFillSubmitRequest,
    PMListResponse,
    PMMutationResponse,
    PMOut,
    PMRejectRequest,
    PMScheduleUpdate,
    PMSingleResponse,
    PMUserRef,
)

router = APIRouter(
    prefix="/api/pm",
    tags=["Preventive Maintenance (STD/MNT/F04 & STD/MNT/F06)"],
)

_CODE_SEQ_RE = re.compile(r"(\d+)$")
_MAX_AUTO_SCHEDULE_RECORDS = 500

_STAGE1_ALLOWED_STATUSES = {"OPEN", "DRAFT", "IN_PROGRESS", "REJECTED"}
_DAILY_STAGE1_ALLOWED_STATUSES = {
    "OPEN",
    "DRAFT",
    "IN_PROGRESS",
    "REJECTED",
    "PENDING_ENGINEER_REVIEW",
    "PENDING_ADMIN_APPROVAL",
}

_MONTH_CODES = (
    "JAN", "FEB", "MAR", "APR", "MAY", "JUN",
    "JUL", "AUG", "SEP", "OCT", "NOV", "DEC",
)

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
# Strict RBAC Helpers (PM Module Only)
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


def _require_pm_view(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> User:
    if not _has_any_permission(db, current_user, ("pm.view_calendar", "pm.view_history")):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to view Preventive Maintenance checksheets.",
        )
    return current_user


def _require_pm_creator(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> User:
    """Strictly allow Admin and Maintenance Engineer ONLY to create/add or edit PM schedules."""
    if _is_admin(current_user):
        return current_user
    if _is_maintenance_engineer(current_user) and _has_any_permission(
        db, current_user, ("pm.schedule", "pm.edit_schedule")
    ):
        return current_user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Only Admin or Maintenance Engineer can create or modify Preventive Maintenance schedules.",
    )


def _require_pm_stage1_technician(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> User:
    """Stage 1: Technician fills & submits STD/MNT/F06 PM checksheet."""
    if _is_technician(current_user) and _has_any_permission(
        db, current_user, ("pm.fill_checklist", "pm.submit_checklist")
    ):
        return current_user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Only a Technician with PM checklist permissions can fill and submit Stage 1 PM reports.",
    )


def _require_pm_creator_or_stage1_technician(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> User:
    """Allow Admin/Engineer to create schedules, or Technician to initialize a missing recurring cycle for an existing schedule."""
    if _is_admin(current_user):
        return current_user
    if _is_maintenance_engineer(current_user) and _has_any_permission(
        db, current_user, ("pm.schedule", "pm.edit_schedule")
    ):
        return current_user
    if _is_technician(current_user) and _has_any_permission(
        db, current_user, ("pm.fill_checklist", "pm.submit_checklist")
    ):
        return current_user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Only Admin or Maintenance Engineer can create or modify Preventive Maintenance schedules.",
    )


def _is_pm_schedule_creator(db: Session, current_user: User) -> bool:
    if _is_admin(current_user):
        return True
    return _is_maintenance_engineer(current_user) and _has_any_permission(
        db, current_user, ("pm.schedule", "pm.edit_schedule")
    )


def _f06_period_key(occ_date: Optional[date], frequency: str) -> str:
    if occ_date is None:
        return ""
    fk = str(frequency or "").strip().lower()
    if fk in ("q", "quarterly"):
        return f"{occ_date.year}-Q{(occ_date.month - 1) // 3 + 1}"
    if fk in ("h", "half-yearly", "half yearly", "half_yearly"):
        return f"{occ_date.year}-H{1 if occ_date.month <= 6 else 2}"
    if fk in ("y", "yearly"):
        return str(occ_date.year)
    return occ_date.strftime("%Y-%m")


def _next_month_year_str(month_year: str) -> Optional[str]:
    parts = str(month_year or "").strip().split("-")
    if len(parts) < 2 or not parts[0].isdigit() or not parts[1].isdigit():
        return None
    base = date(int(parts[0]), int(parts[1]), 1)
    return _add_months_clamped(base, 1).strftime("%Y-%m")


def _next_f06_cycle_date(occ_date: Optional[date], frequency: str) -> Optional[date]:
    if occ_date is None:
        return None
    fk = str(frequency or "").strip().lower()
    if fk in ("q", "quarterly"):
        return _add_months_clamped(occ_date, 3)
    if fk in ("h", "half-yearly", "half yearly", "half_yearly"):
        return _add_months_clamped(occ_date, 6)
    if fk in ("y", "yearly"):
        return _add_months_clamped(occ_date, 12)
    if fk in ("m", "monthly"):
        return _add_months_clamped(occ_date, 1)
    return None


def _ensure_next_daily_pm_cycle(
    db: Session, record: DailyPMCheckSheet, actor_user_id: int
) -> Optional[DailyPMCheckSheet]:
    """Idempotently auto-create next month's blank Daily/Weekly/Monthly (STD/MNT/F04) checksheet."""
    next_my = _next_month_year_str(record.month_year)
    if not next_my:
        return None
    existing = (
        db.query(DailyPMCheckSheet)
        .filter(
            DailyPMCheckSheet.machine_id == record.machine_id,
            DailyPMCheckSheet.sub_machine_id == record.sub_machine_id,
            DailyPMCheckSheet.frequency == record.frequency,
            DailyPMCheckSheet.month_year == next_my,
        )
        .first()
    )
    if existing is not None:
        return existing

    year_val = int(next_my.split("-", 1)[0])
    next_seq = _get_max_daily_pm_seq_for_year(db, year_val) + 1
    next_rec = DailyPMCheckSheet(
        pm_code=f"DPM-{year_val}-{next_seq:03d}",
        doc_no=record.doc_no,
        rev_no=record.rev_no,
        rev_date=record.rev_date,
        machine_id=record.machine_id,
        sub_machine_id=record.sub_machine_id,
        month_year=next_my,
        frequency=record.frequency,
        entries_data=_serialize_json_col({"startDate": f"{next_my}-01"}),
        observations_data=None,
        prepared_by=None,
        approved_by=None,
        assigned_technician_id=record.assigned_technician_id,
        assigned_engineer_id=record.assigned_engineer_id,
        status="OPEN",
        created_by_user_id=actor_user_id,
    )
    db.add(next_rec)
    db.flush()
    return next_rec


def _ensure_next_auxiliary_pm_cycle(
    db: Session, record: AuxiliaryPMCheckSheet, actor_user_id: int
) -> Optional[AuxiliaryPMCheckSheet]:
    """Idempotently auto-create next month's blank Auxiliary (STD/MNT/F04) checksheet."""
    next_my = _next_month_year_str(record.month_year)
    if not next_my:
        return None
    existing = (
        db.query(AuxiliaryPMCheckSheet)
        .filter(
            AuxiliaryPMCheckSheet.machine_id == record.machine_id,
            AuxiliaryPMCheckSheet.sub_machine_id == record.sub_machine_id,
            AuxiliaryPMCheckSheet.auxiliary_type == record.auxiliary_type,
            AuxiliaryPMCheckSheet.frequency == record.frequency,
            AuxiliaryPMCheckSheet.month_year == next_my,
        )
        .first()
    )
    if existing is not None:
        return existing

    tpl = AUXILIARY_PM_TEMPLATES.get(record.auxiliary_type)
    year_val = int(next_my.split("-", 1)[0])
    next_seq = _get_max_aux_pm_seq_for_year(db, year_val) + 1
    next_rec = AuxiliaryPMCheckSheet(
        aux_pm_code=f"APM-{year_val}-{next_seq:03d}",
        auxiliary_type=record.auxiliary_type,
        equipment_name=record.equipment_name,
        doc_no=record.doc_no,
        rev_no=record.rev_no,
        rev_date=record.rev_date,
        machine_id=record.machine_id,
        sub_machine_id=record.sub_machine_id,
        month_year=next_my,
        frequency=record.frequency,
        prepared_by=None,
        approved_by=None,
        performed_by_initials=_serialize_json_col({"_startDate": f"{next_my}-01"}),
        verified_by_initials=None,
        revisions_data=None,
        assigned_technician_id=record.assigned_technician_id,
        assigned_engineer_id=record.assigned_engineer_id,
        status="OPEN",
        created_by_user_id=actor_user_id,
    )
    db.add(next_rec)
    db.flush()
    if tpl and tpl.get("checkpoints"):
        _seed_auxiliary_pm_checkpoints(db, next_rec, tpl["checkpoints"])
    return next_rec


def _ensure_next_f06_pm_cycle(
    db: Session, record: PMCheckSheet, actor_user_id: int
) -> Optional[PMCheckSheet]:
    """Idempotently auto-create the next cycle's blank Quarterly/Half-Yearly/Yearly (STD/MNT/F06) checksheet."""
    next_date = _next_f06_cycle_date(record.date_of_insp, record.frequency)
    if next_date is None:
        return None
    target_period = _f06_period_key(next_date, record.frequency)

    # Detect HRTC-only virtual auxiliary when sub_machine_id is None
    record_items = list(getattr(record, "items", None) or [])
    is_hrtc_only = (
        record.sub_machine_id is None
        and len(record_items) > 0
        and all(str(getattr(it, "area", "") or "").strip().upper() == "HRTC" for it in record_items)
    )

    candidates = (
        db.query(PMCheckSheet)
        .filter(
            PMCheckSheet.machine_id == record.machine_id,
            PMCheckSheet.sub_machine_id == record.sub_machine_id,
            PMCheckSheet.frequency == record.frequency,
        )
        .all()
    )
    for cand in candidates:
        if _f06_period_key(cand.date_of_insp, cand.frequency) == target_period:
            cand_items = list(getattr(cand, "items", None) or [])
            cand_is_hrtc = (
                cand.sub_machine_id is None
                and len(cand_items) > 0
                and all(str(getattr(it, "area", "") or "").strip().upper() == "HRTC" for it in cand_items)
            )
            if cand_is_hrtc == is_hrtc_only:
                return cand

    target_area: Optional[str] = None
    if record.sub_machine_id is not None and getattr(record, "sub_machine", None) is not None:
        target_area = resolve_f06_area_from_sub_machine(record.sub_machine)
    elif is_hrtc_only:
        target_area = "HRTC"

    year_val = next_date.year
    next_seq = _get_max_pm_seq_for_year(db, year_val) + 1
    next_rec = PMCheckSheet(
        pm_code=f"PM-{year_val}-{next_seq:03d}",
        doc_no=record.doc_no,
        rev_no=record.rev_no,
        rev_date=record.rev_date,
        machine_id=record.machine_id,
        sub_machine_id=record.sub_machine_id,
        model=record.model,
        date_of_insp=next_date,
        inspected_by=None,
        start_time=record.start_time,
        end_time=None,
        frequency=record.frequency,
        month_code=_MONTH_CODES[next_date.month - 1],
        assigned_technician_id=record.assigned_technician_id,
        assigned_engineer_id=record.assigned_engineer_id,
        status="OPEN",
        created_by_user_id=actor_user_id,
    )
    db.add(next_rec)
    db.flush()
    _seed_f06_pm_items(db, next_rec, record.frequency, target_area=target_area)
    return next_rec


def _require_pm_stage2_engineer(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> User:
    """Stage 2: Maintenance Engineer reviews Technician-submitted PM sheet and submits to Admin."""
    if _is_maintenance_engineer(current_user) and _has_any_permission(
        db, current_user, ("pm.review_checklist",)
    ):
        return current_user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Only a Maintenance Engineer can review and submit PM reports to Admin (Stage 2).",
    )


def _require_pm_stage3_admin(
    current_user: User = Depends(get_current_user),
) -> User:
    """Stage 3: Admin ONLY approves and closes reviewed PM checksheets."""
    if _is_admin(current_user):
        return current_user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Only an Admin can approve and close PM reports (Stage 3).",
    )


def _require_pm_rejector(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> User:
    """Allow Maintenance Engineer (at Stage 2) or Admin (at Stage 3) ONLY to reject."""
    if _is_admin(current_user):
        return current_user
    if _is_maintenance_engineer(current_user) and _has_any_permission(
        db, current_user, ("pm.review_checklist", "pm.reject_checklist")
    ):
        return current_user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Only a Maintenance Engineer (Stage 2) or Admin (Stage 3) can reject a PM checksheet.",
    )


# ---------------------------------------------------------------------------
# Internal Helpers
# ---------------------------------------------------------------------------


def _serialize_user_ref(user: Optional[User]) -> Optional[PMUserRef]:
    if user is None:
        return None
    return PMUserRef(
        user_id=user.user_id,
        employee_code=user.employee_code,
        full_name=user.full_name,
        department=user.department,
    )


def _pm_sno_sort_key(s_no: str):
    """Order '1.1' before '1', '2', ..., '51' matching STD/MNT/F06 sheet sequence."""
    cleaned = str(s_no or "").strip()
    if cleaned == "1.1":
        return (0, 0, cleaned)
    try:
        return (1, float(cleaned), cleaned)
    except ValueError:
        return (2, 0, cleaned)


def _get_pm_spare_parts_used(db: Optional[Session], pm_code: Optional[str]) -> list[PMSparePartUsedOut]:
    """Compute net spare parts used for a PM checksheet from SparePartTransactions (DEDUCT - RETURN)."""
    if db is None or not pm_code:
        return []
    txns = (
        db.query(SparePartTransaction)
        .filter(SparePartTransaction.issued_to_reference == pm_code)
        .order_by(SparePartTransaction.transaction_id.asc())
        .all()
    )
    if not txns:
        return []
    net_by_part: dict[int, int] = {}
    name_by_part: dict[int, str] = {}
    for txn in txns:
        pid = int(txn.PartId)
        ttype = str(txn.transaction_type or "").strip().upper()
        qty = int(txn.quantity or 0)
        if ttype == "DEDUCT":
            net_by_part[pid] = net_by_part.get(pid, 0) + qty
        elif ttype in ("RETURN", "ADD"):
            net_by_part[pid] = net_by_part.get(pid, 0) - qty
        if txn.part_name and pid not in name_by_part:
            name_by_part[pid] = txn.part_name

    active_ids = [pid for pid, q in net_by_part.items() if q > 0]
    if not active_ids:
        return []
    parts_map = {
        int(p.PartId): p
        for p in db.query(SparePart).filter(SparePart.PartId.in_(active_ids)).all()
    }
    results: list[PMSparePartUsedOut] = []
    for pid in active_ids:
        part = parts_map.get(pid)
        results.append(
            PMSparePartUsedOut(
                PartId=pid,
                part_id=pid,
                part_name=(part.PartName if part else name_by_part.get(pid, f"Part #{pid}")),
                part_code=f"SP-{pid:03d}",
                quantity_used=net_by_part[pid],
                uom=(part.UOM if part and part.UOM else "pcs"),
            )
        )
    return results


def _resolve_month_day_occurrence_date(
    month_year: Optional[str],
    day_key: Optional[str],
) -> Optional[date]:
    if not month_year or not day_key or not str(day_key).strip().isdigit():
        return None
    parts = str(month_year).strip().split("-")
    if len(parts) < 2 or not parts[0].isdigit() or not parts[1].isdigit():
        return None
    y_val, m_val, d_val = int(parts[0]), int(parts[1]), int(str(day_key).strip())
    if not (1 <= m_val <= 12):
        return None
    max_day = calendar.monthrange(y_val, m_val)[1]
    if 1 <= d_val <= max_day:
        return date(y_val, m_val, d_val)
    return None


def _sync_pm_spare_parts_usage(
    db: Session,
    *,
    pm_code: str,
    machine_id: Optional[int],
    machine_name: Optional[str],
    spare_parts_used: Optional[list[PMSparePartUsedIn]],
    current_user: User,
    day_key: Optional[str] = None,
    occurrence_date: Optional[date] = None,
) -> None:
    """
    Atomically sync PM spare parts usage via idempotent delta deduction/restoration.
    - Re-saving a draft or re-submitting with the same quantities deducts 0 (no double-deduction).
    - Increasing a quantity deducts only the positive delta after validating AvailableStock.
    - Reducing or removing a part restores the delta back to AvailableStock with a RETURN transaction.
    """
    if spare_parts_used is None or not pm_code:
        return

    # 1. Previously committed net quantities for this PM record
    existing_txns = (
        db.query(SparePartTransaction)
        .filter(SparePartTransaction.issued_to_reference == pm_code)
        .all()
    )
    committed_by_part: dict[int, int] = {}
    for txn in existing_txns:
        pid = int(txn.PartId)
        ttype = str(txn.transaction_type or "").strip().upper()
        qty = int(txn.quantity or 0)
        if ttype == "DEDUCT":
            committed_by_part[pid] = committed_by_part.get(pid, 0) + qty
        elif ttype in ("RETURN", "ADD"):
            committed_by_part[pid] = committed_by_part.get(pid, 0) - qty

    # 2. Aggregate requested quantities by PartId
    requested_by_part: dict[int, int] = {}
    for item in spare_parts_used:
        if item.PartId is None or item.quantity_used is None:
            continue
        pid = int(item.PartId)
        qty = int(item.quantity_used)
        if qty > 0:
            requested_by_part[pid] = requested_by_part.get(pid, 0) + qty

    all_part_ids = sorted(set(committed_by_part.keys()) | set(requested_by_part.keys()))
    if not all_part_ids:
        return

    now_dt = datetime.now().replace(microsecond=0)
    txn_dt = (
        datetime.combine(occurrence_date, now_dt.time())
        if isinstance(occurrence_date, date)
        else now_dt
    )
    clean_day_key = str(day_key).strip() if day_key is not None and str(day_key).strip() else ""
    deduct_purpose = (
        f"Preventive Maintenance (Day {clean_day_key})"
        if clean_day_key
        else "Preventive Maintenance"
    )
    return_purpose = (
        f"Preventive Maintenance Adjustment (Day {clean_day_key})"
        if clean_day_key
        else "Preventive Maintenance Adjustment"
    )
    for pid in all_part_ids:
        committed_qty = max(0, committed_by_part.get(pid, 0))
        requested_qty = requested_by_part.get(pid, 0)
        delta = requested_qty - committed_qty
        if delta == 0:
            continue

        part = db.query(SparePart).filter(SparePart.PartId == pid).first()
        if part is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Spare part with PartId {pid} not found.",
            )

        previous_stock = int(part.AvailableStock or 0)
        if delta > 0:
            if previous_stock < delta:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        f"Insufficient stock for spare part '{part.PartName}' "
                        f"(PartId {part.PartId}): requested {delta} additional, "
                        f"available {previous_stock}."
                    ),
                )
            updated_stock = previous_stock - delta
            part.AvailableStock = updated_stock
            part.Status = compute_spare_part_status(updated_stock, part.MinStock)
            part.UpdatedAt = func.sysdatetime()
            build_spare_part_transaction(
                db,
                part_id=part.PartId,
                part_name=part.PartName,
                transaction_type="DEDUCT",
                quantity=delta,
                previous_stock=previous_stock,
                updated_stock=updated_stock,
                machine_id=machine_id,
                machine_name=machine_name,
                breakdown_id=None,
                issued_to_reference=pm_code,
                purpose=deduct_purpose,
                transaction_date=txn_dt,
                updated_by_user_id=current_user.user_id,
                updated_by_name=current_user.full_name,
            )
        else:
            restore_qty = -delta
            updated_stock = previous_stock + restore_qty
            part.AvailableStock = updated_stock
            part.Status = compute_spare_part_status(updated_stock, part.MinStock)
            part.UpdatedAt = func.sysdatetime()
            build_spare_part_transaction(
                db,
                part_id=part.PartId,
                part_name=part.PartName,
                transaction_type="RETURN",
                quantity=restore_qty,
                previous_stock=previous_stock,
                updated_stock=updated_stock,
                machine_id=machine_id,
                machine_name=machine_name,
                breakdown_id=None,
                issued_to_reference=pm_code,
                purpose=return_purpose,
                transaction_date=txn_dt,
                updated_by_user_id=current_user.user_id,
                updated_by_name=current_user.full_name,
            )


def _serialize_pm(item: PMCheckSheet) -> PMOut:
    machine = item.machine
    sub_machine = item.sub_machine

    items_out = [
        PMCheckItemOut(
            pm_item_id=row.pm_item_id,
            pm_id=row.pm_id,
            s_no=row.s_no,
            area=row.area,
            check_point=row.check_point,
            procedure_text=row.procedure_text,
            checking_method=row.checking_method,
            specification=row.specification,
            frequency=row.frequency,
            observation_before_pm=row.observation_before_pm,
            judgement=row.judgement,
            action_taken_after_pm=row.action_taken_after_pm,
            decision=row.decision,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )
        for row in sorted(item.items or [], key=lambda x: _pm_sno_sort_key(x.s_no))
    ]

    rejection_reason: Optional[str] = None
    if item.status == "REJECTED":
        if item.reviewed_by_user_id is None and item.admin_remarks:
            rejection_reason = item.admin_remarks
        else:
            rejection_reason = item.engineer_remarks or item.admin_remarks

    return PMOut(
        pm_id=item.pm_id,
        pm_code=item.pm_code,
        doc_no=item.doc_no,
        rev_no=item.rev_no,
        rev_date=item.rev_date,
        machine_id=item.machine_id,
        machine_name=machine.MachineName if machine else "",
        main_machine=machine.MainMachine if machine else "",
        sub_machine_id=item.sub_machine_id,
        sub_machine_name=sub_machine.MachineName if sub_machine else None,
        sub_category=sub_machine.SubCategory if sub_machine else None,
        model=item.model,
        date_of_insp=item.date_of_insp,
        inspected_by=item.inspected_by,
        start_time=item.start_time,
        end_time=item.end_time,
        frequency=item.frequency,
        month_code=item.month_code,
        other_abnormalities=item.other_abnormalities,
        nozzle_top=item.nozzle_top,
        nozzle_bottom=item.nozzle_bottom,
        nozzle_opr=item.nozzle_opr,
        nozzle_nopr=item.nozzle_nopr,
        level_rear=item.level_rear,
        level_front=item.level_front,
        level_left=item.level_left,
        level_right=item.level_right,
        volt_rs=item.volt_rs,
        volt_st=item.volt_st,
        volt_rt=item.volt_rt,
        volt_re=item.volt_re,
        volt_se=item.volt_se,
        volt_te=item.volt_te,
        volt_ne=item.volt_ne,
        core_mtc_h1=item.core_mtc_h1,
        core_mtc_h2=item.core_mtc_h2,
        core_mtc_h3=item.core_mtc_h3,
        core_mtc_avg=item.core_mtc_avg,
        cavity_mtc_h1=item.cavity_mtc_h1,
        cavity_mtc_h2=item.cavity_mtc_h2,
        cavity_mtc_h3=item.cavity_mtc_h3,
        cavity_mtc_avg=item.cavity_mtc_avg,
        checked_by=item.checked_by,
        verified_by=item.verified_by,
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
        items=items_out,
        spare_parts_used=_get_pm_spare_parts_used(sa_inspect(item).session, item.pm_code),
        created_at=item.created_at,
        updated_at=item.updated_at,
    )


def _base_pm_query(db: Session):
    return db.query(PMCheckSheet).options(
        joinedload(PMCheckSheet.machine),
        joinedload(PMCheckSheet.sub_machine),
        joinedload(PMCheckSheet.created_by_user),
        joinedload(PMCheckSheet.assigned_technician_user),
        joinedload(PMCheckSheet.assigned_engineer_user),
        joinedload(PMCheckSheet.submitted_by_user),
        joinedload(PMCheckSheet.reviewed_by_user),
        joinedload(PMCheckSheet.approved_by_user),
        joinedload(PMCheckSheet.closed_by_user),
        selectinload(PMCheckSheet.items),
    )


def _get_pm_or_404(db: Session, identifier: str) -> PMCheckSheet:
    cleaned = str(identifier or "").strip()
    query = _base_pm_query(db)
    record: Optional[PMCheckSheet] = None
    if cleaned.isdigit():
        record = query.filter(PMCheckSheet.pm_id == int(cleaned)).first()
    if record is None:
        record = query.filter(
            func.lower(PMCheckSheet.pm_code) == cleaned.lower()
        ).first()
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"PM checksheet '{identifier}' not found.",
        )
    return record


def _add_months_clamped(anchor: date, months: int) -> date:
    """Step forward by calendar months with safe month-end clamping (e.g. Jan 31 + 1m -> Feb 28/29)."""
    total_months = (anchor.year * 12 + (anchor.month - 1)) + months
    year, month_zero = divmod(total_months, 12)
    month = month_zero + 1
    day = min(anchor.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def _generate_scheduled_dates(
    start_date: date, end_date: date, frequency: str
) -> list[date]:
    """
    Generate scheduled PM occurrence dates starting at start_date and stepping
    by frequency until the next occurrence exceeds end_date.
    Always includes start_date when start_date <= end_date.
    """
    if end_date < start_date:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="end_date must be greater than or equal to start_date.",
        )

    freq_key = str(frequency or "").strip().lower()
    day_steps = {
        "d": 1,
        "daily": 1,
        "w": 7,
        "weekly": 7,
    }
    month_steps = {
        "m": 1,
        "monthly": 1,
        "q": 3,
        "quarterly": 3,
        "h": 6,
        "half-yearly": 6,
        "half yearly": 6,
        "half_yearly": 6,
        "y": 12,
        "yearly": 12,
    }

    dates: list[date] = []
    step_index = 0
    while True:
        if freq_key in day_steps:
            occ = start_date + timedelta(days=day_steps[freq_key] * step_index)
        elif freq_key in month_steps:
            occ = _add_months_clamped(start_date, month_steps[freq_key] * step_index)
        else:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Unsupported frequency '{frequency}' for date-range scheduling.",
            )

        if occ > end_date:
            break

        dates.append(occ)
        step_index += 1
        if len(dates) > _MAX_AUTO_SCHEDULE_RECORDS:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    f"Date range exceeds maximum of {_MAX_AUTO_SCHEDULE_RECORDS} scheduled PM records per request. "
                    "Please use a shorter date range."
                ),
            )

    return dates


def _get_max_pm_seq_for_year(db: Session, year: int) -> int:
    prefix = f"PM-{year}-"
    existing_codes = (
        db.query(PMCheckSheet.pm_code)
        .filter(PMCheckSheet.pm_code.like(f"{prefix}%"))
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
    return max_seq


def _generate_next_pm_code(db: Session, year: int) -> str:
    return f"PM-{year}-{_get_max_pm_seq_for_year(db, year) + 1:03d}"


def _validate_machine_and_sub_machine(
    db: Session,
    machine_id: int,
    sub_machine_id: Optional[int],
    *,
    allow_unlinked_sub_machine: bool = False,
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
        if sub_machine.MachineId is None:
            if not allow_unlinked_sub_machine:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Sub-machine {sub_machine_id} is not linked to MachineId {machine_id}.",
                )
        elif sub_machine.MachineId != machine.MachineId:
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


def _upsert_pm_items(
    db: Session,
    checksheet: PMCheckSheet,
    items: list[PMCheckItemIn],
) -> None:
    if not items:
        return

    existing_by_sno = {
        row.s_no: row
        for row in db.query(PMCheckItem)
        .filter(PMCheckItem.pm_id == checksheet.pm_id)
        .all()
    }

    for item in items:
        existing = existing_by_sno.get(item.s_no)
        if existing is not None:
            existing.area = item.area
            existing.check_point = item.check_point
            if item.procedure_text is not None:
                existing.procedure_text = item.procedure_text
            if item.checking_method is not None:
                existing.checking_method = item.checking_method
            if item.specification is not None:
                existing.specification = item.specification
            existing.frequency = item.frequency
            existing.observation_before_pm = item.observation_before_pm
            existing.judgement = item.judgement
            existing.action_taken_after_pm = item.action_taken_after_pm
            existing.decision = item.decision
            existing.updated_at = func.sysdatetime()
        else:
            new_row = PMCheckItem(
                pm_id=checksheet.pm_id,
                s_no=item.s_no,
                area=item.area,
                check_point=item.check_point,
                procedure_text=item.procedure_text,
                checking_method=item.checking_method,
                specification=item.specification,
                frequency=item.frequency,
                observation_before_pm=item.observation_before_pm,
                judgement=item.judgement,
                action_taken_after_pm=item.action_taken_after_pm,
                decision=item.decision,
            )
            db.add(new_row)
            existing_by_sno[item.s_no] = new_row


# ===========================================================================
# PART A — Daily / Weekly / Monthly PM Check Sheets (STD/MNT/F04)
#          Table: dbo.DailyPMCheckSheets  |  Prefix: /api/pm/daily
#          (Declared BEFORE /{pm_identifier} so static '/daily' routes match first)
# ===========================================================================


def _serialize_json_col(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, str):
        cleaned = value.strip()
        return cleaned if cleaned else None
    return json.dumps(value, ensure_ascii=False)


def _deserialize_json_col(raw: Optional[str]) -> Optional[Any]:
    if raw is None or not str(raw).strip():
        return None
    try:
        return json.loads(raw)
    except (ValueError, TypeError):
        return raw


def _extract_revisions(entries_obj: Any) -> Optional[Any]:
    if isinstance(entries_obj, dict) and "revisions" in entries_obj:
        return entries_obj.get("revisions")
    return None


def _merge_revisions_into_entries(entries_obj: Any, revisions_val: Any) -> Any:
    if revisions_val is None:
        return entries_obj
    if entries_obj is None:
        return {"revisions": revisions_val}
    if isinstance(entries_obj, dict):
        return {**entries_obj, "revisions": revisions_val}
    if isinstance(entries_obj, list):
        return {"daily_entries": entries_obj, "revisions": revisions_val}
    return entries_obj


def _is_multi_day_daily_pm(record: DailyPMCheckSheet) -> bool:
    return str(record.frequency or "").strip().lower() in {"daily", "weekly"}


def _get_user_initials(full_name: Optional[str]) -> str:
    parts = [p for p in str(full_name or "").strip().split() if p]
    return "".join(p[0].upper() for p in parts)


def _ensure_entries_dict(entries_obj: Any) -> dict[str, Any]:
    if isinstance(entries_obj, dict):
        return dict(entries_obj)
    if isinstance(entries_obj, list):
        return {"daily_entries": list(entries_obj)}
    return {}


def _extract_day_statuses(
    entries_obj: Any,
    *,
    sheet_status: Optional[str] = None,
) -> dict[str, str]:
    entries = _ensure_entries_dict(entries_obj)
    raw_map = entries.get("dayStatuses")
    statuses: dict[str, str] = {}
    if isinstance(raw_map, dict):
        for k, v in raw_map.items():
            day_key = str(k).strip()
            val = str(v or "").strip().upper()
            if day_key.isdigit() and val:
                statuses[day_key] = val

    # Backfill legacy CLOSED sheets that predate per-day dayStatuses tracking
    if not statuses and str(sheet_status or "").strip().upper() == "CLOSED":
        performed = entries.get("performedBy") or entries.get("performed_by_initials") or {}
        if isinstance(performed, dict):
            for k, v in performed.items():
                day_key = str(k).strip()
                if day_key.isdigit() and str(v or "").strip():
                    statuses[day_key] = "CLOSED"
        for map_key in ("marks", "dataValues"):
            cell_map = entries.get(map_key)
            if isinstance(cell_map, dict):
                for cell_key, val in cell_map.items():
                    if str(val or "").strip() and "-" in str(cell_key):
                        day_part = str(cell_key).rsplit("-", 1)[-1].strip()
                        if day_part.isdigit():
                            statuses[day_part] = "CLOSED"
    return statuses


def _derive_multi_day_sheet_status(day_statuses: dict[str, str], default_status: str) -> str:
    """Derive summary sheet status from per-day statuses without masking other pending days."""
    vals = {str(v or "").strip().upper() for v in (day_statuses or {}).values() if str(v or "").strip()}
    if not vals:
        return default_status
    if "PENDING_ENGINEER_REVIEW" in vals:
        return "PENDING_ENGINEER_REVIEW"
    if "PENDING_ADMIN_APPROVAL" in vals:
        return "PENDING_ADMIN_APPROVAL"
    if "REJECTED" in vals:
        return "REJECTED"
    if "IN_PROGRESS" in vals or "DRAFT" in vals:
        return "IN_PROGRESS"
    if "CLOSED" in vals:
        return "CLOSED"
    return default_status


def _resolve_requested_day_key(
    payload: Any,
    day_statuses: dict[str, str],
    expected_status: str,
    active_day_hint: Any = None,
) -> Optional[str]:
    """Resolve the single dayKey targeted by a multi-day review/reject/approve action."""
    raw_req = getattr(payload, "active_day", None) if payload is not None else None
    if raw_req is not None and str(raw_req).strip().isdigit():
        return str(int(str(raw_req).strip()))
    if active_day_hint is not None and str(active_day_hint).strip().isdigit():
        hint_key = str(int(str(active_day_hint).strip()))
        if day_statuses.get(hint_key) == expected_status:
            return hint_key
    matching = [d for d, st in day_statuses.items() if st == expected_status and str(d).isdigit()]
    if matching:
        return max(matching, key=int)
    if active_day_hint is not None and str(active_day_hint).strip().isdigit():
        return str(int(str(active_day_hint).strip()))
    return None


def _detect_target_days_from_payload(
    existing_entries: Any,
    incoming_entries: Any,
) -> list[str]:
    inc = _ensure_entries_dict(incoming_entries)
    ext = _ensure_entries_dict(existing_entries)

    active_day = inc.get("activeDay") or inc.get("active_day")
    if active_day is not None and str(active_day).strip().isdigit():
        return [str(int(str(active_day).strip()))]

    changed_days: set[str] = set()
    for map_key in ("marks", "dataValues"):
        inc_map = inc.get(map_key)
        ext_map = ext.get(map_key) if isinstance(ext.get(map_key), dict) else {}
        if isinstance(inc_map, dict):
            for cell_key, val in inc_map.items():
                if "-" in str(cell_key):
                    day_part = str(cell_key).rsplit("-", 1)[-1].strip()
                    if day_part.isdigit() and str(val or "") != str(ext_map.get(cell_key, "") or ""):
                        changed_days.add(str(int(day_part)))

    inc_perf = inc.get("performedBy") or inc.get("performed_by_initials") or {}
    ext_perf = ext.get("performedBy") or ext.get("performed_by_initials") or {}
    if isinstance(inc_perf, dict):
        for k, val in inc_perf.items():
            day_str = str(k).strip()
            if day_str.isdigit() and str(val or "") != str((ext_perf if isinstance(ext_perf, dict) else {}).get(k, "") or ""):
                changed_days.add(str(int(day_str)))

    if changed_days:
        return sorted(changed_days, key=int)

    # Fallback: pick highest filled day in incoming performedBy
    if isinstance(inc_perf, dict):
        filled_days = [str(int(str(k).strip())) for k, v in inc_perf.items() if str(k).strip().isdigit() and str(v or "").strip()]
        if filled_days:
            return [max(filled_days, key=int)]
    return []


def _merge_entries_protecting_closed_days(
    existing_entries: Any,
    incoming_entries: Any,
    closed_days: set[str],
    day_statuses: dict[str, str],
) -> dict[str, Any]:
    ext = _ensure_entries_dict(existing_entries)
    inc = _ensure_entries_dict(incoming_entries)
    merged = {**ext, **inc}

    if closed_days:
        for map_key in ("marks", "dataValues"):
            ext_map = ext.get(map_key) if isinstance(ext.get(map_key), dict) else {}
            inc_map = inc.get(map_key) if isinstance(inc.get(map_key), dict) else {}
            next_map: dict[str, Any] = {}
            for k, v in inc_map.items():
                day_part = str(k).rsplit("-", 1)[-1].strip() if "-" in str(k) else ""
                if day_part.isdigit() and str(int(day_part)) in closed_days:
                    continue
                next_map[k] = v
            for k, v in ext_map.items():
                day_part = str(k).rsplit("-", 1)[-1].strip() if "-" in str(k) else ""
                if day_part.isdigit() and str(int(day_part)) in closed_days:
                    next_map[k] = v
            merged[map_key] = next_map

        for init_key in ("performedBy", "performed_by_initials", "verifiedBy", "verified_by_initials"):
            ext_init = ext.get(init_key) if isinstance(ext.get(init_key), dict) else {}
            inc_init = inc.get(init_key) if isinstance(inc.get(init_key), dict) else {}
            next_init: dict[str, Any] = {}
            for k, v in inc_init.items():
                if str(k).strip().isdigit() and str(int(str(k).strip())) in closed_days:
                    continue
                next_init[k] = v
            for k, v in ext_init.items():
                if str(k).strip().isdigit() and str(int(str(k).strip())) in closed_days:
                    next_init[k] = v
            if next_init or init_key in merged:
                merged[init_key] = next_init

        ext_list = ext.get("daily_entries") if isinstance(ext.get("daily_entries"), list) else []
        inc_list = inc.get("daily_entries") if isinstance(inc.get("daily_entries"), list) else []
        kept_ext = [
            e for e in ext_list
            if isinstance(e, dict) and str(e.get("day_of_month", "")).strip().isdigit()
            and str(int(str(e.get("day_of_month")).strip())) in closed_days
        ]
        kept_inc = [
            e for e in inc_list
            if not (
                isinstance(e, dict) and str(e.get("day_of_month", "")).strip().isdigit()
                and str(int(str(e.get("day_of_month")).strip())) in closed_days
            )
        ]
        merged["daily_entries"] = kept_ext + kept_inc

    if ext.get("startDate") and not merged.get("startDate"):
        merged["startDate"] = ext["startDate"]
    if day_statuses:
        merged["dayStatuses"] = dict(day_statuses)
    return merged


def _strip_embedded_obs_from_engineer_remarks(
    raw_remarks: Optional[str],
) -> tuple[Optional[str], Optional[list[Any]]]:
    """
    Strip any frontend-embedded __OBS_ROWS__:[...] payload from engineer_remarks while
    preserving the human remark text and any __VERIFIED_BY__:{...} suffix.
    Returns (cleaned_remarks, extracted_obs_rows).
    """
    if raw_remarks is None:
        return None, None
    working = str(raw_remarks)
    verified_suffix = ""
    ver_idx = working.find("__VERIFIED_BY__:")
    if ver_idx != -1:
        verified_suffix = working[ver_idx:].strip()
        working = working[:ver_idx].rstrip()

    extracted_obs: Optional[list[Any]] = None
    obs_idx = working.find("__OBS_ROWS__:")
    if obs_idx != -1:
        obs_json_part = working[obs_idx + len("__OBS_ROWS__:"):].strip()
        try:
            parsed = json.loads(obs_json_part)
            if isinstance(parsed, list):
                extracted_obs = parsed
        except (ValueError, TypeError):
            pass
        working = working[:obs_idx].rstrip()

    clean_text = working.strip()
    if clean_text and verified_suffix:
        return f"{clean_text}\n{verified_suffix}", extracted_obs
    if verified_suffix:
        return verified_suffix, extracted_obs
    return (clean_text or None), extracted_obs


def _strip_embedded_obs_from_admin_remarks(
    raw_remarks: Optional[str],
) -> tuple[Optional[str], Optional[list[Any]], Optional[list[Any]]]:
    """
    Strip embedded 'observations' inside __ADMIN_META__:{...} from admin_remarks while
    preserving human remark text and any remaining metadata (e.g., 'revisions').
    Returns (cleaned_remarks, extracted_obs_rows, extracted_rev_rows).
    """
    if raw_remarks is None:
        return None, None, None
    text_val = str(raw_remarks)
    meta_idx = text_val.find("__ADMIN_META__:")
    if meta_idx == -1:
        cleaned = text_val.strip()
        return (cleaned or None), None, None

    clean_text = text_val[:meta_idx].strip()
    meta_json_part = text_val[meta_idx + len("__ADMIN_META__:"):].strip()
    extracted_obs: Optional[list[Any]] = None
    extracted_revs: Optional[list[Any]] = None
    remaining_meta: dict[str, Any] = {}
    try:
        parsed = json.loads(meta_json_part)
        if isinstance(parsed, dict):
            if isinstance(parsed.get("observations"), list):
                extracted_obs = parsed.get("observations")
            if isinstance(parsed.get("revisions"), list):
                extracted_revs = parsed.get("revisions")
            remaining_meta = {
                k: v for k, v in parsed.items() if k != "observations"
            }
    except (ValueError, TypeError):
        remaining_meta = {}

    if remaining_meta:
        meta_str = f"__ADMIN_META__:{json.dumps(remaining_meta, ensure_ascii=False)}"
        combined = f"{clean_text}\n{meta_str}" if clean_text else meta_str
        return combined, extracted_obs, extracted_revs
    return (clean_text or None), extracted_obs, extracted_revs


def _clear_stale_embedded_observations(record: DailyPMCheckSheet) -> None:
    """Remove any stale shadow observations from engineer_remarks / admin_remarks."""
    if record.engineer_remarks:
        clean_eng, _ = _strip_embedded_obs_from_engineer_remarks(record.engineer_remarks)
        if clean_eng != record.engineer_remarks:
            record.engineer_remarks = clean_eng
    if record.admin_remarks:
        clean_adm, _, _ = _strip_embedded_obs_from_admin_remarks(record.admin_remarks)
        if clean_adm != record.admin_remarks:
            record.admin_remarks = clean_adm


def _apply_daily_pm_fill_fields(
    record: DailyPMCheckSheet,
    payload: DailyPMFillSubmitRequest,
    *,
    ignore_none_collections: bool = False,
    day_statuses: Optional[dict[str, str]] = None,
    closed_days: Optional[set[str]] = None,
) -> None:
    fields_set = payload.model_fields_set
    existing_entries = _deserialize_json_col(record.entries_data)
    existing_revisions = _extract_revisions(existing_entries)

    entries_updated = False
    next_entries = existing_entries

    if "entries_data" in fields_set and (not ignore_none_collections or payload.entries_data is not None):
        if closed_days or day_statuses:
            next_entries = _merge_entries_protecting_closed_days(
                existing_entries,
                payload.entries_data,
                closed_days or set(),
                day_statuses or {},
            )
        else:
            next_entries = payload.entries_data
        entries_updated = True
    elif day_statuses is not None:
        base_dict = _ensure_entries_dict(existing_entries)
        base_dict["dayStatuses"] = dict(day_statuses)
        next_entries = base_dict
        entries_updated = True

    if "revisions" in fields_set and payload.revisions is not None:
        next_entries = _merge_revisions_into_entries(next_entries, payload.revisions)
        entries_updated = True
    elif (
        entries_updated
        and existing_revisions is not None
        and isinstance(next_entries, dict)
        and "revisions" not in next_entries
    ):
        next_entries = {**next_entries, "revisions": existing_revisions}

    if entries_updated:
        record.entries_data = _serialize_json_col(next_entries)
        flag_modified(record, "entries_data")

    if "observations_data" in fields_set:
        # Always overwrite observations_data (including [], {}, or None) when explicitly provided
        # so edited or cleared rows replace prior saved values cleanly.
        record.observations_data = _serialize_json_col(payload.observations_data)
        flag_modified(record, "observations_data")
        _clear_stale_embedded_observations(record)

    if payload.rev_no is not None:
        record.rev_no = payload.rev_no
    if "rev_date" in fields_set and payload.rev_date is not None:
        record.rev_date = payload.rev_date
    if payload.prepared_by is not None:
        record.prepared_by = payload.prepared_by
    if payload.approved_by is not None:
        record.approved_by = payload.approved_by
    if payload.technician_remarks is not None:
        record.technician_remarks = payload.technician_remarks


def _serialize_daily_pm(
    item: DailyPMCheckSheet,
    *,
    scheduled_date: Optional[date] = None,
) -> DailyPMOut:
    machine = item.machine
    sub_machine = item.sub_machine
    entries_obj = _deserialize_json_col(item.entries_data)
    computed_day_statuses = _extract_day_statuses(entries_obj, sheet_status=item.status)
    if computed_day_statuses:
        entries_dict = _ensure_entries_dict(entries_obj)
        entries_dict["dayStatuses"] = computed_day_statuses
        entries_obj = entries_dict

    clean_eng_remarks, legacy_eng_obs = _strip_embedded_obs_from_engineer_remarks(
        item.engineer_remarks
    )
    clean_adm_remarks, legacy_adm_obs, legacy_adm_revs = (
        _strip_embedded_obs_from_admin_remarks(item.admin_remarks)
    )

    obs_obj = _deserialize_json_col(item.observations_data)
    if obs_obj is None:
        obs_obj = legacy_adm_obs or legacy_eng_obs

    revisions_obj = _extract_revisions(entries_obj)
    if revisions_obj is None and legacy_adm_revs:
        revisions_obj = legacy_adm_revs

    rejection_reason: Optional[str] = None
    if item.status == "REJECTED":
        if item.reviewed_by_user_id is None and clean_adm_remarks:
            rejection_reason = clean_adm_remarks
        else:
            rejection_reason = clean_eng_remarks or clean_adm_remarks

    return DailyPMOut(
        daily_pm_id=item.daily_pm_id,
        pm_code=item.pm_code,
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
        scheduled_date=scheduled_date,
        frequency=item.frequency,
        entries_data=entries_obj,
        observations_data=obs_obj,
        revisions=revisions_obj,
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
        engineer_remarks=clean_eng_remarks,
        approved_by_user_id=item.approved_by_user_id,
        approved_by_user=_serialize_user_ref(item.approved_by_user),
        approved_at=item.approved_at,
        closed_by_user_id=item.closed_by_user_id,
        closed_by_user=_serialize_user_ref(item.closed_by_user),
        closed_at=item.closed_at,
        admin_remarks=clean_adm_remarks,
        rejection_reason=rejection_reason,
        spare_parts_used=_get_pm_spare_parts_used(sa_inspect(item).session, item.pm_code),
        created_at=item.created_at,
        updated_at=item.updated_at,
    )


def _base_daily_pm_query(db: Session):
    return db.query(DailyPMCheckSheet).options(
        joinedload(DailyPMCheckSheet.machine),
        joinedload(DailyPMCheckSheet.sub_machine),
        joinedload(DailyPMCheckSheet.created_by_user),
        joinedload(DailyPMCheckSheet.assigned_technician_user),
        joinedload(DailyPMCheckSheet.assigned_engineer_user),
        joinedload(DailyPMCheckSheet.submitted_by_user),
        joinedload(DailyPMCheckSheet.reviewed_by_user),
        joinedload(DailyPMCheckSheet.approved_by_user),
        joinedload(DailyPMCheckSheet.closed_by_user),
    )


def _get_daily_pm_or_404(db: Session, identifier: str) -> DailyPMCheckSheet:
    cleaned = str(identifier or "").strip()
    query = _base_daily_pm_query(db)
    record: Optional[DailyPMCheckSheet] = None
    if cleaned.isdigit():
        record = query.filter(DailyPMCheckSheet.daily_pm_id == int(cleaned)).first()
    if record is None:
        record = query.filter(
            func.lower(DailyPMCheckSheet.pm_code) == cleaned.lower()
        ).first()
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Daily PM checksheet '{identifier}' not found.",
        )
    return record


def _get_max_daily_pm_seq_for_year(db: Session, year: int) -> int:
    prefix = f"DPM-{year}-"
    existing_codes = (
        db.query(DailyPMCheckSheet.pm_code)
        .filter(DailyPMCheckSheet.pm_code.like(f"{prefix}%"))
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
    return max_seq


def _generate_next_daily_pm_code(db: Session, year: int) -> str:
    return f"DPM-{year}-{_get_max_daily_pm_seq_for_year(db, year) + 1:03d}"


@router.get(
    "/daily/checkpoints",
    response_model=DailyPMCheckPointListResponse,
    status_code=status.HTTP_200_OK,
)
def get_daily_pm_checkpoints(
    frequency: Optional[str] = Query(default=None),
    _: User = Depends(_require_pm_view),
) -> DailyPMCheckPointListResponse:
    """Read-only official STD/MNT/F04 27 checkpoints template (Daily / Weekly / Monthly)."""
    rows = STD_MNT_F04_CHECKPOINTS
    if frequency and frequency.strip() and frequency.strip().lower() != "all":
        target = frequency.strip().lower()
        rows = tuple(r for r in rows if r["frequency"].lower() == target)
    return DailyPMCheckPointListResponse(
        success=True,
        doc_no="STD/MNT/F04",
        total=len(rows),
        checkpoints=[DailyPMCheckPointOut(**r) for r in rows],
    )


@router.post(
    "/daily",
    response_model=DailyPMMutationResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_daily_pm_checksheet(
    payload: DailyPMCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_pm_creator_or_stage1_technician),
) -> DailyPMMutationResponse:
    machine, sub_machine = _validate_machine_and_sub_machine(
        db, payload.machine_id, payload.sub_machine_id
    )
    _validate_optional_user(db, payload.assigned_technician_id, "Assigned technician")
    _validate_optional_user(db, payload.assigned_engineer_id, "Assigned engineer")

    # Technician safety net: only allowed to initialize a missing cycle when a prior schedule already exists
    if not _is_pm_schedule_creator(db, current_user):
        parent_exists = (
            db.query(DailyPMCheckSheet)
            .filter(
                DailyPMCheckSheet.machine_id == machine.MachineId,
                DailyPMCheckSheet.sub_machine_id == (sub_machine.SubMachineId if sub_machine else None),
                DailyPMCheckSheet.frequency == payload.frequency,
            )
            .first()
        )
        if parent_exists is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only Admin or Maintenance Engineer can create a new Preventive Maintenance schedule.",
            )
        target_my = payload.month_year or (payload.start_date.strftime("%Y-%m") if payload.start_date else None)
        if target_my:
            existing_cycle = (
                db.query(DailyPMCheckSheet)
                .filter(
                    DailyPMCheckSheet.machine_id == machine.MachineId,
                    DailyPMCheckSheet.sub_machine_id == (sub_machine.SubMachineId if sub_machine else None),
                    DailyPMCheckSheet.frequency == payload.frequency,
                    DailyPMCheckSheet.month_year == target_my,
                )
                .first()
            )
            if existing_cycle is not None:
                loaded_existing = _get_daily_pm_or_404(db, str(existing_cycle.daily_pm_id))
                return DailyPMMutationResponse(
                    success=True,
                    message=f"Daily PM checksheet '{loaded_existing.pm_code}' already exists for {target_my}.",
                    daily_pm=_serialize_daily_pm(loaded_existing, scheduled_date=payload.start_date),
                )

    if payload.start_date is not None and payload.end_date is not None:
        scheduled_dates = _generate_scheduled_dates(
            payload.start_date, payload.end_date, payload.frequency
        )
        occurrences: list[tuple[str, Optional[date]]] = [
            (occ.strftime("%Y-%m"), occ) for occ in scheduled_dates
        ]
    else:
        single_month_year = payload.month_year or payload.start_date.strftime("%Y-%m")
        occurrences = [(single_month_year, payload.start_date)]

    seq_by_year: dict[int, int] = {}
    created_records: list[tuple[DailyPMCheckSheet, Optional[date]]] = []
    initial_entries = _merge_revisions_into_entries(payload.entries_data, payload.revisions)
    serialized_entries = _serialize_json_col(initial_entries)
    serialized_observations = _serialize_json_col(payload.observations_data)

    try:
        for month_year_val, occ_date in occurrences:
            year_val = int(month_year_val.split("-", 1)[0])
            if year_val not in seq_by_year:
                seq_by_year[year_val] = _get_max_daily_pm_seq_for_year(db, year_val)
            seq_by_year[year_val] += 1
            pm_code = f"DPM-{year_val}-{seq_by_year[year_val]:03d}"

            record = DailyPMCheckSheet(
                pm_code=pm_code,
                doc_no=payload.doc_no,
                rev_no=payload.rev_no,
                rev_date=payload.rev_date,
                machine_id=machine.MachineId,
                sub_machine_id=sub_machine.SubMachineId if sub_machine else None,
                month_year=month_year_val,
                frequency=payload.frequency,
                entries_data=serialized_entries,
                observations_data=serialized_observations,
                prepared_by=payload.prepared_by,
                approved_by=payload.approved_by,
                assigned_technician_id=payload.assigned_technician_id,
                assigned_engineer_id=payload.assigned_engineer_id,
                status="OPEN",
                created_by_user_id=current_user.user_id,
            )
            db.add(record)
            created_records.append((record, occ_date))

        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Unable to create Daily PM checksheet due to a database constraint ({exc.orig}).",
        )

    loaded_items = [
        _serialize_daily_pm(
            _get_daily_pm_or_404(db, str(rec.daily_pm_id)),
            scheduled_date=occ_date,
        )
        for rec, occ_date in created_records
    ]
    occ_dates_out = [occ for _, occ in created_records if occ is not None]
    msg = (
        f"Daily PM checksheet '{loaded_items[0].pm_code}' created successfully."
        if len(loaded_items) == 1
        else f"Created {len(loaded_items)} {payload.frequency} PM checksheets successfully."
    )
    return DailyPMMutationResponse(
        success=True,
        message=msg,
        daily_pm=loaded_items[0],
        created_count=len(loaded_items),
        scheduled_dates=occ_dates_out,
        items=loaded_items,
    )


@router.get(
    "/daily",
    response_model=DailyPMListResponse,
    status_code=status.HTTP_200_OK,
)
def list_daily_pm_checksheets(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    machine_id: Optional[int] = Query(default=None, ge=1),
    month_year: Optional[str] = Query(default=None),
    frequency: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    db: Session = Depends(get_db),
    _: User = Depends(_require_pm_view),
) -> DailyPMListResponse:
    query = _base_daily_pm_query(db)

    if status_filter and status_filter.strip() and status_filter.strip().lower() not in {"all", "all status"}:
        normalized = _STATUS_QUERY_ALIAS_MAP.get(
            status_filter.strip().lower(),
            status_filter.strip().upper(),
        )
        query = query.filter(DailyPMCheckSheet.status == normalized)

    if machine_id is not None:
        query = query.filter(DailyPMCheckSheet.machine_id == machine_id)

    if month_year and month_year.strip():
        query = query.filter(DailyPMCheckSheet.month_year == month_year.strip())

    if frequency and frequency.strip() and frequency.strip().lower() != "all":
        query = query.filter(
            func.lower(DailyPMCheckSheet.frequency) == frequency.strip().lower()
        )

    if search and search.strip():
        term = f"%{search.strip().lower()}%"
        query = query.outerjoin(DailyPMCheckSheet.machine).filter(
            or_(
                func.lower(DailyPMCheckSheet.pm_code).like(term),
                func.lower(DailyPMCheckSheet.doc_no).like(term),
                func.lower(DailyPMCheckSheet.month_year).like(term),
                func.lower(MachineList.MachineName).like(term),
            )
        )

    total = int(query.count())
    total_pages = math.ceil(total / page_size) if total > 0 else 1
    offset = (page - 1) * page_size

    rows = (
        query.order_by(
            DailyPMCheckSheet.month_year.desc(),
            DailyPMCheckSheet.daily_pm_id.desc(),
        )
        .offset(offset)
        .limit(page_size)
        .all()
    )

    return DailyPMListResponse(
        success=True,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
        items=[_serialize_daily_pm(r) for r in rows],
    )


@router.get(
    "/daily/{daily_pm_identifier}",
    response_model=DailyPMSingleResponse,
    status_code=status.HTTP_200_OK,
)
def get_daily_pm_checksheet(
    daily_pm_identifier: str,
    db: Session = Depends(get_db),
    _: User = Depends(_require_pm_view),
) -> DailyPMSingleResponse:
    record = _get_daily_pm_or_404(db, daily_pm_identifier)
    return DailyPMSingleResponse(success=True, daily_pm=_serialize_daily_pm(record))


@router.put(
    "/daily/{daily_pm_identifier}",
    response_model=DailyPMMutationResponse,
    status_code=status.HTTP_200_OK,
)
def update_daily_pm_schedule(
    daily_pm_identifier: str,
    payload: DailyPMScheduleUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(_require_pm_creator),
) -> DailyPMMutationResponse:
    record = _get_daily_pm_or_404(db, daily_pm_identifier)
    if record.status == "CLOSED":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Daily PM checksheet '{record.pm_code}' is already closed and cannot be edited.",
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

    loaded = _get_daily_pm_or_404(db, str(record.daily_pm_id))
    return DailyPMMutationResponse(
        success=True,
        message=f"Daily PM checksheet '{loaded.pm_code}' updated successfully.",
        daily_pm=_serialize_daily_pm(loaded),
    )


@router.delete(
    "/daily/{daily_pm_identifier}",
    response_model=DailyPMDeleteResponse,
    status_code=status.HTTP_200_OK,
)
def delete_daily_pm_schedule(
    daily_pm_identifier: str,
    db: Session = Depends(get_db),
    _: User = Depends(_require_pm_creator),
) -> DailyPMDeleteResponse:
    record = _get_daily_pm_or_404(db, daily_pm_identifier)
    deleted_id = record.daily_pm_id
    deleted_code = record.pm_code
    db.delete(record)
    db.commit()
    return DailyPMDeleteResponse(
        success=True,
        message=f"Daily PM checksheet '{deleted_code}' deleted successfully.",
        deleted_daily_pm_id=deleted_id,
        deleted_pm_code=deleted_code,
    )


@router.put(
    "/daily/{daily_pm_identifier}/fill",
    response_model=DailyPMMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.patch(
    "/daily/{daily_pm_identifier}/fill",
    response_model=DailyPMMutationResponse,
    status_code=status.HTTP_200_OK,
)
def fill_daily_pm_checksheet(
    daily_pm_identifier: str,
    payload: DailyPMFillSubmitRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_pm_stage1_technician),
) -> DailyPMMutationResponse:
    record = _get_daily_pm_or_404(db, daily_pm_identifier)
    allow_closed_reopen = _is_multi_day_daily_pm(record)
    allowed_statuses = (
        _DAILY_STAGE1_ALLOWED_STATUSES | {"CLOSED"}
        if allow_closed_reopen
        else _DAILY_STAGE1_ALLOWED_STATUSES
    )
    if record.status not in allowed_statuses:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Daily PM checksheet '{record.pm_code}' is in '{record.status}' status "
                "and cannot be edited in Stage 1."
            ),
        )

    existing_entries = _deserialize_json_col(record.entries_data)
    day_statuses = _extract_day_statuses(existing_entries, sheet_status=record.status)
    closed_days = {d for d, st in day_statuses.items() if st == "CLOSED"}
    target_days = _detect_target_days_from_payload(existing_entries, payload.entries_data)

    if allow_closed_reopen and target_days:
        blocked = [d for d in target_days if d in closed_days]
        if blocked:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Day {', '.join(blocked)} of Daily PM checksheet '{record.pm_code}' "
                    "is already approved and closed and cannot be edited."
                ),
            )
        for d in target_days:
            day_statuses[d] = "IN_PROGRESS"

    _apply_daily_pm_fill_fields(
        record,
        payload,
        ignore_none_collections=False,
        day_statuses=day_statuses if (allow_closed_reopen or day_statuses) else None,
        closed_days=closed_days if allow_closed_reopen else None,
    )

    if payload.spare_parts_used is not None:
        sync_day = target_days[0] if (allow_closed_reopen and target_days) else None
        _sync_pm_spare_parts_usage(
            db,
            pm_code=record.pm_code,
            machine_id=record.machine_id,
            machine_name=record.machine.MachineName if record.machine else None,
            spare_parts_used=payload.spare_parts_used,
            current_user=current_user,
            day_key=sync_day,
            occurrence_date=_resolve_month_day_occurrence_date(record.month_year, sync_day),
        )

    record.submitted_by_user_id = current_user.user_id
    if record.status in _STAGE1_ALLOWED_STATUSES or (allow_closed_reopen and record.status == "CLOSED"):
        record.status = "IN_PROGRESS"
    record.updated_at = func.sysdatetime()
    db.commit()

    loaded = _get_daily_pm_or_404(db, str(record.daily_pm_id))
    return DailyPMMutationResponse(
        success=True,
        message=f"Daily PM checksheet '{loaded.pm_code}' progress saved by Technician.",
        daily_pm=_serialize_daily_pm(loaded),
    )


@router.post(
    "/daily/{daily_pm_identifier}/submit",
    response_model=DailyPMMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.put(
    "/daily/{daily_pm_identifier}/submit",
    response_model=DailyPMMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.patch(
    "/daily/{daily_pm_identifier}/submit",
    response_model=DailyPMMutationResponse,
    status_code=status.HTTP_200_OK,
)
def submit_daily_pm_checksheet(
    daily_pm_identifier: str,
    payload: Optional[DailyPMFillSubmitRequest] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_pm_stage1_technician),
) -> DailyPMMutationResponse:
    record = _get_daily_pm_or_404(db, daily_pm_identifier)
    allow_closed_reopen = _is_multi_day_daily_pm(record)
    allowed_statuses = (
        _DAILY_STAGE1_ALLOWED_STATUSES | {"CLOSED"}
        if allow_closed_reopen
        else _DAILY_STAGE1_ALLOWED_STATUSES
    )
    if record.status not in allowed_statuses:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Daily PM checksheet '{record.pm_code}' is currently '{record.status}' "
                "and cannot be submitted by Technician."
            ),
        )

    existing_entries = _deserialize_json_col(record.entries_data)
    day_statuses = _extract_day_statuses(existing_entries, sheet_status=record.status)
    closed_days = {d for d, st in day_statuses.items() if st == "CLOSED"}
    incoming_entries = payload.entries_data if payload is not None else None
    target_days = _detect_target_days_from_payload(existing_entries, incoming_entries)

    if allow_closed_reopen and target_days:
        blocked = [d for d in target_days if d in closed_days]
        if blocked:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Day {', '.join(blocked)} of Daily PM checksheet '{record.pm_code}' "
                    "is already approved and closed and cannot be re-submitted."
                ),
            )
        for d in target_days:
            day_statuses[d] = "PENDING_ENGINEER_REVIEW"
    elif allow_closed_reopen and record.status == "CLOSED":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Daily PM checksheet '{record.pm_code}' has no open day selected for submission."
            ),
        )

    if payload is not None:
        _apply_daily_pm_fill_fields(
            record,
            payload,
            ignore_none_collections=True,
            day_statuses=day_statuses if (allow_closed_reopen or day_statuses) else None,
            closed_days=closed_days if allow_closed_reopen else None,
        )
        if payload.spare_parts_used is not None:
            sync_day = target_days[0] if (allow_closed_reopen and target_days) else None
            _sync_pm_spare_parts_usage(
                db,
                pm_code=record.pm_code,
                machine_id=record.machine_id,
                machine_name=record.machine.MachineName if record.machine else None,
                spare_parts_used=payload.spare_parts_used,
                current_user=current_user,
                day_key=sync_day,
                occurrence_date=_resolve_month_day_occurrence_date(record.month_year, sync_day),
            )
    elif day_statuses:
        next_entries = _ensure_entries_dict(existing_entries)
        next_entries["dayStatuses"] = dict(day_statuses)
        record.entries_data = _serialize_json_col(next_entries)

    if not record.prepared_by:
        record.prepared_by = current_user.full_name
    record.submitted_by_user_id = current_user.user_id
    record.submitted_at = datetime.now().replace(microsecond=0)
    record.status = "PENDING_ENGINEER_REVIEW"
    record.updated_at = func.sysdatetime()
    db.commit()

    loaded = _get_daily_pm_or_404(db, str(record.daily_pm_id))
    return DailyPMMutationResponse(
        success=True,
        message=f"Daily PM checksheet '{loaded.pm_code}' submitted for Maintenance Engineer review.",
        daily_pm=_serialize_daily_pm(loaded),
    )


@router.post(
    "/daily/{daily_pm_identifier}/review",
    response_model=DailyPMMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.put(
    "/daily/{daily_pm_identifier}/review",
    response_model=DailyPMMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.patch(
    "/daily/{daily_pm_identifier}/review",
    response_model=DailyPMMutationResponse,
    status_code=status.HTTP_200_OK,
)
def engineer_review_daily_pm_checksheet(
    daily_pm_identifier: str,
    payload: Optional[DailyPMEngineerReviewRequest] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_pm_stage2_engineer),
) -> DailyPMMutationResponse:
    record = _get_daily_pm_or_404(db, daily_pm_identifier)
    is_multi_day = str(record.frequency or "").strip().lower() in ("daily", "weekly")
    existing_entries = _ensure_entries_dict(_deserialize_json_col(record.entries_data))
    day_statuses = _extract_day_statuses(existing_entries, sheet_status=record.status)
    target_day = (
        _resolve_requested_day_key(
            payload,
            day_statuses,
            "PENDING_ENGINEER_REVIEW",
            existing_entries.get("activeDay") or existing_entries.get("active_day"),
        )
        if is_multi_day
        else None
    )

    if is_multi_day and target_day is not None:
        day_st = day_statuses.get(target_day)
        can_review_day = (
            day_st == "PENDING_ENGINEER_REVIEW"
            or (day_st is None and record.status == "PENDING_ENGINEER_REVIEW")
        )
        if not can_review_day:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Day {target_day} of Daily PM checksheet '{record.pm_code}' is currently "
                    f"'{day_st or record.status}'. Stage 2 review requires 'PENDING_ENGINEER_REVIEW'."
                ),
            )
    elif record.status != "PENDING_ENGINEER_REVIEW":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Daily PM checksheet '{record.pm_code}' is currently '{record.status}'. "
                "Stage 2 review requires status 'PENDING_ENGINEER_REVIEW' (Technician must submit Stage 1 first)."
            ),
        )

    eng_initials = _get_user_initials(current_user.full_name)
    if is_multi_day and target_day is not None:
        verified_map = (
            dict(existing_entries.get("verifiedBy"))
            if isinstance(existing_entries.get("verifiedBy"), dict)
            else {}
        )
        day_statuses[target_day] = "PENDING_ADMIN_APPROVAL"
        if eng_initials:
            verified_map[target_day] = eng_initials
        existing_entries["dayStatuses"] = day_statuses
        if verified_map:
            existing_entries["verifiedBy"] = verified_map
            existing_entries["verified_by_initials"] = verified_map
        record.entries_data = _serialize_json_col(existing_entries)
        flag_modified(record, "entries_data")

    record.reviewed_by_user_id = current_user.user_id
    record.reviewed_at = datetime.now().replace(microsecond=0)
    if payload is not None:
        clean_eng_remarks, embedded_obs = _strip_embedded_obs_from_engineer_remarks(
            payload.engineer_remarks
        )
        if payload.engineer_remarks is not None:
            record.engineer_remarks = clean_eng_remarks
        if "observations_data" in payload.model_fields_set:
            record.observations_data = _serialize_json_col(payload.observations_data)
            flag_modified(record, "observations_data")
            _clear_stale_embedded_observations(record)
        elif embedded_obs is not None:
            record.observations_data = _serialize_json_col(embedded_obs)
            flag_modified(record, "observations_data")
        if isinstance(payload.verified_by_initials, dict) and payload.verified_by_initials:
            verified_map = (
                dict(existing_entries.get("verifiedBy"))
                if isinstance(existing_entries.get("verifiedBy"), dict)
                else {}
            )
            for k, v in payload.verified_by_initials.items():
                if str(v or "").strip():
                    verified_map[str(k).strip()] = str(v).strip()
            existing_entries["verifiedBy"] = verified_map
            existing_entries["verified_by_initials"] = verified_map
            record.entries_data = _serialize_json_col(existing_entries)
            flag_modified(record, "entries_data")
    record.status = (
        _derive_multi_day_sheet_status(day_statuses, "PENDING_ADMIN_APPROVAL")
        if is_multi_day
        else "PENDING_ADMIN_APPROVAL"
    )
    record.updated_at = func.sysdatetime()
    db.commit()

    loaded = _get_daily_pm_or_404(db, str(record.daily_pm_id))
    return DailyPMMutationResponse(
        success=True,
        message=(
            f"Daily PM checksheet '{loaded.pm_code}' reviewed by Maintenance Engineer "
            "and forwarded to Admin for approval."
        ),
        daily_pm=_serialize_daily_pm(loaded),
    )


@router.post(
    "/daily/{daily_pm_identifier}/reject",
    response_model=DailyPMMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.put(
    "/daily/{daily_pm_identifier}/reject",
    response_model=DailyPMMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.patch(
    "/daily/{daily_pm_identifier}/reject",
    response_model=DailyPMMutationResponse,
    status_code=status.HTTP_200_OK,
)
def reject_daily_pm_checksheet(
    daily_pm_identifier: str,
    payload: Optional[DailyPMRejectRequest] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_pm_rejector),
) -> DailyPMMutationResponse:
    record = _get_daily_pm_or_404(db, daily_pm_identifier)
    now_dt = datetime.now().replace(microsecond=0)
    reason = payload.rejection_reason if payload is not None else None
    extracted_obs: Optional[list[Any]] = None
    extracted_revs: Optional[list[Any]] = None
    is_multi_day = str(record.frequency or "").strip().lower() in ("daily", "weekly")
    existing_entries = _ensure_entries_dict(_deserialize_json_col(record.entries_data))
    day_statuses = _extract_day_statuses(existing_entries, sheet_status=record.status)
    target_reject_status = "PENDING_ADMIN_APPROVAL" if _is_admin(current_user) else "PENDING_ENGINEER_REVIEW"
    target_day = (
        _resolve_requested_day_key(
            payload,
            day_statuses,
            target_reject_status,
            existing_entries.get("activeDay") or existing_entries.get("active_day"),
        )
        if is_multi_day
        else None
    )

    if _is_admin(current_user):
        if is_multi_day and target_day is not None:
            day_st = day_statuses.get(target_day)
            can_reject_day = (
                day_st == "PENDING_ADMIN_APPROVAL"
                or (day_st is None and record.status == "PENDING_ADMIN_APPROVAL")
            )
            if not can_reject_day:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        f"Day {target_day} of Daily PM checksheet '{record.pm_code}' is currently "
                        f"'{day_st or record.status}'. Admin can only reject days in 'PENDING_ADMIN_APPROVAL' status."
                    ),
                )
        elif record.status != "PENDING_ADMIN_APPROVAL":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Daily PM checksheet '{record.pm_code}' is currently '{record.status}'. "
                    "Admin can only reject Daily PM checksheets in 'PENDING_ADMIN_APPROVAL' status."
                ),
            )
        clean_reason, extracted_obs, extracted_revs = _strip_embedded_obs_from_admin_remarks(reason)
        final_reason = clean_reason or "Rejected by Admin."
        record.admin_remarks = final_reason
        if record.engineer_remarks:
            clean_eng, _ = _strip_embedded_obs_from_engineer_remarks(record.engineer_remarks)
            record.engineer_remarks = clean_eng
        if not is_multi_day:
            record.reviewed_by_user_id = None
            record.reviewed_at = None
            record.approved_by = None
            record.approved_by_user_id = None
            record.approved_at = None
            record.closed_by_user_id = None
            record.closed_at = None
        rejected_by_label = "Admin"
    else:
        if is_multi_day and target_day is not None:
            day_st = day_statuses.get(target_day)
            can_reject_day = (
                day_st == "PENDING_ENGINEER_REVIEW"
                or (day_st is None and record.status == "PENDING_ENGINEER_REVIEW")
            )
            if not can_reject_day:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        f"Day {target_day} of Daily PM checksheet '{record.pm_code}' is currently "
                        f"'{day_st or record.status}'. Engineer can only reject days in 'PENDING_ENGINEER_REVIEW' status."
                    ),
                )
        elif record.status != "PENDING_ENGINEER_REVIEW":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Daily PM checksheet '{record.pm_code}' is currently '{record.status}'. "
                    "Maintenance Engineer can only reject Daily PM checksheets in 'PENDING_ENGINEER_REVIEW' status."
                ),
            )
        clean_reason, extracted_obs = _strip_embedded_obs_from_engineer_remarks(reason)
        final_reason = clean_reason or "Rejected by Maintenance Engineer."
        record.reviewed_by_user_id = current_user.user_id
        record.reviewed_at = now_dt
        record.engineer_remarks = final_reason
        record.admin_remarks = None
        rejected_by_label = "Maintenance Engineer"

    if payload is not None and "observations_data" in payload.model_fields_set:
        record.observations_data = _serialize_json_col(payload.observations_data)
        flag_modified(record, "observations_data")
    elif extracted_obs is not None:
        record.observations_data = _serialize_json_col(extracted_obs)
        flag_modified(record, "observations_data")

    if payload is not None and "revisions" in payload.model_fields_set and payload.revisions is not None:
        existing_entries = _merge_revisions_into_entries(existing_entries, payload.revisions)
        record.entries_data = _serialize_json_col(existing_entries)
        flag_modified(record, "entries_data")
    elif extracted_revs is not None:
        existing_entries = _merge_revisions_into_entries(existing_entries, extracted_revs)
        record.entries_data = _serialize_json_col(existing_entries)
        flag_modified(record, "entries_data")

    if is_multi_day and target_day is not None and day_statuses.get(target_day) != "CLOSED":
        day_statuses[target_day] = "REJECTED"
        existing_entries["dayStatuses"] = day_statuses
        existing_entries["activeDay"] = int(target_day)
        record.entries_data = _serialize_json_col(existing_entries)
        flag_modified(record, "entries_data")

    record.status = (
        _derive_multi_day_sheet_status(day_statuses, "REJECTED")
        if is_multi_day
        else "REJECTED"
    )
    record.updated_at = func.sysdatetime()
    db.commit()

    loaded = _get_daily_pm_or_404(db, str(record.daily_pm_id))
    return DailyPMMutationResponse(
        success=True,
        message=(
            f"Daily PM checksheet '{loaded.pm_code}' rejected by {rejected_by_label}. "
            "Returned to Technician for revision and resubmission."
        ),
        daily_pm=_serialize_daily_pm(loaded),
    )


@router.post(
    "/daily/{daily_pm_identifier}/approve",
    response_model=DailyPMMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.put(
    "/daily/{daily_pm_identifier}/approve",
    response_model=DailyPMMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.patch(
    "/daily/{daily_pm_identifier}/approve",
    response_model=DailyPMMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.post(
    "/daily/{daily_pm_identifier}/close",
    response_model=DailyPMMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.put(
    "/daily/{daily_pm_identifier}/close",
    response_model=DailyPMMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.patch(
    "/daily/{daily_pm_identifier}/close",
    response_model=DailyPMMutationResponse,
    status_code=status.HTTP_200_OK,
)
def admin_approve_close_daily_pm_checksheet(
    daily_pm_identifier: str,
    payload: Optional[DailyPMAdminApproveRequest] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_pm_stage3_admin),
) -> DailyPMMutationResponse:
    record = _get_daily_pm_or_404(db, daily_pm_identifier)
    is_multi_day = str(record.frequency or "").strip().lower() in ("daily", "weekly")
    existing_entries = _ensure_entries_dict(_deserialize_json_col(record.entries_data))
    day_statuses = _extract_day_statuses(existing_entries, sheet_status=record.status)
    target_day = (
        _resolve_requested_day_key(
            payload,
            day_statuses,
            "PENDING_ADMIN_APPROVAL",
            existing_entries.get("activeDay") or existing_entries.get("active_day"),
        )
        if is_multi_day
        else None
    )

    if is_multi_day and target_day is not None:
        day_st = day_statuses.get(target_day)
        can_approve_day = (
            day_st == "PENDING_ADMIN_APPROVAL"
            or (day_st is None and record.status == "PENDING_ADMIN_APPROVAL")
        )
        if not can_approve_day:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Day {target_day} of Daily PM checksheet '{record.pm_code}' is currently "
                    f"'{day_st or record.status}'. Stage 3 approval requires 'PENDING_ADMIN_APPROVAL'."
                ),
            )
    elif record.status != "PENDING_ADMIN_APPROVAL":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Daily PM checksheet '{record.pm_code}' is currently '{record.status}'. "
                "Stage 3 approval requires status 'PENDING_ADMIN_APPROVAL' "
                "(Technician Stage 1 submission and Maintenance Engineer Stage 2 review must be completed first)."
            ),
        )

    if is_multi_day and target_day is not None:
        day_statuses[target_day] = "CLOSED"
        existing_entries["dayStatuses"] = day_statuses
        record.entries_data = _serialize_json_col(existing_entries)
        flag_modified(record, "entries_data")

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
        clean_adm_remarks, embedded_obs, embedded_revs = _strip_embedded_obs_from_admin_remarks(
            payload.admin_remarks
        )
        record.admin_remarks = clean_adm_remarks
        if "observations_data" in payload.model_fields_set:
            record.observations_data = _serialize_json_col(payload.observations_data)
            flag_modified(record, "observations_data")
            _clear_stale_embedded_observations(record)
        elif embedded_obs is not None:
            record.observations_data = _serialize_json_col(embedded_obs)
            flag_modified(record, "observations_data")
        if "revisions" in payload.model_fields_set and payload.revisions is not None:
            existing_entries = _merge_revisions_into_entries(existing_entries, payload.revisions)
            record.entries_data = _serialize_json_col(existing_entries)
            flag_modified(record, "entries_data")
        elif embedded_revs is not None:
            existing_entries = _merge_revisions_into_entries(existing_entries, embedded_revs)
            record.entries_data = _serialize_json_col(existing_entries)
            flag_modified(record, "entries_data")
    elif payload is not None:
        if "observations_data" in payload.model_fields_set:
            record.observations_data = _serialize_json_col(payload.observations_data)
            flag_modified(record, "observations_data")
            _clear_stale_embedded_observations(record)
        if "revisions" in payload.model_fields_set and payload.revisions is not None:
            existing_entries = _merge_revisions_into_entries(existing_entries, payload.revisions)
            record.entries_data = _serialize_json_col(existing_entries)
            flag_modified(record, "entries_data")
    record.status = (
        _derive_multi_day_sheet_status(day_statuses, "CLOSED")
        if is_multi_day
        else "CLOSED"
    )
    record.updated_at = func.sysdatetime()
    _ensure_next_daily_pm_cycle(db, record, current_user.user_id)
    db.commit()

    loaded = _get_daily_pm_or_404(db, str(record.daily_pm_id))
    return DailyPMMutationResponse(
        success=True,
        message=f"Daily PM checksheet '{loaded.pm_code}' approved and closed by Admin.",
        daily_pm=_serialize_daily_pm(loaded),
    )


# ===========================================================================
# PART A2 — Auxiliary PM Check Sheets (MTC / HOPPER_DRYER / VACUUM_LOADER)
#           Tables: dbo.AuxiliaryPMCheckSheets, dbo.AuxiliaryPMCheckPoints,
#                   dbo.AuxiliaryPMObservations
#           Prefix: /api/pm/auxiliary
#           (Declared BEFORE /{pm_identifier} so static '/auxiliary' routes match first)
# ===========================================================================

_AUX_TYPE_QUERY_MAP = {
    "mtc": "MTC",
    "mould temperature controller": "MTC",
    "mold temperature controller": "MTC",
    "hopper_dryer": "HOPPER_DRYER",
    "hopper dryer": "HOPPER_DRYER",
    "hopper-dryer": "HOPPER_DRYER",
    "hopperdryer": "HOPPER_DRYER",
    "hot air dryer": "HOPPER_DRYER",
    "hopper air dryer": "HOPPER_DRYER",
    "vacuum_loader": "VACUUM_LOADER",
    "vacuum loader": "VACUUM_LOADER",
    "vacuum-loader": "VACUUM_LOADER",
    "vacuumloader": "VACUUM_LOADER",
    "twin_loader": "VACUUM_LOADER",
    "twin loader": "VACUUM_LOADER",
    "twin-loader": "VACUUM_LOADER",
    "twinloader": "VACUUM_LOADER",
}

_AUX_FREQ_FILTER_MAP = {
    "d": "Daily",
    "daily": "Daily",
    "w": "Weekly",
    "weekly": "Weekly",
    "m": "Monthly",
    "monthly": "Monthly",
}


def _resolve_auxiliary_type_or_400(raw_type: str) -> str:
    cleaned = str(raw_type or "").strip()
    mapped = _AUX_TYPE_QUERY_MAP.get(cleaned.lower()) or (
        cleaned.upper() if cleaned.upper() in AUXILIARY_PM_TEMPLATES else None
    )
    if mapped not in AUXILIARY_PM_TEMPLATES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="auxiliary_type must be one of: MTC, HOPPER_DRYER, VACUUM_LOADER.",
        )
    return mapped


def _base_auxiliary_pm_query(db: Session):
    return db.query(AuxiliaryPMCheckSheet).options(
        joinedload(AuxiliaryPMCheckSheet.machine),
        joinedload(AuxiliaryPMCheckSheet.sub_machine),
        joinedload(AuxiliaryPMCheckSheet.created_by_user),
        joinedload(AuxiliaryPMCheckSheet.assigned_technician_user),
        joinedload(AuxiliaryPMCheckSheet.assigned_engineer_user),
        joinedload(AuxiliaryPMCheckSheet.submitted_by_user),
        joinedload(AuxiliaryPMCheckSheet.reviewed_by_user),
        joinedload(AuxiliaryPMCheckSheet.approved_by_user),
        joinedload(AuxiliaryPMCheckSheet.closed_by_user),
        selectinload(AuxiliaryPMCheckSheet.checkpoints),
        selectinload(AuxiliaryPMCheckSheet.observations),
    )


def _get_auxiliary_pm_or_404(db: Session, identifier: str) -> AuxiliaryPMCheckSheet:
    cleaned = str(identifier or "").strip()
    query = _base_auxiliary_pm_query(db)
    record: Optional[AuxiliaryPMCheckSheet] = None
    if cleaned.isdigit():
        record = query.filter(AuxiliaryPMCheckSheet.aux_pm_id == int(cleaned)).first()
    if record is None:
        record = query.filter(
            func.lower(AuxiliaryPMCheckSheet.aux_pm_code) == cleaned.lower()
        ).first()
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Auxiliary PM checksheet '{identifier}' not found.",
        )
    return record


def _get_max_aux_pm_seq_for_year(db: Session, year: int) -> int:
    prefix = f"APM-{year}-"
    existing_codes = (
        db.query(AuxiliaryPMCheckSheet.aux_pm_code)
        .filter(AuxiliaryPMCheckSheet.aux_pm_code.like(f"{prefix}%"))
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
    return max_seq


def _normalize_aux_observations_input(raw_obs: Any) -> list[AuxiliaryPMObservationIn]:
    """
    Accept either:
    - a list of row dicts ([{"row_no": 1, "obs_date": "2026-12-24", "cp_no": "1", "observation_and_actions": "..."}])
    - a flat key map ({"1-date": "2026-12-24", "1-cpNo": "1", "1-obs": "..."}) or numbered dict ({"1": {...}})
    Returns validated non-empty AuxiliaryPMObservationIn rows sorted by row_no.
    """
    if raw_obs is None:
        return []
    if isinstance(raw_obs, str):
        parsed = _deserialize_json_col(raw_obs)
        if parsed is None:
            return []
        raw_obs = parsed

    by_row: dict[int, dict[str, Any]] = {}
    if isinstance(raw_obs, list):
        for idx, item in enumerate(raw_obs):
            if isinstance(item, AuxiliaryPMObservationIn):
                row_no = item.row_no
                by_row[row_no] = {
                    "row_no": row_no,
                    "obs_date": item.obs_date,
                    "cp_no": item.cp_no,
                    "observation_and_actions": item.observation_and_actions,
                }
            elif isinstance(item, dict):
                raw_rno = item.get("row_no") or item.get("rowNo") or item.get("row") or item.get("s_no") or (idx + 1)
                try:
                    row_no = int(raw_rno)
                except (TypeError, ValueError):
                    continue
                if 1 <= row_no <= 20:
                    by_row[row_no] = {**item, "row_no": row_no}
    elif isinstance(raw_obs, dict):
        flat_re = re.compile(r"^(\d+)-(date|cpNo|obs)$")
        for key, val in raw_obs.items():
            m = flat_re.match(str(key))
            if m:
                row_no = int(m.group(1))
                field_part = m.group(2)
                if 1 <= row_no <= 20:
                    entry = by_row.setdefault(row_no, {"row_no": row_no})
                    if field_part == "date":
                        entry["obs_date"] = val
                    elif field_part == "cpNo":
                        entry["cp_no"] = val
                    elif field_part == "obs":
                        entry["observation_and_actions"] = val
            elif str(key).isdigit() and isinstance(val, dict):
                row_no = int(str(key))
                if 1 <= row_no <= 20:
                    by_row[row_no] = {**val, "row_no": row_no}

    validated: list[AuxiliaryPMObservationIn] = []
    for row_no in sorted(by_row.keys()):
        model = AuxiliaryPMObservationIn.model_validate(by_row[row_no])
        if model.obs_date is None and not model.cp_no and not model.observation_and_actions:
            continue
        validated.append(model)
    return validated


def _replace_auxiliary_pm_observations(
    db: Session,
    record: AuxiliaryPMCheckSheet,
    raw_obs: Any,
) -> None:
    """Replace all child AuxiliaryPMObservations rows cleanly (clearing blank/deleted rows)."""
    parsed_rows = _normalize_aux_observations_input(raw_obs)
    db.query(AuxiliaryPMObservation).filter(
        AuxiliaryPMObservation.aux_pm_id == record.aux_pm_id
    ).delete(synchronize_session=False)
    db.flush()

    for obs in parsed_rows:
        db.add(
            AuxiliaryPMObservation(
                aux_pm_id=record.aux_pm_id,
                row_no=obs.row_no,
                obs_date=obs.obs_date,
                cp_no=obs.cp_no,
                observation_and_actions=obs.observation_and_actions,
            )
        )


def _seed_auxiliary_pm_checkpoints(
    db: Session,
    record: AuxiliaryPMCheckSheet,
    template_checkpoints: tuple[dict, ...],
    overrides: Optional[list[AuxiliaryPMCheckPointIn]] = None,
) -> None:
    override_by_sno = {cp.s_no: cp for cp in (overrides or [])}
    seeded_snos: set[int] = set()
    for tpl in template_checkpoints:
        s_no = int(tpl["s_no"])
        ov = override_by_sno.get(s_no)
        db.add(
            AuxiliaryPMCheckPoint(
                aux_pm_id=record.aux_pm_id,
                s_no=s_no,
                check_point=(ov.check_point if ov and ov.check_point else tpl["check_point"]),
                frequency=(ov.frequency if ov and ov.frequency else tpl["frequency"]),
                where_to_check=(ov.where_to_check if ov and ov.where_to_check is not None else tpl.get("where_to_check")),
                how_to_check=(ov.how_to_check if ov and ov.how_to_check is not None else tpl.get("how_to_check")),
                reaction_plan=(ov.reaction_plan if ov and ov.reaction_plan is not None else tpl.get("reaction_plan")),
                days_data=_serialize_json_col(ov.days_data) if ov and ov.days_data is not None else None,
            )
        )
        seeded_snos.add(s_no)

    for ov in overrides or []:
        if ov.s_no not in seeded_snos and ov.check_point:
            db.add(
                AuxiliaryPMCheckPoint(
                    aux_pm_id=record.aux_pm_id,
                    s_no=ov.s_no,
                    check_point=ov.check_point,
                    frequency=ov.frequency or record.frequency,
                    where_to_check=ov.where_to_check,
                    how_to_check=ov.how_to_check,
                    reaction_plan=ov.reaction_plan,
                    days_data=_serialize_json_col(ov.days_data) if ov.days_data is not None else None,
                )
            )


def _update_auxiliary_pm_checkpoints(
    db: Session,
    record: AuxiliaryPMCheckSheet,
    checkpoints_in: Optional[list[AuxiliaryPMCheckPointIn]] = None,
    marks_in: Optional[dict[str, Any]] = None,
) -> None:
    existing_rows = (
        db.query(AuxiliaryPMCheckPoint)
        .filter(AuxiliaryPMCheckPoint.aux_pm_id == record.aux_pm_id)
        .all()
    )
    existing_by_sno = {row.s_no: row for row in existing_rows}

    if checkpoints_in is not None:
        for cp in checkpoints_in:
            row = existing_by_sno.get(cp.s_no)
            if row is not None:
                if cp.check_point is not None:
                    row.check_point = cp.check_point
                if cp.frequency is not None:
                    row.frequency = cp.frequency
                if cp.where_to_check is not None:
                    row.where_to_check = cp.where_to_check
                if cp.how_to_check is not None:
                    row.how_to_check = cp.how_to_check
                if cp.reaction_plan is not None:
                    row.reaction_plan = cp.reaction_plan
                if "days_data" in cp.model_fields_set:
                    row.days_data = _serialize_json_col(cp.days_data)
                    flag_modified(row, "days_data")
                row.updated_at = func.sysdatetime()
            elif cp.check_point:
                new_row = AuxiliaryPMCheckPoint(
                    aux_pm_id=record.aux_pm_id,
                    s_no=cp.s_no,
                    check_point=cp.check_point,
                    frequency=cp.frequency or record.frequency,
                    where_to_check=cp.where_to_check,
                    how_to_check=cp.how_to_check,
                    reaction_plan=cp.reaction_plan,
                    days_data=_serialize_json_col(cp.days_data) if cp.days_data is not None else None,
                )
                db.add(new_row)
                existing_by_sno[cp.s_no] = new_row

    if isinstance(marks_in, dict):
        marks_map = marks_in.get("marks") if isinstance(marks_in.get("marks"), dict) else marks_in
        per_sno_updates: dict[int, dict[str, Any]] = {}
        for cell_key, val in marks_map.items():
            if "-" not in str(cell_key):
                continue
            sno_part, day_part = str(cell_key).split("-", 1)
            if sno_part.strip().isdigit() and day_part.strip().isdigit():
                per_sno_updates.setdefault(int(sno_part.strip()), {})[str(int(day_part.strip()))] = val
        for s_no, day_updates in per_sno_updates.items():
            row = existing_by_sno.get(s_no)
            if row is None:
                continue
            current_days = _deserialize_json_col(row.days_data)
            merged_days = dict(current_days) if isinstance(current_days, dict) else {}
            merged_days.update(day_updates)
            row.days_data = _serialize_json_col(merged_days)
            flag_modified(row, "days_data")
            row.updated_at = func.sysdatetime()


def _clear_stale_embedded_aux_observations(record: AuxiliaryPMCheckSheet) -> None:
    if record.engineer_remarks:
        clean_eng, _ = _strip_embedded_obs_from_engineer_remarks(record.engineer_remarks)
        if clean_eng != record.engineer_remarks:
            record.engineer_remarks = clean_eng
    if record.admin_remarks:
        clean_adm, _, _ = _strip_embedded_obs_from_admin_remarks(record.admin_remarks)
        if clean_adm != record.admin_remarks:
            record.admin_remarks = clean_adm


def _serialize_auxiliary_pm(
    item: AuxiliaryPMCheckSheet,
    *,
    scheduled_date: Optional[date] = None,
) -> AuxiliaryPMOut:
    machine = item.machine
    sub_machine = item.sub_machine

    clean_eng_remarks, _ = _strip_embedded_obs_from_engineer_remarks(item.engineer_remarks)
    clean_adm_remarks, _, _ = _strip_embedded_obs_from_admin_remarks(item.admin_remarks)

    rejection_reason: Optional[str] = None
    if item.status == "REJECTED":
        if item.reviewed_by_user_id is None and clean_adm_remarks:
            rejection_reason = clean_adm_remarks
        else:
            rejection_reason = clean_eng_remarks or clean_adm_remarks

    checkpoints_out = [
        AuxiliaryPMCheckPointOut(
            checkpoint_id=cp.checkpoint_id,
            aux_pm_id=cp.aux_pm_id,
            s_no=cp.s_no,
            check_point=cp.check_point,
            frequency=cp.frequency,
            where_to_check=cp.where_to_check,
            how_to_check=cp.how_to_check,
            reaction_plan=cp.reaction_plan,
            days_data=_deserialize_json_col(cp.days_data),
            created_at=cp.created_at,
            updated_at=cp.updated_at,
        )
        for cp in sorted(item.checkpoints or [], key=lambda x: x.s_no)
    ]

    observations_out = [
        AuxiliaryPMObservationOut(
            obs_id=obs.obs_id,
            aux_pm_id=obs.aux_pm_id,
            row_no=obs.row_no,
            obs_date=obs.obs_date,
            cp_no=obs.cp_no,
            observation_and_actions=obs.observation_and_actions,
            created_at=obs.created_at,
            updated_at=obs.updated_at,
        )
        for obs in sorted(item.observations or [], key=lambda x: x.row_no)
    ]

    return AuxiliaryPMOut(
        aux_pm_id=item.aux_pm_id,
        aux_pm_code=item.aux_pm_code,
        auxiliary_type=item.auxiliary_type,
        equipment_name=item.equipment_name,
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
        scheduled_date=scheduled_date,
        frequency=item.frequency,
        prepared_by=item.prepared_by,
        approved_by=item.approved_by,
        performed_by_initials=_deserialize_json_col(item.performed_by_initials),
        verified_by_initials=_deserialize_json_col(item.verified_by_initials),
        revisions_data=_deserialize_json_col(item.revisions_data),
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
        engineer_remarks=clean_eng_remarks,
        approved_by_user_id=item.approved_by_user_id,
        approved_by_user=_serialize_user_ref(item.approved_by_user),
        approved_at=item.approved_at,
        closed_by_user_id=item.closed_by_user_id,
        closed_by_user=_serialize_user_ref(item.closed_by_user),
        closed_at=item.closed_at,
        admin_remarks=clean_adm_remarks,
        rejection_reason=rejection_reason,
        checkpoints=checkpoints_out,
        observations=observations_out,
        spare_parts_used=_get_pm_spare_parts_used(sa_inspect(item).session, item.aux_pm_code),
        created_at=item.created_at,
        updated_at=item.updated_at,
    )


def _apply_auxiliary_pm_fill_fields(
    db: Session,
    record: AuxiliaryPMCheckSheet,
    payload: AuxiliaryPMFillSubmitRequest,
) -> None:
    fields_set = payload.model_fields_set

    if "checkpoints" in fields_set or "marks" in fields_set:
        _update_auxiliary_pm_checkpoints(
            db,
            record,
            checkpoints_in=payload.checkpoints if "checkpoints" in fields_set else None,
            marks_in=payload.marks if "marks" in fields_set else None,
        )

    if "observations" in fields_set:
        _replace_auxiliary_pm_observations(db, record, payload.observations)
        _clear_stale_embedded_aux_observations(record)

    if "performed_by_initials" in fields_set:
        record.performed_by_initials = _serialize_json_col(payload.performed_by_initials)
        flag_modified(record, "performed_by_initials")
    if "verified_by_initials" in fields_set:
        record.verified_by_initials = _serialize_json_col(payload.verified_by_initials)
        flag_modified(record, "verified_by_initials")
    if "revisions_data" in fields_set:
        record.revisions_data = _serialize_json_col(payload.revisions_data)
        flag_modified(record, "revisions_data")

    if payload.rev_no is not None:
        record.rev_no = payload.rev_no
    if "rev_date" in fields_set and payload.rev_date is not None:
        record.rev_date = payload.rev_date
    if payload.prepared_by is not None:
        record.prepared_by = payload.prepared_by
    if payload.approved_by is not None:
        record.approved_by = payload.approved_by
    if payload.technician_remarks is not None:
        record.technician_remarks = payload.technician_remarks


@router.get(
    "/auxiliary/checkpoints",
    response_model=AuxiliaryPMCheckPointTemplateListResponse,
    status_code=status.HTTP_200_OK,
)
def get_auxiliary_pm_checkpoints(
    auxiliary_type: str = Query(..., description="MTC | HOPPER_DRYER | VACUUM_LOADER"),
    frequency: Optional[str] = Query(default=None, description="Optional: Daily | Weekly | Monthly"),
    _: User = Depends(_require_pm_view),
) -> AuxiliaryPMCheckPointTemplateListResponse:
    """Read-only official Sanko Gosei checkpoint template for MTC, HOPPER_DRYER, or VACUUM_LOADER."""
    norm_type = _resolve_auxiliary_type_or_400(auxiliary_type)
    tpl = AUXILIARY_PM_TEMPLATES[norm_type]
    rows = tpl["checkpoints"]
    if frequency and frequency.strip() and frequency.strip().lower() != "all":
        norm_freq = _AUX_FREQ_FILTER_MAP.get(frequency.strip().lower(), frequency.strip())
        rows = tuple(r for r in rows if r["frequency"].lower() == norm_freq.lower())

    return AuxiliaryPMCheckPointTemplateListResponse(
        success=True,
        auxiliary_type=tpl["auxiliary_type"],
        equipment_name=tpl["equipment_name"],
        doc_no=tpl["doc_no"],
        rev_no=tpl["rev_no"],
        rev_date=tpl["rev_date"],
        total=len(rows),
        checkpoints=[AuxiliaryPMCheckPointTemplateOut(**r) for r in rows],
    )


@router.post(
    "/auxiliary",
    response_model=AuxiliaryPMMutationResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_auxiliary_pm_checksheet(
    payload: AuxiliaryPMCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_pm_creator_or_stage1_technician),
) -> AuxiliaryPMMutationResponse:
    machine, sub_machine = _validate_machine_and_sub_machine(
        db, payload.machine_id, payload.sub_machine_id
    )
    _validate_optional_user(db, payload.assigned_technician_id, "Assigned technician")
    _validate_optional_user(db, payload.assigned_engineer_id, "Assigned engineer")

    # Technician safety net: only allowed to initialize a missing cycle when a prior schedule already exists
    if not _is_pm_schedule_creator(db, current_user):
        parent_exists = (
            db.query(AuxiliaryPMCheckSheet)
            .filter(
                AuxiliaryPMCheckSheet.machine_id == machine.MachineId,
                AuxiliaryPMCheckSheet.sub_machine_id == (sub_machine.SubMachineId if sub_machine else None),
                AuxiliaryPMCheckSheet.auxiliary_type == payload.auxiliary_type,
                AuxiliaryPMCheckSheet.frequency == payload.frequency,
            )
            .first()
        )
        if parent_exists is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only Admin or Maintenance Engineer can create a new Preventive Maintenance schedule.",
            )
        target_my = payload.month_year or (payload.start_date.strftime("%Y-%m") if payload.start_date else None)
        if target_my:
            existing_cycle = (
                db.query(AuxiliaryPMCheckSheet)
                .filter(
                    AuxiliaryPMCheckSheet.machine_id == machine.MachineId,
                    AuxiliaryPMCheckSheet.sub_machine_id == (sub_machine.SubMachineId if sub_machine else None),
                    AuxiliaryPMCheckSheet.auxiliary_type == payload.auxiliary_type,
                    AuxiliaryPMCheckSheet.frequency == payload.frequency,
                    AuxiliaryPMCheckSheet.month_year == target_my,
                )
                .first()
            )
            if existing_cycle is not None:
                loaded_existing = _get_auxiliary_pm_or_404(db, str(existing_cycle.aux_pm_id))
                return AuxiliaryPMMutationResponse(
                    success=True,
                    message=f"Auxiliary PM checksheet '{loaded_existing.aux_pm_code}' already exists for {target_my}.",
                    auxiliary_pm=_serialize_auxiliary_pm(loaded_existing, scheduled_date=payload.start_date),
                )

    tpl = AUXILIARY_PM_TEMPLATES[payload.auxiliary_type]
    equipment_name = payload.equipment_name or tpl["equipment_name"]
    doc_no = payload.doc_no or tpl["doc_no"]
    rev_no = payload.rev_no or tpl["rev_no"]
    rev_date = payload.rev_date if payload.rev_date is not None else tpl["rev_date"]

    if payload.start_date is not None and payload.end_date is not None:
        scheduled_dates = _generate_scheduled_dates(
            payload.start_date, payload.end_date, payload.frequency
        )
        occurrences: list[tuple[str, Optional[date]]] = [
            (occ.strftime("%Y-%m"), occ) for occ in scheduled_dates
        ]
    else:
        single_month_year = payload.month_year or payload.start_date.strftime("%Y-%m")
        occurrences = [(single_month_year, payload.start_date)]

    seq_by_year: dict[int, int] = {}
    created_records: list[tuple[AuxiliaryPMCheckSheet, Optional[date]]] = []
    ser_perf = _serialize_json_col(payload.performed_by_initials)
    ser_ver = _serialize_json_col(payload.verified_by_initials)
    ser_rev = _serialize_json_col(payload.revisions_data)

    try:
        for month_year_val, occ_date in occurrences:
            year_val = int(month_year_val.split("-", 1)[0])
            if year_val not in seq_by_year:
                seq_by_year[year_val] = _get_max_aux_pm_seq_for_year(db, year_val)
            seq_by_year[year_val] += 1
            aux_pm_code = f"APM-{year_val}-{seq_by_year[year_val]:03d}"

            record = AuxiliaryPMCheckSheet(
                aux_pm_code=aux_pm_code,
                auxiliary_type=payload.auxiliary_type,
                equipment_name=equipment_name,
                doc_no=doc_no,
                rev_no=rev_no,
                rev_date=rev_date,
                machine_id=machine.MachineId,
                sub_machine_id=sub_machine.SubMachineId if sub_machine else None,
                month_year=month_year_val,
                frequency=payload.frequency,
                prepared_by=payload.prepared_by,
                approved_by=payload.approved_by,
                performed_by_initials=ser_perf,
                verified_by_initials=ser_ver,
                revisions_data=ser_rev,
                assigned_technician_id=payload.assigned_technician_id,
                assigned_engineer_id=payload.assigned_engineer_id,
                status="OPEN",
                created_by_user_id=current_user.user_id,
            )
            db.add(record)
            db.flush()

            _seed_auxiliary_pm_checkpoints(
                db, record, tpl["checkpoints"], overrides=payload.checkpoints
            )
            if payload.observations is not None:
                _replace_auxiliary_pm_observations(db, record, payload.observations)

            created_records.append((record, occ_date))

        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Unable to create Auxiliary PM checksheet due to a database constraint ({exc.orig}).",
        )

    loaded_items = [
        _serialize_auxiliary_pm(
            _get_auxiliary_pm_or_404(db, str(rec.aux_pm_id)),
            scheduled_date=occ_date,
        )
        for rec, occ_date in created_records
    ]
    occ_dates_out = [occ for _, occ in created_records if occ is not None]
    msg = (
        f"Auxiliary PM checksheet '{loaded_items[0].aux_pm_code}' created successfully."
        if len(loaded_items) == 1
        else f"Created {len(loaded_items)} Auxiliary PM checksheets successfully."
    )
    return AuxiliaryPMMutationResponse(
        success=True,
        message=msg,
        auxiliary_pm=loaded_items[0],
        created_count=len(loaded_items),
        scheduled_dates=occ_dates_out,
        items=loaded_items,
    )


@router.get(
    "/auxiliary",
    response_model=AuxiliaryPMListResponse,
    status_code=status.HTTP_200_OK,
)
def list_auxiliary_pm_checksheets(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    machine_id: Optional[int] = Query(default=None, ge=1),
    sub_machine_id: Optional[int] = Query(default=None, ge=1),
    auxiliary_type: Optional[str] = Query(default=None),
    month_year: Optional[str] = Query(default=None),
    frequency: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    db: Session = Depends(get_db),
    _: User = Depends(_require_pm_view),
) -> AuxiliaryPMListResponse:
    query = _base_auxiliary_pm_query(db)

    if status_filter and status_filter.strip() and status_filter.strip().lower() not in {"all", "all status"}:
        normalized = _STATUS_QUERY_ALIAS_MAP.get(
            status_filter.strip().lower(),
            status_filter.strip().upper(),
        )
        query = query.filter(AuxiliaryPMCheckSheet.status == normalized)

    if machine_id is not None:
        query = query.filter(AuxiliaryPMCheckSheet.machine_id == machine_id)

    if sub_machine_id is not None:
        query = query.filter(AuxiliaryPMCheckSheet.sub_machine_id == sub_machine_id)

    if auxiliary_type and auxiliary_type.strip() and auxiliary_type.strip().lower() != "all":
        norm_type = _resolve_auxiliary_type_or_400(auxiliary_type)
        query = query.filter(AuxiliaryPMCheckSheet.auxiliary_type == norm_type)

    if month_year and month_year.strip():
        query = query.filter(AuxiliaryPMCheckSheet.month_year == month_year.strip())

    if frequency and frequency.strip() and frequency.strip().lower() != "all":
        norm_freq = _AUX_FREQ_FILTER_MAP.get(frequency.strip().lower(), frequency.strip())
        query = query.filter(func.lower(AuxiliaryPMCheckSheet.frequency) == norm_freq.lower())

    if search and search.strip():
        term = f"%{search.strip().lower()}%"
        query = (
            query.outerjoin(AuxiliaryPMCheckSheet.machine)
            .outerjoin(AuxiliaryPMCheckSheet.sub_machine)
            .filter(
                or_(
                    func.lower(AuxiliaryPMCheckSheet.aux_pm_code).like(term),
                    func.lower(AuxiliaryPMCheckSheet.equipment_name).like(term),
                    func.lower(AuxiliaryPMCheckSheet.doc_no).like(term),
                    func.lower(AuxiliaryPMCheckSheet.month_year).like(term),
                    func.lower(MachineList.MachineName).like(term),
                    func.lower(SubMachineList.MachineName).like(term),
                )
            )
        )

    total = int(query.count())
    total_pages = math.ceil(total / page_size) if total > 0 else 1
    offset = (page - 1) * page_size

    rows = (
        query.order_by(
            AuxiliaryPMCheckSheet.month_year.desc(),
            AuxiliaryPMCheckSheet.aux_pm_id.desc(),
        )
        .offset(offset)
        .limit(page_size)
        .all()
    )

    return AuxiliaryPMListResponse(
        success=True,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
        items=[_serialize_auxiliary_pm(r) for r in rows],
    )


@router.get(
    "/auxiliary/{aux_pm_identifier}",
    response_model=AuxiliaryPMSingleResponse,
    status_code=status.HTTP_200_OK,
)
def get_auxiliary_pm_checksheet(
    aux_pm_identifier: str,
    db: Session = Depends(get_db),
    _: User = Depends(_require_pm_view),
) -> AuxiliaryPMSingleResponse:
    record = _get_auxiliary_pm_or_404(db, aux_pm_identifier)
    return AuxiliaryPMSingleResponse(
        success=True,
        auxiliary_pm=_serialize_auxiliary_pm(record),
    )


@router.put(
    "/auxiliary/{aux_pm_identifier}",
    response_model=AuxiliaryPMMutationResponse,
    status_code=status.HTTP_200_OK,
)
def update_auxiliary_pm_schedule(
    aux_pm_identifier: str,
    payload: AuxiliaryPMScheduleUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(_require_pm_creator),
) -> AuxiliaryPMMutationResponse:
    record = _get_auxiliary_pm_or_404(db, aux_pm_identifier)
    if record.status == "CLOSED":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Auxiliary PM checksheet '{record.aux_pm_code}' is already closed and cannot be edited.",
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

    for attr in (
        "equipment_name", "doc_no", "rev_no", "rev_date",
        "month_year", "frequency", "prepared_by", "approved_by",
    ):
        if attr in fields_set:
            val = getattr(payload, attr)
            if attr in {"equipment_name", "doc_no", "rev_no", "month_year", "frequency"} and val is None:
                continue
            setattr(record, attr, val)

    if "revisions_data" in fields_set:
        record.revisions_data = _serialize_json_col(payload.revisions_data)
        flag_modified(record, "revisions_data")

    record.updated_at = func.sysdatetime()
    db.commit()

    loaded = _get_auxiliary_pm_or_404(db, str(record.aux_pm_id))
    return AuxiliaryPMMutationResponse(
        success=True,
        message=f"Auxiliary PM checksheet '{loaded.aux_pm_code}' updated successfully.",
        auxiliary_pm=_serialize_auxiliary_pm(loaded),
    )


@router.delete(
    "/auxiliary/{aux_pm_identifier}",
    response_model=AuxiliaryPMDeleteResponse,
    status_code=status.HTTP_200_OK,
)
def delete_auxiliary_pm_schedule(
    aux_pm_identifier: str,
    db: Session = Depends(get_db),
    _: User = Depends(_require_pm_creator),
) -> AuxiliaryPMDeleteResponse:
    record = _get_auxiliary_pm_or_404(db, aux_pm_identifier)
    deleted_id = record.aux_pm_id
    deleted_code = record.aux_pm_code
    db.delete(record)
    db.commit()
    return AuxiliaryPMDeleteResponse(
        success=True,
        message=f"Auxiliary PM checksheet '{deleted_code}' deleted successfully.",
        deleted_aux_pm_id=deleted_id,
        deleted_aux_pm_code=deleted_code,
    )


def _extract_aux_day_statuses(
    perf_obj: Any, *, sheet_status: Optional[str] = None
) -> dict[str, str]:
    statuses: dict[str, str] = {}
    if isinstance(perf_obj, dict):
        raw_ds = perf_obj.get("_dayStatuses") or perf_obj.get("dayStatuses")
        if isinstance(raw_ds, dict):
            for k, v in raw_ds.items():
                sk = str(k).strip()
                sv = str(v or "").strip().upper()
                if sk.isdigit() and sv:
                    statuses[str(int(sk))] = sv
        if str(sheet_status or "").strip().upper() == "CLOSED" and not statuses:
            for k, v in perf_obj.items():
                sk = str(k).strip()
                if sk.isdigit() and str(v or "").strip():
                    statuses[str(int(sk))] = "CLOSED"
    return statuses


def _detect_aux_target_days(
    existing_perf: Any,
    payload: Optional[AuxiliaryPMFillSubmitRequest],
    closed_days: set[str],
) -> list[str]:
    if payload is None:
        return []
    found: set[str] = set()
    inc_perf = payload.performed_by_initials
    if isinstance(inc_perf, dict):
        inc_ds = inc_perf.get("_dayStatuses") or inc_perf.get("dayStatuses")
        if isinstance(inc_ds, dict):
            for k, v in inc_ds.items():
                sk = str(k).strip()
                sv = str(v or "").strip().upper()
                if sk.isdigit() and sv in ("IN_PROGRESS", "DRAFT", "PENDING_ENGINEER_REVIEW", "REJECTED"):
                    found.add(str(int(sk)))
        old_perf = existing_perf if isinstance(existing_perf, dict) else {}
        for k, v in inc_perf.items():
            sk = str(k).strip()
            if sk.isdigit() and str(v or "").strip():
                dkey = str(int(sk))
                if dkey not in closed_days and str(old_perf.get(sk, old_perf.get(dkey, "")) or "").strip() != str(v).strip():
                    found.add(dkey)
    if not found and isinstance(payload.checkpoints, list):
        for cp in payload.checkpoints:
            dd = getattr(cp, "days_data", None)
            if isinstance(dd, dict):
                for dk, val in dd.items():
                    sk = str(dk).strip()
                    if sk.isdigit() and str(val or "").strip() and str(val).strip().upper() != "NOT_CHECKED":
                        dkey = str(int(sk))
                        if dkey not in closed_days:
                            found.add(dkey)
    return sorted(found, key=lambda x: int(x))


def _persist_aux_day_statuses(record: AuxiliaryPMCheckSheet, day_statuses: dict[str, str]) -> None:
    perf = _deserialize_json_col(record.performed_by_initials)
    if not isinstance(perf, dict):
        perf = {}
    perf["_dayStatuses"] = dict(day_statuses)
    record.performed_by_initials = _serialize_json_col(perf)
    flag_modified(record, "performed_by_initials")


@router.put(
    "/auxiliary/{aux_pm_identifier}/fill",
    response_model=AuxiliaryPMMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.patch(
    "/auxiliary/{aux_pm_identifier}/fill",
    response_model=AuxiliaryPMMutationResponse,
    status_code=status.HTTP_200_OK,
)
def fill_auxiliary_pm_checksheet(
    aux_pm_identifier: str,
    payload: AuxiliaryPMFillSubmitRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_pm_stage1_technician),
) -> AuxiliaryPMMutationResponse:
    record = _get_auxiliary_pm_or_404(db, aux_pm_identifier)
    allow_closed_reopen = str(record.frequency or "").strip().lower() in ("d", "daily", "w", "weekly")
    allowed_statuses = (
        _DAILY_STAGE1_ALLOWED_STATUSES | {"CLOSED"}
        if allow_closed_reopen
        else _DAILY_STAGE1_ALLOWED_STATUSES
    )
    if record.status not in allowed_statuses:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Auxiliary PM checksheet '{record.aux_pm_code}' is in '{record.status}' status "
                "and cannot be edited in Stage 1."
            ),
        )

    existing_perf = _deserialize_json_col(record.performed_by_initials)
    day_statuses = _extract_aux_day_statuses(existing_perf, sheet_status=record.status)
    closed_days = {d for d, st in day_statuses.items() if st == "CLOSED"}
    target_days = _detect_aux_target_days(existing_perf, payload, closed_days)

    if allow_closed_reopen and target_days:
        blocked = [d for d in target_days if d in closed_days]
        if blocked:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Day {', '.join(blocked)} of Auxiliary PM checksheet '{record.aux_pm_code}' "
                    "is already approved and closed and cannot be edited."
                ),
            )
        for d in target_days:
            day_statuses[d] = "IN_PROGRESS"

    _apply_auxiliary_pm_fill_fields(db, record, payload)
    if allow_closed_reopen or day_statuses:
        for cd in closed_days:
            day_statuses[cd] = "CLOSED"
        _persist_aux_day_statuses(record, day_statuses)

    if payload.spare_parts_used is not None:
        sync_day = target_days[0] if (allow_closed_reopen and target_days) else None
        _sync_pm_spare_parts_usage(
            db,
            pm_code=record.aux_pm_code,
            machine_id=record.machine_id,
            machine_name=record.machine.MachineName if record.machine else None,
            spare_parts_used=payload.spare_parts_used,
            current_user=current_user,
            day_key=sync_day,
            occurrence_date=_resolve_month_day_occurrence_date(record.month_year, sync_day),
        )

    record.submitted_by_user_id = current_user.user_id
    if record.status in _STAGE1_ALLOWED_STATUSES or (allow_closed_reopen and record.status == "CLOSED"):
        record.status = "IN_PROGRESS"
    record.updated_at = func.sysdatetime()
    db.commit()

    loaded = _get_auxiliary_pm_or_404(db, str(record.aux_pm_id))
    return AuxiliaryPMMutationResponse(
        success=True,
        message=f"Auxiliary PM checksheet '{loaded.aux_pm_code}' progress saved by Technician.",
        auxiliary_pm=_serialize_auxiliary_pm(loaded),
    )


@router.post(
    "/auxiliary/{aux_pm_identifier}/submit",
    response_model=AuxiliaryPMMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.put(
    "/auxiliary/{aux_pm_identifier}/submit",
    response_model=AuxiliaryPMMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.patch(
    "/auxiliary/{aux_pm_identifier}/submit",
    response_model=AuxiliaryPMMutationResponse,
    status_code=status.HTTP_200_OK,
)
def submit_auxiliary_pm_checksheet(
    aux_pm_identifier: str,
    payload: Optional[AuxiliaryPMFillSubmitRequest] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_pm_stage1_technician),
) -> AuxiliaryPMMutationResponse:
    record = _get_auxiliary_pm_or_404(db, aux_pm_identifier)
    allow_closed_reopen = str(record.frequency or "").strip().lower() in ("d", "daily", "w", "weekly")
    allowed_statuses = (
        _DAILY_STAGE1_ALLOWED_STATUSES | {"CLOSED"}
        if allow_closed_reopen
        else _DAILY_STAGE1_ALLOWED_STATUSES
    )
    if record.status not in allowed_statuses:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Auxiliary PM checksheet '{record.aux_pm_code}' is currently '{record.status}' "
                "and cannot be submitted by Technician."
            ),
        )

    existing_perf = _deserialize_json_col(record.performed_by_initials)
    day_statuses = _extract_aux_day_statuses(existing_perf, sheet_status=record.status)
    closed_days = {d for d, st in day_statuses.items() if st == "CLOSED"}
    target_days = _detect_aux_target_days(existing_perf, payload, closed_days)

    if allow_closed_reopen and target_days:
        blocked = [d for d in target_days if d in closed_days]
        if blocked:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Day {', '.join(blocked)} of Auxiliary PM checksheet '{record.aux_pm_code}' "
                    "is already approved and closed and cannot be re-submitted."
                ),
            )
        # Reject strictly future target days (> today)
        my_parts = str(record.month_year or "").strip().split("-")
        if len(my_parts) >= 2 and my_parts[0].isdigit() and my_parts[1].isdigit():
            y_val, m_val = int(my_parts[0]), int(my_parts[1])
            today_local = date.today()
            max_day = calendar.monthrange(y_val, m_val)[1]
            for d in target_days:
                d_int = int(d)
                if 1 <= d_int <= max_day and date(y_val, m_val, d_int) > today_local:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=f"Day {d_int} ({y_val:04d}-{m_val:02d}-{d_int:02d}) is in the future and cannot be submitted yet.",
                    )
        for d in target_days:
            day_statuses[d] = "PENDING_ENGINEER_REVIEW"
    elif allow_closed_reopen and record.status == "CLOSED":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Auxiliary PM checksheet '{record.aux_pm_code}' has no open day selected for submission."
            ),
        )

    if payload is not None:
        _apply_auxiliary_pm_fill_fields(db, record, payload)
        if payload.spare_parts_used is not None:
            sync_day = target_days[0] if (allow_closed_reopen and target_days) else None
            _sync_pm_spare_parts_usage(
                db,
                pm_code=record.aux_pm_code,
                machine_id=record.machine_id,
                machine_name=record.machine.MachineName if record.machine else None,
                spare_parts_used=payload.spare_parts_used,
                current_user=current_user,
                day_key=sync_day,
                occurrence_date=_resolve_month_day_occurrence_date(record.month_year, sync_day),
            )

    if allow_closed_reopen or day_statuses:
        for cd in closed_days:
            day_statuses[cd] = "CLOSED"
        _persist_aux_day_statuses(record, day_statuses)

    if not record.prepared_by:
        record.prepared_by = current_user.full_name
    record.submitted_by_user_id = current_user.user_id
    record.submitted_at = datetime.now().replace(microsecond=0)
    record.status = "PENDING_ENGINEER_REVIEW"
    record.updated_at = func.sysdatetime()
    db.commit()

    loaded = _get_auxiliary_pm_or_404(db, str(record.aux_pm_id))
    return AuxiliaryPMMutationResponse(
        success=True,
        message=f"Auxiliary PM checksheet '{loaded.aux_pm_code}' submitted for Maintenance Engineer review.",
        auxiliary_pm=_serialize_auxiliary_pm(loaded),
    )


@router.post(
    "/auxiliary/{aux_pm_identifier}/review",
    response_model=AuxiliaryPMMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.put(
    "/auxiliary/{aux_pm_identifier}/review",
    response_model=AuxiliaryPMMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.patch(
    "/auxiliary/{aux_pm_identifier}/review",
    response_model=AuxiliaryPMMutationResponse,
    status_code=status.HTTP_200_OK,
)
def engineer_review_auxiliary_pm_checksheet(
    aux_pm_identifier: str,
    payload: Optional[AuxiliaryPMEngineerReviewRequest] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_pm_stage2_engineer),
) -> AuxiliaryPMMutationResponse:
    record = _get_auxiliary_pm_or_404(db, aux_pm_identifier)
    is_multi_day = str(record.frequency or "").strip().lower() in ("daily", "weekly")
    existing_perf = _deserialize_json_col(record.performed_by_initials)
    day_statuses = _extract_aux_day_statuses(existing_perf, sheet_status=None)
    target_day = (
        _resolve_requested_day_key(payload, day_statuses, "PENDING_ENGINEER_REVIEW")
        if is_multi_day
        else None
    )

    if is_multi_day and target_day is not None:
        day_st = day_statuses.get(target_day)
        can_review_day = (
            day_st == "PENDING_ENGINEER_REVIEW"
            or (day_st is None and record.status == "PENDING_ENGINEER_REVIEW")
        )
        if not can_review_day:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Day {target_day} of Auxiliary PM checksheet '{record.aux_pm_code}' is currently "
                    f"'{day_st or record.status}'. Stage 2 review requires 'PENDING_ENGINEER_REVIEW'."
                ),
            )
    elif record.status != "PENDING_ENGINEER_REVIEW":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Auxiliary PM checksheet '{record.aux_pm_code}' is currently '{record.status}'. "
                "Stage 2 review requires status 'PENDING_ENGINEER_REVIEW' (Technician must submit Stage 1 first)."
            ),
        )

    record.reviewed_by_user_id = current_user.user_id
    record.reviewed_at = datetime.now().replace(microsecond=0)
    if payload is not None:
        clean_eng_remarks, embedded_obs = _strip_embedded_obs_from_engineer_remarks(
            payload.engineer_remarks
        )
        if payload.engineer_remarks is not None:
            record.engineer_remarks = clean_eng_remarks
        if "observations" in payload.model_fields_set:
            _replace_auxiliary_pm_observations(db, record, payload.observations)
            _clear_stale_embedded_aux_observations(record)
        elif embedded_obs is not None:
            _replace_auxiliary_pm_observations(db, record, embedded_obs)
        if "verified_by_initials" in payload.model_fields_set:
            record.verified_by_initials = _serialize_json_col(payload.verified_by_initials)
            flag_modified(record, "verified_by_initials")

    if is_multi_day and target_day is not None:
        day_statuses[target_day] = "PENDING_ADMIN_APPROVAL"
        _persist_aux_day_statuses(record, day_statuses)
        eng_initials = _get_user_initials(current_user.full_name)
        if eng_initials:
            ver_obj = _deserialize_json_col(record.verified_by_initials)
            ver_map = dict(ver_obj) if isinstance(ver_obj, dict) else {}
            ver_map[target_day] = eng_initials
            record.verified_by_initials = _serialize_json_col(ver_map)
            flag_modified(record, "verified_by_initials")

    record.status = (
        _derive_multi_day_sheet_status(day_statuses, "PENDING_ADMIN_APPROVAL")
        if is_multi_day
        else "PENDING_ADMIN_APPROVAL"
    )
    record.updated_at = func.sysdatetime()
    db.commit()

    loaded = _get_auxiliary_pm_or_404(db, str(record.aux_pm_id))
    return AuxiliaryPMMutationResponse(
        success=True,
        message=(
            f"Auxiliary PM checksheet '{loaded.aux_pm_code}' reviewed by Maintenance Engineer "
            "and forwarded to Admin for approval."
        ),
        auxiliary_pm=_serialize_auxiliary_pm(loaded),
    )


@router.post(
    "/auxiliary/{aux_pm_identifier}/reject",
    response_model=AuxiliaryPMMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.put(
    "/auxiliary/{aux_pm_identifier}/reject",
    response_model=AuxiliaryPMMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.patch(
    "/auxiliary/{aux_pm_identifier}/reject",
    response_model=AuxiliaryPMMutationResponse,
    status_code=status.HTTP_200_OK,
)
def reject_auxiliary_pm_checksheet(
    aux_pm_identifier: str,
    payload: Optional[AuxiliaryPMRejectRequest] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_pm_rejector),
) -> AuxiliaryPMMutationResponse:
    record = _get_auxiliary_pm_or_404(db, aux_pm_identifier)
    now_dt = datetime.now().replace(microsecond=0)
    reason = payload.rejection_reason if payload is not None else None
    extracted_obs: Optional[list[Any]] = None
    extracted_revs: Optional[list[Any]] = None
    is_multi_day = str(record.frequency or "").strip().lower() in ("daily", "weekly")
    existing_perf = _deserialize_json_col(record.performed_by_initials)
    day_statuses = _extract_aux_day_statuses(existing_perf, sheet_status=None)
    target_reject_status = "PENDING_ADMIN_APPROVAL" if _is_admin(current_user) else "PENDING_ENGINEER_REVIEW"
    target_day = (
        _resolve_requested_day_key(payload, day_statuses, target_reject_status)
        if is_multi_day
        else None
    )

    if _is_admin(current_user):
        if is_multi_day and target_day is not None:
            day_st = day_statuses.get(target_day)
            can_reject_day = (
                day_st == "PENDING_ADMIN_APPROVAL"
                or (day_st is None and record.status == "PENDING_ADMIN_APPROVAL")
            )
            if not can_reject_day:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        f"Day {target_day} of Auxiliary PM checksheet '{record.aux_pm_code}' is currently "
                        f"'{day_st or record.status}'. Admin can only reject days in 'PENDING_ADMIN_APPROVAL' status."
                    ),
                )
        elif record.status != "PENDING_ADMIN_APPROVAL":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Auxiliary PM checksheet '{record.aux_pm_code}' is currently '{record.status}'. "
                    "Admin can only reject Auxiliary PM checksheets in 'PENDING_ADMIN_APPROVAL' status."
                ),
            )
        clean_reason, extracted_obs, extracted_revs = _strip_embedded_obs_from_admin_remarks(reason)
        final_reason = clean_reason or "Rejected by Admin."
        record.admin_remarks = final_reason
        if record.engineer_remarks:
            clean_eng, _ = _strip_embedded_obs_from_engineer_remarks(record.engineer_remarks)
            record.engineer_remarks = clean_eng
        if not is_multi_day:
            record.reviewed_by_user_id = None
            record.reviewed_at = None
            record.approved_by = None
            record.approved_by_user_id = None
            record.approved_at = None
            record.closed_by_user_id = None
            record.closed_at = None
        rejected_by_label = "Admin"
    else:
        if is_multi_day and target_day is not None:
            day_st = day_statuses.get(target_day)
            can_reject_day = (
                day_st == "PENDING_ENGINEER_REVIEW"
                or (day_st is None and record.status == "PENDING_ENGINEER_REVIEW")
            )
            if not can_reject_day:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        f"Day {target_day} of Auxiliary PM checksheet '{record.aux_pm_code}' is currently "
                        f"'{day_st or record.status}'. Engineer can only reject days in 'PENDING_ENGINEER_REVIEW' status."
                    ),
                )
        elif record.status != "PENDING_ENGINEER_REVIEW":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Auxiliary PM checksheet '{record.aux_pm_code}' is currently '{record.status}'. "
                    "Maintenance Engineer can only reject Auxiliary PM checksheets in 'PENDING_ENGINEER_REVIEW' status."
                ),
            )
        clean_reason, extracted_obs = _strip_embedded_obs_from_engineer_remarks(reason)
        final_reason = clean_reason or "Rejected by Maintenance Engineer."
        record.reviewed_by_user_id = current_user.user_id
        record.reviewed_at = now_dt
        record.engineer_remarks = final_reason
        record.admin_remarks = None
        rejected_by_label = "Maintenance Engineer"

    if payload is not None and "observations" in payload.model_fields_set:
        _replace_auxiliary_pm_observations(db, record, payload.observations)
    elif extracted_obs is not None:
        _replace_auxiliary_pm_observations(db, record, extracted_obs)

    if payload is not None and "revisions_data" in payload.model_fields_set:
        record.revisions_data = _serialize_json_col(payload.revisions_data)
        flag_modified(record, "revisions_data")
    elif extracted_revs is not None:
        record.revisions_data = _serialize_json_col(extracted_revs)
        flag_modified(record, "revisions_data")

    if is_multi_day and target_day is not None and day_statuses.get(target_day) != "CLOSED":
        day_statuses[target_day] = "REJECTED"
        _persist_aux_day_statuses(record, day_statuses)

    record.status = (
        _derive_multi_day_sheet_status(day_statuses, "REJECTED")
        if is_multi_day
        else "REJECTED"
    )
    record.updated_at = func.sysdatetime()
    db.commit()

    loaded = _get_auxiliary_pm_or_404(db, str(record.aux_pm_id))
    return AuxiliaryPMMutationResponse(
        success=True,
        message=(
            f"Auxiliary PM checksheet '{loaded.aux_pm_code}' rejected by {rejected_by_label}. "
            "Returned to Technician for revision and resubmission."
        ),
        auxiliary_pm=_serialize_auxiliary_pm(loaded),
    )


@router.post(
    "/auxiliary/{aux_pm_identifier}/approve",
    response_model=AuxiliaryPMMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.put(
    "/auxiliary/{aux_pm_identifier}/approve",
    response_model=AuxiliaryPMMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.patch(
    "/auxiliary/{aux_pm_identifier}/approve",
    response_model=AuxiliaryPMMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.post(
    "/auxiliary/{aux_pm_identifier}/close",
    response_model=AuxiliaryPMMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.put(
    "/auxiliary/{aux_pm_identifier}/close",
    response_model=AuxiliaryPMMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.patch(
    "/auxiliary/{aux_pm_identifier}/close",
    response_model=AuxiliaryPMMutationResponse,
    status_code=status.HTTP_200_OK,
)
def admin_approve_close_auxiliary_pm_checksheet(
    aux_pm_identifier: str,
    payload: Optional[AuxiliaryPMAdminApproveRequest] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_pm_stage3_admin),
) -> AuxiliaryPMMutationResponse:
    record = _get_auxiliary_pm_or_404(db, aux_pm_identifier)
    is_multi_day = str(record.frequency or "").strip().lower() in ("daily", "weekly")
    existing_perf = _deserialize_json_col(record.performed_by_initials)
    day_statuses = _extract_aux_day_statuses(existing_perf, sheet_status=None)
    target_day = (
        _resolve_requested_day_key(payload, day_statuses, "PENDING_ADMIN_APPROVAL")
        if is_multi_day
        else None
    )

    if is_multi_day and target_day is not None:
        day_st = day_statuses.get(target_day)
        can_approve_day = (
            day_st == "PENDING_ADMIN_APPROVAL"
            or (day_st is None and record.status == "PENDING_ADMIN_APPROVAL")
        )
        if not can_approve_day:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Day {target_day} of Auxiliary PM checksheet '{record.aux_pm_code}' is currently "
                    f"'{day_st or record.status}'. Stage 3 approval requires 'PENDING_ADMIN_APPROVAL'."
                ),
            )
    elif record.status != "PENDING_ADMIN_APPROVAL":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Auxiliary PM checksheet '{record.aux_pm_code}' is currently '{record.status}'. "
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

    if payload is not None:
        clean_adm_remarks, embedded_obs, embedded_revs = _strip_embedded_obs_from_admin_remarks(
            payload.admin_remarks
        )
        if payload.admin_remarks is not None:
            record.admin_remarks = clean_adm_remarks
        if "observations" in payload.model_fields_set:
            _replace_auxiliary_pm_observations(db, record, payload.observations)
            _clear_stale_embedded_aux_observations(record)
        elif embedded_obs is not None:
            _replace_auxiliary_pm_observations(db, record, embedded_obs)
        if "revisions_data" in payload.model_fields_set:
            record.revisions_data = _serialize_json_col(payload.revisions_data)
            flag_modified(record, "revisions_data")
        elif embedded_revs is not None:
            record.revisions_data = _serialize_json_col(embedded_revs)
            flag_modified(record, "revisions_data")

    # Mark ONLY the targeted approved day as CLOSED; never auto-close other pending/open days
    if is_multi_day and target_day is not None:
        day_statuses[target_day] = "CLOSED"
        _persist_aux_day_statuses(record, day_statuses)

    record.status = (
        _derive_multi_day_sheet_status(day_statuses, "CLOSED")
        if is_multi_day
        else "CLOSED"
    )
    record.updated_at = func.sysdatetime()
    _ensure_next_auxiliary_pm_cycle(db, record, current_user.user_id)
    db.commit()

    loaded = _get_auxiliary_pm_or_404(db, str(record.aux_pm_id))
    return AuxiliaryPMMutationResponse(
        success=True,
        message=f"Auxiliary PM checksheet '{loaded.aux_pm_code}' approved and closed by Admin.",
        auxiliary_pm=_serialize_auxiliary_pm(loaded),
    )


# ===========================================================================
# PART B — Quarterly / Half-Yearly / Yearly PM Check Sheets (STD/MNT/F06)
#          Tables: dbo.PMCheckSheets + dbo.PMCheckItems  |  Prefix: /api/pm
# ===========================================================================

_F06_FREQ_FILTER_MAP = {
    "m": "M",
    "monthly": "M",
    "q": "Q",
    "quarterly": "Q",
    "h": "H",
    "half-yearly": "H",
    "half yearly": "H",
    "half_yearly": "H",
    "y": "Y",
    "yearly": "Y",
}


def _seed_f06_pm_items(
    db: Session,
    checksheet: PMCheckSheet,
    frequency: str,
    target_area: Optional[str] = None,
) -> None:
    """Seed matching STD/MNT/F06 rows into dbo.PMCheckItems filtered by frequency and optional area."""
    for tpl in STD_MNT_F06_CHECKPOINTS:
        if tpl["frequency"] != frequency:
            continue
        if target_area is not None and tpl["area"] != target_area:
            continue
        db.add(
            PMCheckItem(
                pm_id=checksheet.pm_id,
                s_no=tpl["s_no"],
                area=tpl["area"],
                check_point=tpl["check_point"],
                procedure_text=tpl["procedure_text"],
                checking_method=tpl["checking_method"],
                specification=tpl["specification"],
                frequency=tpl["frequency"],
            )
        )


@router.get(
    "/checkpoints",
    response_model=PMCheckPointTemplateListResponse,
    status_code=status.HTTP_200_OK,
)
def get_pm_checkpoints(
    frequency: Optional[str] = Query(default=None, description="Optional: Q|Quarterly, H|Half-Yearly, Y|Yearly"),
    sub_machine_id: Optional[int] = Query(default=None, ge=1, description="Optional SubMachineId to filter by auxiliary area"),
    area: Optional[str] = Query(default=None, description="Optional area: IMM | MAT RECEIVER | MTC | ROBOT | HRTC"),
    db: Session = Depends(get_db),
    _: User = Depends(_require_pm_view),
) -> PMCheckPointTemplateListResponse:
    """Read-only official STD/MNT/F06 checkpoints with optional frequency, sub_machine_id, and area filters."""
    resolved_area: Optional[str] = None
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
        resolved_area = resolve_f06_area_from_sub_machine(sub_machine)
    elif area and area.strip() and area.strip().lower() != "all":
        resolved_area = normalize_f06_area(area)
        if resolved_area is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unsupported PM area '{area}'. Expected IMM, MAT RECEIVER, MTC, ROBOT, or HRTC.",
            )

    norm_freq: Optional[str] = None
    if frequency and frequency.strip() and frequency.strip().lower() != "all":
        norm_freq = _F06_FREQ_FILTER_MAP.get(frequency.strip().lower())
        if norm_freq is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unsupported frequency '{frequency}'. Expected Q (Quarterly), H (Half-Yearly), or Y (Yearly).",
            )

    rows = [
        r
        for r in STD_MNT_F06_CHECKPOINTS
        if (resolved_area is None or r["area"] == resolved_area)
        and (norm_freq is None or r["frequency"] == norm_freq)
    ]

    return PMCheckPointTemplateListResponse(
        success=True,
        doc_no="STD/MNT/F06",
        rev_no="00",
        area=resolved_area,
        frequency=norm_freq,
        sub_machine_id=sub_machine_id,
        total=len(rows),
        checkpoints=[PMCheckPointTemplateOut(**r) for r in rows],
    )


# ---------------------------------------------------------------------------
# 1. Create / Schedule PM CheckSheet (Admin & Maintenance Engineer ONLY)
# ---------------------------------------------------------------------------


@router.post(
    "",
    response_model=PMMutationResponse,
    status_code=status.HTTP_201_CREATED,
)
@router.post(
    "/",
    response_model=PMMutationResponse,
    status_code=status.HTTP_201_CREATED,
    include_in_schema=False,
)
def create_pm_checksheet(
    payload: PMCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_pm_creator_or_stage1_technician),
) -> PMMutationResponse:
    machine, sub_machine = _validate_machine_and_sub_machine(
        db,
        payload.machine_id,
        payload.sub_machine_id,
        allow_unlinked_sub_machine=True,
    )
    _validate_optional_user(db, payload.assigned_technician_id, "Assigned technician")
    _validate_optional_user(db, payload.assigned_engineer_id, "Assigned engineer")

    # Technician safety net: only allowed to initialize a missing cycle when a prior schedule already exists
    if not _is_pm_schedule_creator(db, current_user):
        parent_candidates = (
            db.query(PMCheckSheet)
            .filter(
                PMCheckSheet.machine_id == machine.MachineId,
                PMCheckSheet.sub_machine_id == (sub_machine.SubMachineId if sub_machine else None),
                PMCheckSheet.frequency == payload.frequency,
            )
            .all()
        )
        if not parent_candidates:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only Admin or Maintenance Engineer can create a new Preventive Maintenance schedule.",
            )
        target_occ_date = payload.date_of_insp or payload.start_date
        target_period = _f06_period_key(target_occ_date, payload.frequency)
        if target_period:
            for cand in parent_candidates:
                if _f06_period_key(cand.date_of_insp, cand.frequency) == target_period:
                    loaded_existing = _get_pm_or_404(db, str(cand.pm_id))
                    return PMMutationResponse(
                        success=True,
                        message=f"PM checksheet '{loaded_existing.pm_code}' already exists for {target_period}.",
                        pm=_serialize_pm(loaded_existing),
                    )

    target_area: Optional[str] = None
    if sub_machine is not None:
        target_area = resolve_f06_area_from_sub_machine(sub_machine)
    elif payload.area:
        target_area = normalize_f06_area(payload.area)
        if target_area is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unsupported PM area '{payload.area}'. Expected IMM, MAT RECEIVER, MTC, ROBOT, or HRTC.",
            )

    if payload.start_date is not None and payload.end_date is not None:
        scheduled_dates = _generate_scheduled_dates(
            payload.start_date, payload.end_date, payload.frequency
        )
    else:
        scheduled_dates = [payload.date_of_insp or payload.start_date]

    model_val = payload.model or machine.Model
    seq_by_year: dict[int, int] = {}
    created_records: list[PMCheckSheet] = []

    try:
        for occ_date in scheduled_dates:
            year_val = occ_date.year
            if year_val not in seq_by_year:
                seq_by_year[year_val] = _get_max_pm_seq_for_year(db, year_val)
            seq_by_year[year_val] += 1
            pm_code = f"PM-{year_val}-{seq_by_year[year_val]:03d}"

            # Auto-derive month_code per generated sheet (use payload.month_code only for single-record creation)
            month_code = (
                payload.month_code
                if len(scheduled_dates) == 1 and payload.month_code
                else _MONTH_CODES[occ_date.month - 1]
            )

            record = PMCheckSheet(
                pm_code=pm_code,
                doc_no=payload.doc_no,
                rev_no=payload.rev_no,
                rev_date=payload.rev_date,
                machine_id=machine.MachineId,
                sub_machine_id=sub_machine.SubMachineId if sub_machine else None,
                model=model_val,
                date_of_insp=occ_date,
                inspected_by=payload.inspected_by,
                start_time=payload.start_time,
                end_time=payload.end_time,
                frequency=payload.frequency,
                month_code=month_code,
                other_abnormalities=payload.other_abnormalities,
                nozzle_top=payload.nozzle_top,
                nozzle_bottom=payload.nozzle_bottom,
                nozzle_opr=payload.nozzle_opr,
                nozzle_nopr=payload.nozzle_nopr,
                level_rear=payload.level_rear,
                level_front=payload.level_front,
                level_left=payload.level_left,
                level_right=payload.level_right,
                volt_rs=payload.volt_rs,
                volt_st=payload.volt_st,
                volt_rt=payload.volt_rt,
                volt_re=payload.volt_re,
                volt_se=payload.volt_se,
                volt_te=payload.volt_te,
                volt_ne=payload.volt_ne,
                core_mtc_h1=payload.core_mtc_h1,
                core_mtc_h2=payload.core_mtc_h2,
                core_mtc_h3=payload.core_mtc_h3,
                core_mtc_avg=payload.core_mtc_avg,
                cavity_mtc_h1=payload.cavity_mtc_h1,
                cavity_mtc_h2=payload.cavity_mtc_h2,
                cavity_mtc_h3=payload.cavity_mtc_h3,
                cavity_mtc_avg=payload.cavity_mtc_avg,
                checked_by=payload.checked_by,
                verified_by=payload.verified_by,
                assigned_technician_id=payload.assigned_technician_id,
                assigned_engineer_id=payload.assigned_engineer_id,
                status="OPEN",
                created_by_user_id=current_user.user_id,
            )
            db.add(record)
            db.flush()
            _seed_f06_pm_items(db, record, payload.frequency, target_area=target_area)
            if payload.items:
                db.flush()
                _upsert_pm_items(db, record, payload.items)
            created_records.append(record)

        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Unable to create PM checksheet due to a database constraint ({exc.orig}).",
        )

    loaded_items = [
        _serialize_pm(_get_pm_or_404(db, str(rec.pm_id)))
        for rec in created_records
    ]
    msg = (
        f"PM checksheet '{loaded_items[0].pm_code}' created successfully."
        if len(loaded_items) == 1
        else f"Created {len(loaded_items)} PM checksheets successfully."
    )
    return PMMutationResponse(
        success=True,
        message=msg,
        pm=loaded_items[0],
        created_count=len(loaded_items),
        scheduled_dates=scheduled_dates,
        items=loaded_items,
    )


# ---------------------------------------------------------------------------
# 2. List & Get Single PM CheckSheets
# ---------------------------------------------------------------------------


@router.get(
    "",
    response_model=PMListResponse,
    status_code=status.HTTP_200_OK,
)
@router.get(
    "/",
    response_model=PMListResponse,
    status_code=status.HTTP_200_OK,
    include_in_schema=False,
)
def list_pm_checksheets(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    machine_id: Optional[int] = Query(default=None, ge=1),
    frequency: Optional[str] = Query(default=None),
    month_code: Optional[str] = Query(default=None),
    date_from: Optional[date] = Query(default=None),
    date_to: Optional[date] = Query(default=None),
    search: Optional[str] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    db: Session = Depends(get_db),
    _: User = Depends(_require_pm_view),
) -> PMListResponse:
    query = _base_pm_query(db)

    if status_filter and status_filter.strip() and status_filter.strip().lower() not in {"all", "all status"}:
        normalized = _STATUS_QUERY_ALIAS_MAP.get(
            status_filter.strip().lower(),
            status_filter.strip().upper(),
        )
        query = query.filter(PMCheckSheet.status == normalized)

    if machine_id is not None:
        query = query.filter(PMCheckSheet.machine_id == machine_id)

    if frequency and frequency.strip() and frequency.strip().lower() != "all":
        freq_map = {"monthly": "M", "quarterly": "Q", "half-yearly": "H", "yearly": "Y"}
        norm_freq = freq_map.get(frequency.strip().lower(), frequency.strip().upper())
        query = query.filter(PMCheckSheet.frequency == norm_freq)

    if month_code and month_code.strip():
        query = query.filter(PMCheckSheet.month_code == month_code.strip().upper()[:3])

    if date_from is not None:
        query = query.filter(PMCheckSheet.date_of_insp >= date_from)

    if date_to is not None:
        query = query.filter(PMCheckSheet.date_of_insp <= date_to)

    if search and search.strip():
        term = f"%{search.strip().lower()}%"
        query = query.outerjoin(PMCheckSheet.machine).filter(
            or_(
                func.lower(PMCheckSheet.pm_code).like(term),
                func.lower(PMCheckSheet.doc_no).like(term),
                func.lower(PMCheckSheet.model).like(term),
                func.lower(MachineList.MachineName).like(term),
            )
        )

    total = int(query.count())
    total_pages = math.ceil(total / page_size) if total > 0 else 1
    offset = (page - 1) * page_size

    rows = (
        query.order_by(
            PMCheckSheet.date_of_insp.desc(),
            PMCheckSheet.pm_id.desc(),
        )
        .offset(offset)
        .limit(page_size)
        .all()
    )

    return PMListResponse(
        success=True,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
        items=[_serialize_pm(r) for r in rows],
    )


@router.get(
    "/{pm_identifier}",
    response_model=PMSingleResponse,
    status_code=status.HTTP_200_OK,
)
def get_pm_checksheet(
    pm_identifier: str,
    db: Session = Depends(get_db),
    _: User = Depends(_require_pm_view),
) -> PMSingleResponse:
    record = _get_pm_or_404(db, pm_identifier)
    return PMSingleResponse(success=True, pm=_serialize_pm(record))


# ---------------------------------------------------------------------------
# 3. Edit / Delete PM Schedule (Admin & Maintenance Engineer ONLY)
# ---------------------------------------------------------------------------


@router.put(
    "/{pm_identifier}",
    response_model=PMMutationResponse,
    status_code=status.HTTP_200_OK,
)
def update_pm_schedule(
    pm_identifier: str,
    payload: PMScheduleUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(_require_pm_creator),
) -> PMMutationResponse:
    record = _get_pm_or_404(db, pm_identifier)
    if record.status == "CLOSED":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"PM checksheet '{record.pm_code}' is already closed and cannot be edited.",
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
            db,
            target_machine_id,
            target_sub_id,
            allow_unlinked_sub_machine=True,
        )
        record.machine_id = machine.MachineId
        record.sub_machine_id = sub_machine.SubMachineId if sub_machine else None

    if "assigned_technician_id" in fields_set:
        _validate_optional_user(db, payload.assigned_technician_id, "Assigned technician")
        record.assigned_technician_id = payload.assigned_technician_id

    if "assigned_engineer_id" in fields_set:
        _validate_optional_user(db, payload.assigned_engineer_id, "Assigned engineer")
        record.assigned_engineer_id = payload.assigned_engineer_id

    for attr in (
        "doc_no", "rev_no", "rev_date", "model", "date_of_insp",
        "inspected_by", "start_time", "end_time", "frequency", "month_code",
        "volt_rs", "volt_st", "volt_rt", "volt_re", "volt_se", "volt_te", "volt_ne",
        "core_mtc_h1", "core_mtc_h2", "core_mtc_h3", "core_mtc_avg",
        "cavity_mtc_h1", "cavity_mtc_h2", "cavity_mtc_h3", "cavity_mtc_avg",
    ):
        if attr in fields_set:
            val = getattr(payload, attr)
            if attr in {"doc_no", "rev_no", "date_of_insp", "frequency"} and val is None:
                continue
            setattr(record, attr, val)

    record.updated_at = func.sysdatetime()
    db.commit()

    loaded = _get_pm_or_404(db, str(record.pm_id))
    return PMMutationResponse(
        success=True,
        message=f"PM checksheet '{loaded.pm_code}' updated successfully.",
        pm=_serialize_pm(loaded),
    )


@router.delete(
    "/{pm_identifier}",
    response_model=PMDeleteResponse,
    status_code=status.HTTP_200_OK,
)
def delete_pm_schedule(
    pm_identifier: str,
    db: Session = Depends(get_db),
    _: User = Depends(_require_pm_creator),
) -> PMDeleteResponse:
    record = _get_pm_or_404(db, pm_identifier)
    deleted_id = record.pm_id
    deleted_code = record.pm_code
    db.delete(record)
    db.commit()
    return PMDeleteResponse(
        success=True,
        message=f"PM checksheet '{deleted_code}' deleted successfully.",
        deleted_pm_id=deleted_id,
        deleted_pm_code=deleted_code,
    )


# ---------------------------------------------------------------------------
# 4. Stage 1 — Technician Fills & Submits PM Items + Nozzle/Leveling Readings
#    (OPEN/DRAFT/IN_PROGRESS -> PENDING_ENGINEER_REVIEW)
# ---------------------------------------------------------------------------


def _apply_pm_fill_payload(
    db: Session, record: PMCheckSheet, payload: PMFillSubmitRequest
) -> None:
    fields_set = payload.model_fields_set
    for attr in (
        "inspected_by",
        "start_time",
        "end_time",
        "month_code",
        "other_abnormalities",
        "nozzle_top",
        "nozzle_bottom",
        "nozzle_opr",
        "nozzle_nopr",
        "level_rear",
        "level_front",
        "level_left",
        "level_right",
        "volt_rs",
        "volt_st",
        "volt_rt",
        "volt_re",
        "volt_se",
        "volt_te",
        "volt_ne",
        "core_mtc_h1",
        "core_mtc_h2",
        "core_mtc_h3",
        "core_mtc_avg",
        "cavity_mtc_h1",
        "cavity_mtc_h2",
        "cavity_mtc_h3",
        "cavity_mtc_avg",
        "checked_by",
        "technician_remarks",
    ):
        if attr in fields_set:
            setattr(record, attr, getattr(payload, attr))

    if payload.items is not None:
        _upsert_pm_items(db, record, payload.items)


@router.put(
    "/{pm_identifier}/fill",
    response_model=PMMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.patch(
    "/{pm_identifier}/fill",
    response_model=PMMutationResponse,
    status_code=status.HTTP_200_OK,
)
def fill_pm_checksheet(
    pm_identifier: str,
    payload: PMFillSubmitRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_pm_stage1_technician),
) -> PMMutationResponse:
    record = _get_pm_or_404(db, pm_identifier)
    if record.status not in _STAGE1_ALLOWED_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"PM checksheet '{record.pm_code}' is in '{record.status}' status "
                "and cannot be edited in Stage 1."
            ),
        )

    _apply_pm_fill_payload(db, record, payload)
    if payload.spare_parts_used is not None:
        _sync_pm_spare_parts_usage(
            db,
            pm_code=record.pm_code,
            machine_id=record.machine_id,
            machine_name=record.machine.MachineName if record.machine else None,
            spare_parts_used=payload.spare_parts_used,
            current_user=current_user,
            occurrence_date=record.date_of_insp,
        )
    record.submitted_by_user_id = current_user.user_id
    record.status = "IN_PROGRESS"
    record.updated_at = func.sysdatetime()
    db.commit()

    loaded = _get_pm_or_404(db, str(record.pm_id))
    return PMMutationResponse(
        success=True,
        message=f"PM checksheet '{loaded.pm_code}' progress saved by Technician.",
        pm=_serialize_pm(loaded),
    )


@router.post(
    "/{pm_identifier}/submit",
    response_model=PMMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.put(
    "/{pm_identifier}/submit",
    response_model=PMMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.patch(
    "/{pm_identifier}/submit",
    response_model=PMMutationResponse,
    status_code=status.HTTP_200_OK,
)
def submit_pm_checksheet(
    pm_identifier: str,
    payload: Optional[PMFillSubmitRequest] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_pm_stage1_technician),
) -> PMMutationResponse:
    record = _get_pm_or_404(db, pm_identifier)
    if record.status not in _STAGE1_ALLOWED_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"PM checksheet '{record.pm_code}' is currently '{record.status}'. "
                "Only OPEN, DRAFT, IN_PROGRESS, or REJECTED PM checksheets can be submitted by Technician."
            ),
        )

    if payload is not None:
        _apply_pm_fill_payload(db, record, payload)
        if payload.spare_parts_used is not None:
            _sync_pm_spare_parts_usage(
                db,
                pm_code=record.pm_code,
                machine_id=record.machine_id,
                machine_name=record.machine.MachineName if record.machine else None,
                spare_parts_used=payload.spare_parts_used,
                current_user=current_user,
                occurrence_date=record.date_of_insp,
            )

    if not record.inspected_by:
        record.inspected_by = current_user.full_name
    if not record.checked_by:
        record.checked_by = current_user.full_name

    record.submitted_by_user_id = current_user.user_id
    record.submitted_at = datetime.now().replace(microsecond=0)
    record.status = "PENDING_ENGINEER_REVIEW"
    record.updated_at = func.sysdatetime()
    db.commit()

    loaded = _get_pm_or_404(db, str(record.pm_id))
    return PMMutationResponse(
        success=True,
        message=f"PM checksheet '{loaded.pm_code}' submitted for Maintenance Engineer review.",
        pm=_serialize_pm(loaded),
    )


# ---------------------------------------------------------------------------
# 5. Stage 2 — Maintenance Engineer Reviews & Submits to Admin
#    (PENDING_ENGINEER_REVIEW -> PENDING_ADMIN_APPROVAL)
# ---------------------------------------------------------------------------


@router.post(
    "/{pm_identifier}/review",
    response_model=PMMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.put(
    "/{pm_identifier}/review",
    response_model=PMMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.patch(
    "/{pm_identifier}/review",
    response_model=PMMutationResponse,
    status_code=status.HTTP_200_OK,
)
def engineer_review_pm_checksheet(
    pm_identifier: str,
    payload: Optional[PMEngineerReviewRequest] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_pm_stage2_engineer),
) -> PMMutationResponse:
    record = _get_pm_or_404(db, pm_identifier)
    if record.status != "PENDING_ENGINEER_REVIEW":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"PM checksheet '{record.pm_code}' is currently '{record.status}'. "
                "Stage 2 review requires status 'PENDING_ENGINEER_REVIEW' (Technician must submit Stage 1 first)."
            ),
        )

    record.reviewed_by_user_id = current_user.user_id
    record.reviewed_at = datetime.now().replace(microsecond=0)
    if payload is not None:
        if payload.verified_by:
            record.verified_by = payload.verified_by
        if payload.engineer_remarks is not None:
            record.engineer_remarks = payload.engineer_remarks
    if not record.verified_by:
        record.verified_by = current_user.full_name

    record.status = "PENDING_ADMIN_APPROVAL"
    record.updated_at = func.sysdatetime()
    db.commit()

    loaded = _get_pm_or_404(db, str(record.pm_id))
    return PMMutationResponse(
        success=True,
        message=(
            f"PM checksheet '{loaded.pm_code}' reviewed by Maintenance Engineer "
            "and forwarded to Admin for approval."
        ),
        pm=_serialize_pm(loaded),
    )


# ---------------------------------------------------------------------------
# 6. Stage 3 — Admin Approves & Closes (PENDING_ADMIN_APPROVAL -> CLOSED)
# ---------------------------------------------------------------------------


@router.post(
    "/{pm_identifier}/approve",
    response_model=PMMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.put(
    "/{pm_identifier}/approve",
    response_model=PMMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.patch(
    "/{pm_identifier}/approve",
    response_model=PMMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.post(
    "/{pm_identifier}/close",
    response_model=PMMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.put(
    "/{pm_identifier}/close",
    response_model=PMMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.patch(
    "/{pm_identifier}/close",
    response_model=PMMutationResponse,
    status_code=status.HTTP_200_OK,
)
def admin_approve_close_pm_checksheet(
    pm_identifier: str,
    payload: Optional[PMAdminApproveRequest] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_pm_stage3_admin),
) -> PMMutationResponse:
    record = _get_pm_or_404(db, pm_identifier)
    if record.status != "PENDING_ADMIN_APPROVAL":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"PM checksheet '{record.pm_code}' is currently '{record.status}'. "
                "Stage 3 approval requires status 'PENDING_ADMIN_APPROVAL' "
                "(Technician Stage 1 submission and Maintenance Engineer Stage 2 review must be completed first)."
            ),
        )

    now_dt = datetime.now().replace(microsecond=0)
    record.approved_by_user_id = current_user.user_id
    record.approved_at = now_dt
    record.closed_by_user_id = current_user.user_id
    record.closed_at = now_dt
    if payload is not None:
        if payload.verified_by:
            record.verified_by = payload.verified_by
        if payload.admin_remarks is not None:
            record.admin_remarks = payload.admin_remarks
    record.status = "CLOSED"
    record.updated_at = func.sysdatetime()
    _ensure_next_f06_pm_cycle(db, record, current_user.user_id)
    db.commit()

    loaded = _get_pm_or_404(db, str(record.pm_id))
    return PMMutationResponse(
        success=True,
        message=f"PM checksheet '{loaded.pm_code}' approved and closed by Admin.",
        pm=_serialize_pm(loaded),
    )


# ---------------------------------------------------------------------------
# 7. Reject Action — Maintenance Engineer (Stage 2) or Admin (Stage 3)
#    Transitions back to REJECTED so Technician can edit & restart full flow
# ---------------------------------------------------------------------------


@router.post(
    "/{pm_identifier}/reject",
    response_model=PMMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.put(
    "/{pm_identifier}/reject",
    response_model=PMMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.patch(
    "/{pm_identifier}/reject",
    response_model=PMMutationResponse,
    status_code=status.HTTP_200_OK,
)
def reject_pm_checksheet(
    pm_identifier: str,
    payload: Optional[PMRejectRequest] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_pm_rejector),
) -> PMMutationResponse:
    record = _get_pm_or_404(db, pm_identifier)
    now_dt = datetime.now().replace(microsecond=0)
    reason = payload.rejection_reason if payload is not None else None

    if _is_admin(current_user):
        if record.status != "PENDING_ADMIN_APPROVAL":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"PM checksheet '{record.pm_code}' is currently '{record.status}'. "
                    "Admin can only reject PM checksheets in 'PENDING_ADMIN_APPROVAL' status."
                ),
            )
        final_reason = reason or "Rejected by Admin."
        record.status = "REJECTED"
        record.admin_remarks = final_reason
        # Clear prior Stage 2 review & Stage 3 approval stamps so Technician -> Engineer -> Admin restarts cleanly
        record.reviewed_by_user_id = None
        record.reviewed_at = None
        record.verified_by = None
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
                    f"PM checksheet '{record.pm_code}' is currently '{record.status}'. "
                    "Maintenance Engineer can only reject PM checksheets in 'PENDING_ENGINEER_REVIEW' status."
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
        if "CHK_PMCheckSheets_status" in err_text or "CHECK constraint" in err_text:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=(
                    "Database CHECK constraint 'CHK_PMCheckSheets_status' on dbo.PMCheckSheets "
                    "does not yet allow status 'REJECTED'. Please run the ALTER TABLE script in SSMS."
                ),
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Unable to reject PM checksheet due to a database constraint ({err_text}).",
        )

    loaded = _get_pm_or_404(db, str(record.pm_id))
    return PMMutationResponse(
        success=True,
        message=(
            f"PM checksheet '{loaded.pm_code}' rejected by {rejected_by_label}. "
            "Returned to Technician for revision and resubmission."
        ),
        pm=_serialize_pm(loaded),
    )
