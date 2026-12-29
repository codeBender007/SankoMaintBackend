from datetime import datetime
import math
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import require_permission
from app.models.machine.spare_part import SparePart, SparePartTransaction
from app.models.user import User
from app.schemas.machine.spare_part import (
    SparePartCreate,
    SparePartDeleteResponse,
    SparePartListResponse,
    SparePartMutationResponse,
    SparePartOut,
    SparePartSingleResponse,
    SparePartTransactionListResponse,
    SparePartTransactionOut,
    SparePartUpdate,
    compute_spare_part_status,
    normalize_spare_part_status,
    normalize_transaction_type,
)
from app.utils.spare_part_transactions import build_spare_part_transaction

router = APIRouter(prefix="/api/spare-parts", tags=["Inventory - Spare Parts"])

_require_view_spare_parts = require_permission("inventory.view_spare_parts")
_require_add_spare_parts = require_permission("inventory.add_spare_parts")
_require_edit_spare_parts = require_permission("inventory.edit_spare_parts")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


_DATE_ONLY_FORMATS = (
    "%Y-%m-%d",
    "%d.%m.%Y",
    "%d-%m-%Y",
    "%d/%m/%Y",
)


def _parse_date_range_bound(raw: Optional[str], *, is_end: bool, param_name: str) -> Optional[datetime]:
    """
    Parse a date-range filter bound accepting either YYYY-MM-DD (inclusive start
    00:00:00 or end 23:59:59) or an ISO datetime string.
    """
    if raw is None:
        return None
    cleaned = str(raw).strip()
    if not cleaned:
        return None

    for fmt in _DATE_ONLY_FORMATS:
        try:
            d = datetime.strptime(cleaned, fmt).date()
            return datetime(
                d.year,
                d.month,
                d.day,
                23 if is_end else 0,
                59 if is_end else 0,
                59 if is_end else 0,
            )
        except ValueError:
            continue

    try:
        iso_candidate = cleaned[:-1] + "+00:00" if cleaned.endswith("Z") else cleaned
        parsed = datetime.fromisoformat(iso_candidate)
        return parsed.replace(tzinfo=None)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"Invalid {param_name} format: '{raw}'. "
                "Expected YYYY-MM-DD or ISO datetime (YYYY-MM-DDTHH:MM:SS)."
            ),
        )


def _serialize_spare_part(item: SparePart) -> SparePartOut:
    return SparePartOut(
        PartId=item.PartId,
        PartName=item.PartName,
        Category=item.Category,
        UOM=item.UOM,
        AvailableStock=item.AvailableStock,
        MinStock=item.MinStock,
        MaxStock=item.MaxStock,
        ReorderLevel=item.ReorderLevel,
        LeadTime=item.LeadTime,
        StorageLocation=item.StorageLocation,
        Remark=item.Remark,
        Status=item.Status,
        CreatedAt=item.CreatedAt,
        UpdatedAt=item.UpdatedAt,
        partId=item.PartId,
        partName=item.PartName,
        category=item.Category,
        uom=item.UOM,
        availableStock=item.AvailableStock,
        minStockLevel=item.MinStock,
        maxStockLevel=item.MaxStock,
        reorderLevel=item.ReorderLevel,
        reorder_level=item.ReorderLevel,
        leadTime=item.LeadTime,
        lead_time=item.LeadTime,
        storageLocation=item.StorageLocation,
        storage_location=item.StorageLocation,
        remark=item.Remark,
        status=item.Status,
    )


