from datetime import date, datetime, time
from typing import Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import require_permission
from app.models.moulds.mould_management.mould import Mould
from app.models.moulds.moulds_inventory.spare_part import (
    MouldSparePart,
    MouldSparePartTransaction,
)
from app.models.user import User
from app.schemas.moulds.moulds_inventory.spare_part import (
    MouldSparePartCreate,
    MouldSparePartDeleteResponse,
    MouldSparePartListResponse,
    MouldSparePartOut,
    MouldSparePartSingleResponse,
    MouldSparePartStockAdjustIn,
    MouldSparePartUpdate,
    MouldStockTransactionListResponse,
    MouldStockTransactionOut,
    MouldStockTransactionSingleResponse,
)

router = APIRouter(prefix="/api/moulds/spare-parts", tags=["Moulds Inventory"])

_require_view = require_permission("inventory.view_spare_parts")
_require_add = require_permission("inventory.add_spare_parts")
_require_edit = require_permission("inventory.edit_spare_parts")


def _derive_category(available_stock: int, min_stock: int) -> str:
    return "Critical" if available_stock < min_stock else "Non-Critical"


def _derive_status(available_stock: int, min_stock: int) -> str:
    if available_stock <= 0:
        return "Out of Stock"
    if available_stock < min_stock:
        return "Low Stock"
    return "In Stock"


def _generate_txn_code(now: datetime) -> str:
    return f"MTXN-{now.strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"


def _serialize_part(part: MouldSparePart) -> MouldSparePartOut:
    return MouldSparePartOut(
        part_id=part.PartId,
        part_code=f"MSP-{part.PartId:04d}",
        part_name=part.PartName,
        category=part.Category or _derive_category(part.AvailableStock, part.MinStock),
        uom=part.UOM or "Nos",
        available_stock=part.AvailableStock,
        min_stock_level=part.MinStock,
        max_stock_level=part.MaxStock,
        reorder_level=part.ReorderLevel,
        lead_time=part.LeadTime,
        storage_location=part.StorageLocation,
        remark=part.Remark,
        status=part.Status or _derive_status(part.AvailableStock, part.MinStock),
        is_active=bool(part.is_active),
        created_by=part.created_by,
        updated_by=part.updated_by,
        created_at=part.created_at,
        updated_at=part.updated_at,
    )


def _serialize_txn(txn: MouldSparePartTransaction) -> MouldStockTransactionOut:
    return MouldStockTransactionOut(
        transaction_id=txn.transaction_id,
        transaction_code=txn.transaction_code,
        part_id=txn.PartId,
        part_name=txn.part_name,
        transaction_type=txn.transaction_type,
        quantity=txn.quantity,
        previous_stock=txn.previous_stock,
        updated_stock=txn.updated_stock,
        mould_id=txn.mould_id,
        mould_name=txn.mould_name,
        mould_breakdown_id=txn.mould_breakdown_id,
        issued_to_reference=txn.issued_to_reference,
        purpose=txn.purpose,
        transaction_date=txn.transaction_date,
        updated_by_user_id=txn.updated_by_user_id,
        updated_by_name=txn.updated_by_name,
        created_at=txn.created_at,
    )


# ============================================================================
# Static sub-routes MUST be declared BEFORE /{part_id}
# ============================================================================


