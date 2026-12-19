import math
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import require_permission
from app.models.spare_part import SparePart
from app.models.user import User
from app.schemas.spare_part import (
    SparePartCreate,
    SparePartDeleteResponse,
    SparePartListResponse,
    SparePartMutationResponse,
    SparePartOut,
    SparePartSingleResponse,
    SparePartUpdate,
    compute_spare_part_status,
    normalize_spare_part_status,
)

router = APIRouter(prefix="/api/spare-parts", tags=["Inventory - Spare Parts"])

_require_view_spare_parts = require_permission("inventory.view_spare_parts")
_require_add_spare_parts = require_permission("inventory.add_spare_parts")
_require_edit_spare_parts = require_permission("inventory.edit_spare_parts")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _serialize_spare_part(item: SparePart) -> SparePartOut:
    return SparePartOut(
        PartId=item.PartId,
        PartName=item.PartName,
        AvailableStock=item.AvailableStock,
        MinStock=item.MinStock,
        MaxStock=item.MaxStock,
        Status=item.Status,
        CreatedAt=item.CreatedAt,
        UpdatedAt=item.UpdatedAt,
        partId=item.PartId,
        partName=item.PartName,
        availableStock=item.AvailableStock,
        minStockLevel=item.MinStock,
        maxStockLevel=item.MaxStock,
        status=item.Status,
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
# 1. POST /api/spare-parts — Add Spare Part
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
    _: User = Depends(_require_add_spare_parts),
) -> SparePartMutationResponse:
    resolved_status = (
        payload.Status
        if payload.Status is not None
        else compute_spare_part_status(payload.AvailableStock, payload.MinStock)
    )

    part = SparePart(
        PartName=payload.PartName,
        AvailableStock=payload.AvailableStock,
        MinStock=payload.MinStock,
        MaxStock=payload.MaxStock,
        Status=resolved_status,
    )

    try:
        db.add(part)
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
                )
            )
        else:
            query = query.filter(func.lower(SparePart.PartName).like(pattern))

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
# 3. GET /api/spare-parts/{part_id} — Get Single Spare Part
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
# 4. PUT / PATCH /api/spare-parts/{part_id} — Edit Spare Part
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
    _: User = Depends(_require_edit_spare_parts),
) -> SparePartMutationResponse:
    part = _get_spare_part_or_404(db, part_id)
    fields_set = payload.model_fields_set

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

    stock_changed = (
        ("AvailableStock" in fields_set and payload.AvailableStock is not None)
        or ("MinStock" in fields_set and payload.MinStock is not None)
        or ("MaxStock" in fields_set and payload.MaxStock is not None)
    )
    part.AvailableStock = eff_available
    part.MinStock = eff_min
    part.MaxStock = eff_max

    if "Status" in fields_set and payload.Status is not None:
        part.Status = payload.Status
    elif stock_changed and part.Status not in {"Active", "Inactive"}:
        part.Status = compute_spare_part_status(eff_available, eff_min)

    part.UpdatedAt = func.sysdatetime()

    try:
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
# 5. DELETE /api/spare-parts/{part_id} — Delete Spare Part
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