def _serialize_transaction(txn: SparePartTransaction) -> SparePartTransactionOut:
    display_type = (
        "Stock In" if txn.transaction_type in {"ADD", "RETURN"} else "Stock Out"
    )
    date_label = (
        txn.transaction_date.strftime("%Y-%m-%d %H:%M")
        if txn.transaction_date is not None
        else ""
    )
    return SparePartTransactionOut(
        transaction_id=txn.transaction_id,
        transaction_code=txn.transaction_code,
        PartId=txn.PartId,
        part_name=txn.part_name,
        transaction_type=txn.transaction_type,
        quantity=txn.quantity,
        previous_stock=txn.previous_stock,
        updated_stock=txn.updated_stock,
        machine_id=txn.machine_id,
        machine_name=txn.machine_name,
        breakdown_id=txn.breakdown_id,
        issued_to_reference=txn.issued_to_reference,
        purpose=txn.purpose,
        transaction_date=txn.transaction_date,
        updated_by_user_id=txn.updated_by_user_id,
        updated_by_name=txn.updated_by_name,
        created_at=txn.created_at,
        transactionId=txn.transaction_code,
        partId=txn.PartId,
        partName=txn.part_name,
        transactionType=display_type,
        previousStock=txn.previous_stock,
        updatedStock=txn.updated_stock,
        machine=txn.machine_name or "—",
        party=txn.issued_to_reference or txn.updated_by_name or "—",
        transactionDate=date_label,
        updatedBy=txn.updated_by_name or "—",
    )


def _get_spare_part_or_404(db: Session, part_id: int) -> SparePart:
    record = db.query(SparePart).filter(SparePart.PartId == part_id).first()
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Spare part with PartId {part_id} not found.",
        )
    return record


# ---------------------------------------------------------------------------
# 1. POST /api/spare-parts — Add Spare Part (+ Initial Stock Transaction Log)
# ---------------------------------------------------------------------------


@router.post(
    "",
    response_model=SparePartMutationResponse,
    status_code=status.HTTP_201_CREATED,
)
@router.post(
    "/",
    response_model=SparePartMutationResponse,
    status_code=status.HTTP_201_CREATED,
    include_in_schema=False,
)
def create_spare_part(
    payload: SparePartCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_add_spare_parts),
) -> SparePartMutationResponse:
    resolved_status = compute_spare_part_status(
        payload.AvailableStock, payload.MinStock
    )

    part = SparePart(
        PartName=payload.PartName,
        Category=payload.Category,
        UOM=payload.UOM,
        AvailableStock=payload.AvailableStock,
        MinStock=payload.MinStock,
        MaxStock=payload.MaxStock,
        ReorderLevel=payload.ReorderLevel,
        LeadTime=payload.LeadTime,
        StorageLocation=payload.StorageLocation,
        Remark=payload.Remark,
        Status=resolved_status,
    )

    try:
        db.add(part)
        db.flush()  # Populate PartId inside the active transaction

        if part.AvailableStock > 0:
            build_spare_part_transaction(
                db,
                part_id=part.PartId,
                part_name=part.PartName,
                transaction_type="ADD",
                quantity=part.AvailableStock,
                previous_stock=0,
                updated_stock=part.AvailableStock,
                issued_to_reference=current_user.full_name,
                purpose="Initial Stock",
                updated_by_user_id=current_user.user_id,
                updated_by_name=current_user.full_name,
            )

        db.commit()
        db.refresh(part)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unable to create spare part due to a constraint violation ({exc.orig}).",
        )

    return SparePartMutationResponse(
        success=True,
        message=f"Spare part '{part.PartName}' added successfully.",
        spare_part=_serialize_spare_part(part),
    )


# ---------------------------------------------------------------------------
# 2. GET /api/spare-parts — Get All Spare Parts (Paginated + Filters)
# ---------------------------------------------------------------------------