@router.get("/transactions", response_model=MouldStockTransactionListResponse)
def list_mould_stock_transactions(
    part_id: Optional[int] = Query(default=None, ge=1),
    mould_id: Optional[int] = Query(default=None, ge=1),
    transaction_type: Optional[str] = Query(default=None),
    from_date: Optional[date] = Query(default=None),
    to_date: Optional[date] = Query(default=None),
    search: Optional[str] = Query(default=None),
    updated_by: Optional[str] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    _: User = Depends(_require_view),
) -> MouldStockTransactionListResponse:
    query = db.query(MouldSparePartTransaction)

    if part_id is not None:
        query = query.filter(MouldSparePartTransaction.PartId == part_id)

    if mould_id is not None:
        query = query.filter(MouldSparePartTransaction.mould_id == mould_id)

    if transaction_type and transaction_type.strip():
        t_upper = transaction_type.strip().upper()
        if t_upper in {"IN", "ADD"}:
            query = query.filter(
                MouldSparePartTransaction.transaction_type.in_(["ADD", "IN", "RETURN"])
            )
        elif t_upper in {"OUT", "DEDUCT"}:
            query = query.filter(
                MouldSparePartTransaction.transaction_type.in_(["DEDUCT", "OUT"])
            )
        elif t_upper in {"ADJUST", "ADJUSTMENT"}:
            query = query.filter(
                MouldSparePartTransaction.transaction_type.in_(["ADJUSTMENT", "ADJUST"])
            )
        else:
            query = query.filter(MouldSparePartTransaction.transaction_type == t_upper)

    if from_date is not None:
        query = query.filter(
            MouldSparePartTransaction.transaction_date
            >= datetime.combine(from_date, time.min)
        )

    if to_date is not None:
        query = query.filter(
            MouldSparePartTransaction.transaction_date
            <= datetime.combine(to_date, time.max)
        )

    if updated_by and updated_by.strip():
        query = query.filter(
            MouldSparePartTransaction.updated_by_name.ilike(
                f"%{updated_by.strip()}%"
            )
        )

    if search and search.strip():
        pattern = f"%{search.strip()}%"
        query = query.filter(
            or_(
                MouldSparePartTransaction.transaction_code.ilike(pattern),
                MouldSparePartTransaction.part_name.ilike(pattern),
                MouldSparePartTransaction.mould_name.ilike(pattern),
                MouldSparePartTransaction.issued_to_reference.ilike(pattern),
                MouldSparePartTransaction.purpose.ilike(pattern),
            )
        )

    total = query.count()
    items = (
        query.order_by(
            MouldSparePartTransaction.created_at.desc(),
            MouldSparePartTransaction.transaction_date.desc(),
            MouldSparePartTransaction.transaction_id.desc(),
        )
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )

    return MouldStockTransactionListResponse(
        success=True,
        total=total,
        page=page,
        page_size=page_size,
        items=[_serialize_txn(t) for t in items],
    )


# ============================================================================
# Mould Spare Parts CRUD
# ============================================================================


@router.get("", response_model=MouldSparePartListResponse)
def list_mould_spare_parts(
    search: Optional[str] = Query(default=None),
    category: Optional[str] = Query(default=None),
    part_status: Optional[str] = Query(default=None, alias="status"),
    include_inactive: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=200, ge=1, le=500),
    db: Session = Depends(get_db),
    _: User = Depends(_require_view),
) -> MouldSparePartListResponse:
    query = db.query(MouldSparePart)

    if not include_inactive:
        query = query.filter(MouldSparePart.is_active == 1)

    if category and category.strip():
        query = query.filter(MouldSparePart.Category == category.strip())

    if part_status and part_status.strip():
        query = query.filter(MouldSparePart.Status == part_status.strip())

    if search and search.strip():
        pattern = f"%{search.strip()}%"
        query = query.filter(
            or_(
                MouldSparePart.PartName.ilike(pattern),
                MouldSparePart.StorageLocation.ilike(pattern),
                MouldSparePart.UOM.ilike(pattern),
                MouldSparePart.Remark.ilike(pattern),
            )
        )

    total = query.count()
    items = (
        query.order_by(MouldSparePart.PartId.asc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )

    return MouldSparePartListResponse(
        success=True,
        total=total,
        page=page,
        page_size=page_size,
        items=[_serialize_part(p) for p in items],
    )


@router.post(
    "",
    response_model=MouldSparePartSingleResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_mould_spare_part(
    payload: MouldSparePartCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_add),
) -> MouldSparePartSingleResponse:
    if payload.max_stock_level < payload.min_stock_level:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Max stock level must be greater than or equal to Min stock level.",
        )

    now = datetime.now()
    derived_cat = payload.category or _derive_category(
        payload.available_stock, payload.min_stock_level
    )
    derived_status = _derive_status(payload.available_stock, payload.min_stock_level)

    part = MouldSparePart(
        PartName=payload.part_name,
        Category=derived_cat,
        UOM=payload.uom or "Nos",
        AvailableStock=payload.available_stock,
        MinStock=payload.min_stock_level,
        MaxStock=payload.max_stock_level,
        ReorderLevel=payload.reorder_level,
        LeadTime=payload.lead_time,
        StorageLocation=payload.storage_location,
        Remark=payload.remark,
        Status=derived_status,
        is_active=True,
        created_by=current_user.user_id,
        updated_by=current_user.user_id,
        created_at=now,
        updated_at=now,
    )

    try:
        db.add(part)
        db.flush()

        if part.AvailableStock > 0:
            db.add(
                MouldSparePartTransaction(
                    transaction_code=_generate_txn_code(now),
                    PartId=part.PartId,
                    part_name=part.PartName,
                    transaction_type="ADD",
                    quantity=part.AvailableStock,
                    previous_stock=0,
                    updated_stock=part.AvailableStock,
                    issued_to_reference="Initial Stock",
                    purpose="Opening stock on spare part creation",
                    transaction_date=now,
                    updated_by_user_id=current_user.user_id,
                    updated_by_name=current_user.full_name or current_user.employee_code,
                    created_by=current_user.user_id,
                    updated_by=current_user.user_id,
                    created_at=now,
                    updated_at=now,
                )
            )

        db.commit()
        db.refresh(part)
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to create mould spare part: {exc}",
        ) from exc

    return MouldSparePartSingleResponse(
        success=True,
        message="Mould spare part created successfully.",
        data=_serialize_part(part),
    )


@router.get("/{part_id}", response_model=MouldSparePartSingleResponse)
def get_mould_spare_part(
    part_id: int,
    include_inactive: bool = Query(default=False),
    db: Session = Depends(get_db),
    _: User = Depends(_require_view),
) -> MouldSparePartSingleResponse:
    query = db.query(MouldSparePart).filter(MouldSparePart.PartId == part_id)
    if not include_inactive:
        query = query.filter(MouldSparePart.is_active == 1)

    part = query.first()
    if part is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Mould spare part with ID {part_id} not found.",
        )

    return MouldSparePartSingleResponse(
        success=True,
        message="Mould spare part fetched successfully.",
        data=_serialize_part(part),
    )


def _update_part_impl(
    part_id: int,
    payload: MouldSparePartUpdate,
    db: Session,
    current_user: User,
) -> MouldSparePartSingleResponse:
    part = (
        db.query(MouldSparePart)
        .filter(MouldSparePart.PartId == part_id, MouldSparePart.is_active == 1)
        .first()
    )
    if part is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Mould spare part with ID {part_id} not found.",
        )

    updates = payload.model_dump(exclude_unset=True)
    prev_stock = part.AvailableStock

    next_min = updates.get("min_stock_level", part.MinStock)
    next_max = updates.get("max_stock_level", part.MaxStock)
    if next_max < next_min:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Max stock level must be greater than or equal to Min stock level.",
        )

    if "part_name" in updates and updates["part_name"] is not None:
        part.PartName = updates["part_name"]
    if "uom" in updates:
        part.UOM = updates["uom"] or "Nos"
    if "min_stock_level" in updates and updates["min_stock_level"] is not None:
        part.MinStock = updates["min_stock_level"]
    if "max_stock_level" in updates and updates["max_stock_level"] is not None:
        part.MaxStock = updates["max_stock_level"]
    if "available_stock" in updates and updates["available_stock"] is not None:
        part.AvailableStock = updates["available_stock"]
    if "reorder_level" in updates:
        part.ReorderLevel = updates["reorder_level"]
    if "lead_time" in updates:
        part.LeadTime = updates["lead_time"]
    if "storage_location" in updates:
        part.StorageLocation = updates["storage_location"]
    if "remark" in updates:
        part.Remark = updates["remark"]

    part.Category = updates.get("category") or _derive_category(
        part.AvailableStock, part.MinStock
    )
    part.Status = _derive_status(part.AvailableStock, part.MinStock)

    now = datetime.now()
    part.updated_by = current_user.user_id
    part.updated_at = now

    try:
        if part.AvailableStock != prev_stock:
            diff = abs(part.AvailableStock - prev_stock)
            db.add(
                MouldSparePartTransaction(
                    transaction_code=_generate_txn_code(now),
                    PartId=part.PartId,
                    part_name=part.PartName,
                    transaction_type="ADJUSTMENT",
                    quantity=diff,
                    previous_stock=prev_stock,
                    updated_stock=part.AvailableStock,
                    issued_to_reference="Master Edit",
                    purpose="Stock updated during spare part edit",
                    transaction_date=now,
                    updated_by_user_id=current_user.user_id,
                    updated_by_name=current_user.full_name or current_user.employee_code,
                    created_by=current_user.user_id,
                    updated_by=current_user.user_id,
                    created_at=now,
                    updated_at=now,
                )
            )
        db.commit()
        db.refresh(part)
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to update mould spare part: {exc}",
        ) from exc

    return MouldSparePartSingleResponse(
        success=True,
        message="Mould spare part updated successfully.",
        data=_serialize_part(part),
    )


@router.put("/{part_id}", response_model=MouldSparePartSingleResponse)
def update_mould_spare_part_put(
    part_id: int,
    payload: MouldSparePartUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_edit),
) -> MouldSparePartSingleResponse:
    return _update_part_impl(part_id, payload, db, current_user)