@router.get(
    "",
    response_model=SparePartListResponse,
    status_code=status.HTTP_200_OK,
)
@router.get(
    "/",
    response_model=SparePartListResponse,
    status_code=status.HTTP_200_OK,
    include_in_schema=False,
)
def list_spare_parts(
    search: Optional[str] = Query(default=None),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    db: Session = Depends(get_db),
    _: User = Depends(_require_view_spare_parts),
) -> SparePartListResponse:
    query = db.query(SparePart)

    if search and search.strip():
        cleaned = search.strip()
        pattern = f"%{cleaned.lower()}%"
        if cleaned.isdigit():
            query = query.filter(
                or_(
                    SparePart.PartId == int(cleaned),
                    func.lower(SparePart.PartName).like(pattern),
                    func.lower(SparePart.Category).like(pattern),
                    func.lower(SparePart.StorageLocation).like(pattern),
                )
            )
        else:
            query = query.filter(
                or_(
                    func.lower(SparePart.PartName).like(pattern),
                    func.lower(SparePart.Category).like(pattern),
                    func.lower(SparePart.StorageLocation).like(pattern),
                )
            )

    if (
        status_filter
        and status_filter.strip()
        and status_filter.strip().lower() not in {"all", "all status"}
    ):
        try:
            canonical_status = normalize_spare_part_status(status_filter)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=str(exc),
            )
        if canonical_status is not None:
            query = query.filter(SparePart.Status == canonical_status)

    total = int(query.count())
    total_pages = math.ceil(total / page_size) if total > 0 else 1
    offset = (page - 1) * page_size

    rows = (
        query.order_by(SparePart.PartId.desc())
        .offset(offset)
        .limit(page_size)
        .all()
    )

    return SparePartListResponse(
        success=True,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
        items=[_serialize_spare_part(r) for r in rows],
    )


# ---------------------------------------------------------------------------
# 3. GET /api/spare-parts/transactions — Stock Transaction History
#    (Declared BEFORE /{part_id} so 'transactions' is matched as a static route)
# ---------------------------------------------------------------------------


@router.get(
    "/transactions",
    response_model=SparePartTransactionListResponse,
    status_code=status.HTTP_200_OK,
)
def list_spare_part_transactions(
    search: Optional[str] = Query(default=None),
    transaction_type: Optional[str] = Query(default=None),
    part_id: Optional[int] = Query(default=None, ge=1),
    start_date: Optional[str] = Query(default=None),
    from_date: Optional[str] = Query(default=None),
    date_from: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
    to_date: Optional[str] = Query(default=None),
    date_to: Optional[str] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    db: Session = Depends(get_db),
    _: User = Depends(_require_view_spare_parts),
) -> SparePartTransactionListResponse:
    query = db.query(SparePartTransaction)

    if part_id is not None:
        query = query.filter(SparePartTransaction.PartId == part_id)

    raw_start = next(
        (v for v in (start_date, from_date, date_from) if v is not None and str(v).strip()),
        None,
    )
    raw_end = next(
        (v for v in (end_date, to_date, date_to) if v is not None and str(v).strip()),
        None,
    )
    start_dt = _parse_date_range_bound(raw_start, is_end=False, param_name="start_date")
    end_dt = _parse_date_range_bound(raw_end, is_end=True, param_name="end_date")
    if start_dt is not None and end_dt is not None and start_dt > end_dt:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="start_date cannot be after end_date.",
        )
    if start_dt is not None:
        query = query.filter(SparePartTransaction.transaction_date >= start_dt)
    if end_dt is not None:
        query = query.filter(SparePartTransaction.transaction_date <= end_dt)

    if (
        transaction_type
        and transaction_type.strip()
        and transaction_type.strip().lower() not in {"all", "all types"}
    ):
        try:
            canonical_type = normalize_transaction_type(transaction_type)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=str(exc),
            )
        if canonical_type is not None:
            query = query.filter(
                SparePartTransaction.transaction_type == canonical_type
            )

    if search and search.strip():
        pattern = f"%{search.strip().lower()}%"
        query = query.filter(
            or_(
                func.lower(SparePartTransaction.transaction_code).like(pattern),
                func.lower(SparePartTransaction.part_name).like(pattern),
                func.lower(SparePartTransaction.machine_name).like(pattern),
                func.lower(SparePartTransaction.issued_to_reference).like(pattern),
                func.lower(SparePartTransaction.purpose).like(pattern),
                func.lower(SparePartTransaction.updated_by_name).like(pattern),
            )
        )

    total = int(query.count())
    total_pages = math.ceil(total / page_size) if total > 0 else 1
    offset = (page - 1) * page_size

    rows = (
        query.order_by(
            SparePartTransaction.created_at.desc(),
            SparePartTransaction.transaction_date.desc(),
            SparePartTransaction.transaction_id.desc(),
        )
        .offset(offset)
        .limit(page_size)
        .all()
    )

    return SparePartTransactionListResponse(
        success=True,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
        items=[_serialize_transaction(r) for r in rows],
    )


# ---------------------------------------------------------------------------
# 4. GET /api/spare-parts/{part_id} — Get Single Spare Part
# ---------------------------------------------------------------------------


@router.get(
    "/{part_id}",
    response_model=SparePartSingleResponse,
    status_code=status.HTTP_200_OK,
)
def get_spare_part(
    part_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(_require_view_spare_parts),
) -> SparePartSingleResponse:
    part = _get_spare_part_or_404(db, part_id)
    return SparePartSingleResponse(
        success=True,
        spare_part=_serialize_spare_part(part),
    )


# ---------------------------------------------------------------------------
# 5. PUT / PATCH /api/spare-parts/{part_id} — Edit Spare Part (+ Stock Log)
# ---------------------------------------------------------------------------


@router.put(
    "/{part_id}",
    response_model=SparePartMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.patch(
    "/{part_id}",
    response_model=SparePartMutationResponse,
    status_code=status.HTTP_200_OK,
)
def update_spare_part(
    part_id: int,
    payload: SparePartUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_edit_spare_parts),
) -> SparePartMutationResponse:
    part = _get_spare_part_or_404(db, part_id)
    fields_set = payload.model_fields_set

    previous_stock = part.AvailableStock
    eff_available = (
        payload.AvailableStock
        if "AvailableStock" in fields_set and payload.AvailableStock is not None
        else part.AvailableStock
    )
    eff_min = (
        payload.MinStock
        if "MinStock" in fields_set and payload.MinStock is not None
        else part.MinStock
    )
    eff_max = (
        payload.MaxStock
        if "MaxStock" in fields_set and payload.MaxStock is not None
        else part.MaxStock
    )

    if eff_max < eff_min:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"MaxStock ({eff_max}) must be greater than or equal to "
                f"MinStock ({eff_min})."
            ),
        )

    if "PartName" in fields_set and payload.PartName is not None:
        part.PartName = payload.PartName

    for optional_attr in (
        "Category",
        "UOM",
        "ReorderLevel",
        "LeadTime",
        "StorageLocation",
        "Remark",
    ):
        if optional_attr in fields_set:
            setattr(part, optional_attr, getattr(payload, optional_attr))

    part.AvailableStock = eff_available
    part.MinStock = eff_min
    part.MaxStock = eff_max
    part.Status = compute_spare_part_status(eff_available, eff_min)
    part.UpdatedAt = func.sysdatetime()

    try:
        if eff_available != previous_stock:
            delta = eff_available - previous_stock
            txn_type = "ADD" if delta > 0 else "DEDUCT"
            build_spare_part_transaction(
                db,
                part_id=part.PartId,
                part_name=part.PartName,
                transaction_type=txn_type,
                quantity=abs(delta),
                previous_stock=previous_stock,
                updated_stock=eff_available,
                issued_to_reference=current_user.full_name,
                purpose="Stock Addition" if txn_type == "ADD" else "Stock Deduction",
                updated_by_user_id=current_user.user_id,
                updated_by_name=current_user.full_name,
            )

        db.commit()
        db.refresh(part)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unable to update spare part due to a constraint violation ({exc.orig}).",
        )

    return SparePartMutationResponse(
        success=True,
        message=f"Spare part '{part.PartName}' updated successfully.",
        spare_part=_serialize_spare_part(part),
    )


# ---------------------------------------------------------------------------
# 6. DELETE /api/spare-parts/{part_id} — Delete Spare Part
# ---------------------------------------------------------------------------


@router.delete(
    "/{part_id}",
    response_model=SparePartDeleteResponse,
    status_code=status.HTTP_200_OK,
)
def delete_spare_part(
    part_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(_require_edit_spare_parts),
) -> SparePartDeleteResponse:
    part = _get_spare_part_or_404(db, part_id)
    part_name = part.PartName

    try:
        db.delete(part)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot delete spare part '{part_name}' because it is referenced by other records ({exc.orig}).",
        )

    return SparePartDeleteResponse(
        success=True,
        message=f"Spare part '{part_name}' (PartId {part_id}) deleted successfully.",
        deletedPartId=part_id,
    )