@router.patch("/{part_id}", response_model=MouldSparePartSingleResponse)
def update_mould_spare_part_patch(
    part_id: int,
    payload: MouldSparePartUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_edit),
) -> MouldSparePartSingleResponse:
    return _update_part_impl(part_id, payload, db, current_user)


def _adjust_stock_impl(
    part_id: int,
    payload: MouldSparePartStockAdjustIn,
    db: Session,
    current_user: User,
) -> MouldStockTransactionSingleResponse:
    part = (
        db.query(MouldSparePart)
        .filter(MouldSparePart.PartId == part_id, MouldSparePart.is_active == 1)
        .first()
    )
    if part is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Mould spare part with ID {part_id} not found.",
        )

    previous_stock = part.AvailableStock
    txn_type = payload.transaction_type

    if txn_type in {"ADD", "RETURN"}:
        updated_stock = previous_stock + payload.quantity
    elif txn_type == "DEDUCT":
        if previous_stock < payload.quantity:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Insufficient stock for '{part.PartName}'. "
                    f"Available: {previous_stock}, requested: {payload.quantity}."
                ),
            )
        updated_stock = previous_stock - payload.quantity
    else:  # ADJUSTMENT sets absolute stock or adds delta; treat quantity as target stock
        updated_stock = payload.quantity

    mould_name = payload.mould_name
    if payload.mould_id is not None and not mould_name:
        mould_row = (
            db.query(Mould)
            .filter(Mould.mould_id == payload.mould_id, Mould.is_active == 1)
            .first()
        )
        if mould_row is not None:
            mould_name = f"{mould_row.part_no} — {mould_row.mould_name}"

    now = datetime.now()
    part.AvailableStock = updated_stock
    part.Category = _derive_category(updated_stock, part.MinStock)
    part.Status = _derive_status(updated_stock, part.MinStock)
    part.updated_by = current_user.user_id
    part.updated_at = now

    txn = MouldSparePartTransaction(
        transaction_code=_generate_txn_code(now),
        PartId=part.PartId,
        part_name=part.PartName,
        transaction_type=txn_type,
        quantity=payload.quantity,
        previous_stock=previous_stock,
        updated_stock=updated_stock,
        mould_id=payload.mould_id,
        mould_name=mould_name,
        mould_breakdown_id=payload.mould_breakdown_id,
        issued_to_reference=payload.issued_to_reference,
        purpose=payload.purpose,
        transaction_date=now,
        updated_by_user_id=current_user.user_id,
        updated_by_name=current_user.full_name or current_user.employee_code,
        created_by=current_user.user_id,
        updated_by=current_user.user_id,
        created_at=now,
        updated_at=now,
    )

    try:
        db.add(txn)
        db.commit()
        db.refresh(part)
        db.refresh(txn)
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to record stock transaction: {exc}",
        ) from exc

    return MouldStockTransactionSingleResponse(
        success=True,
        message=f"Stock updated ({previous_stock} → {updated_stock}).",
        data=_serialize_txn(txn),
        part=_serialize_part(part),
    )


@router.post(
    "/{part_id}/transactions",
    response_model=MouldStockTransactionSingleResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_mould_stock_transaction(
    part_id: int,
    payload: MouldSparePartStockAdjustIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_edit),
) -> MouldStockTransactionSingleResponse:
    return _adjust_stock_impl(part_id, payload, db, current_user)


@router.post(
    "/{part_id}/adjust",
    response_model=MouldStockTransactionSingleResponse,
    status_code=status.HTTP_201_CREATED,
)
def adjust_mould_spare_part_stock(
    part_id: int,
    payload: MouldSparePartStockAdjustIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_edit),
) -> MouldStockTransactionSingleResponse:
    return _adjust_stock_impl(part_id, payload, db, current_user)


@router.delete("/{part_id}", response_model=MouldSparePartDeleteResponse)
def delete_mould_spare_part(
    part_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_edit),
) -> MouldSparePartDeleteResponse:
    part = (
        db.query(MouldSparePart)
        .filter(MouldSparePart.PartId == part_id, MouldSparePart.is_active == 1)
        .first()
    )
    if part is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Mould spare part with ID {part_id} not found.",
        )

    part.is_active = False
    part.Status = "Inactive"
    part.updated_by = current_user.user_id
    part.updated_at = datetime.now()
    db.commit()

    return MouldSparePartDeleteResponse(
        success=True,
        message="Mould spare part deleted successfully.",
        part_id=part.PartId,
    )
