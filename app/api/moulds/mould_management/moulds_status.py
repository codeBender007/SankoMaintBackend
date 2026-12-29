from collections import defaultdict
from datetime import datetime
import re
from typing import Literal, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user
from app.models.moulds.mould_management.mould import Mould
from app.models.user import User
from app.schemas.moulds.mould_management.mould import (
    MouldCreate,
    MouldDeleteAllResponse,
    MouldDeleteResponse,
    MouldListResponse,
    MouldResponse,
    MouldSingleResponse,
    MouldUpdate,
    MouldUploadResponse,
    MouldUploadRowError,
)
from app.utils.mould_excel_parser import parse_mould_excel

router = APIRouter(prefix="/api/moulds", tags=["Moulds"])

MAX_UPLOAD_SIZE_BYTES = 10 * 1024 * 1024  # 10 MB


def _normalize_match_key(value: Optional[str]) -> str:
    """Normalize part_no / mould_name for comparison only: trim, collapse spaces, lowercase, strip trailing dots."""
    if not value:
        return ""
    cleaned = re.sub(r"\s+", " ", str(value).strip()).lower()
    cleaned = cleaned.rstrip(".").strip()
    return cleaned


@router.get("", response_model=MouldListResponse)
def list_moulds(
    search: Optional[str] = Query(
        default=None,
        description="Filter by part_no, mould_name, plastic_raw_material, or pm_cycle_target.",
    ),
    include_inactive: bool = Query(
        default=False,
        description="Include soft-deleted / inactive moulds when true.",
    ),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> MouldListResponse:
    query = db.query(Mould)

    if not include_inactive:
        query = query.filter(Mould.is_active == 1)

    if search and search.strip():
        pattern = f"%{search.strip()}%"
        query = query.filter(
            or_(
                Mould.part_no.ilike(pattern),
                Mould.mould_name.ilike(pattern),
                Mould.plastic_raw_material.ilike(pattern),
                Mould.pm_cycle_target.ilike(pattern),
            )
        )

    total = query.count()
    items = (
        query.order_by(Mould.mould_id.asc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )

    return MouldListResponse(
        success=True,
        total=total,
        page=page,
        page_size=page_size,
        items=[MouldResponse.model_validate(item) for item in items],
    )


@router.post("/upload-excel", response_model=MouldUploadResponse)
async def upload_moulds_excel(
    file: UploadFile = File(...),
    mode: Literal["upsert", "insert_only", "update_existing"] = Query(
        default="upsert",
        description="Import mode: upsert (default), insert_only, or update_existing.",
    ),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> MouldUploadResponse:
    filename = file.filename or ""
    file_bytes = await file.read()

    if not file_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The uploaded file is empty.",
        )

    if len(file_bytes) > MAX_UPLOAD_SIZE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="File size exceeds the 10 MB limit.",
        )

    try:
        parsed = parse_mould_excel(filename, file_bytes)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    total_rows: int = parsed["total_rows"]
    valid_rows: list[dict] = parsed["rows"]
    errors: list[MouldUploadRowError] = [
        MouldUploadRowError(**err) for err in parsed["errors"]
    ]

    created_count = 0
    updated_count = 0
    skipped_count = len(errors) + int(parsed.get("skipped_header_rows", 0))
    affected_by_id: dict[int, Mould] = {}
    now = datetime.now()

    try:
        # Load existing moulds deterministically (active first, then mould_id ASC)
        # grouped by composite normalized key (norm_part_no, norm_mould_name)
        all_existing = (
            db.query(Mould)
            .order_by(Mould.is_active.desc(), Mould.mould_id.asc())
            .all()
        )
        existing_by_key: dict[tuple[str, str], list[Mould]] = defaultdict(list)
        for existing_row in all_existing:
            comp_key = (
                _normalize_match_key(existing_row.part_no),
                _normalize_match_key(existing_row.mould_name),
            )
            existing_by_key[comp_key].append(existing_row)

        occurrence_counter: dict[tuple[str, str], int] = defaultdict(int)

        for row in valid_rows:
            part_no: str = row["part_no"]
            mould_name: str = row["mould_name"]
            pm_cycle_target: Optional[str] = row["pm_cycle_target"]
            plastic_raw_material: Optional[str] = row["plastic_raw_material"]
            row_num: int = row["row"]

            comp_key = (
                _normalize_match_key(part_no),
                _normalize_match_key(mould_name),
            )
            occ_idx = occurrence_counter[comp_key]
            occurrence_counter[comp_key] += 1

            bucket = existing_by_key[comp_key]
            existing = bucket[occ_idx] if occ_idx < len(bucket) else None

            if existing is not None:
                if mode == "insert_only":
                    skipped_count += 1
                    errors.append(
                        MouldUploadRowError(
                            row=row_num,
                            part_no=part_no,
                            reason=f"Skipped existing mould '{part_no} — {mould_name}' (mode=insert_only).",
                        )
                    )
                    continue

                if not bool(existing.is_active):
                    existing.is_active = True

                existing.part_no = part_no
                existing.mould_name = mould_name
                existing.pm_cycle_target = pm_cycle_target
                existing.plastic_raw_material = plastic_raw_material
                existing.updated_by = current_user.user_id
                existing.updated_at = now
                db.flush()

                updated_count += 1
                affected_by_id[existing.mould_id] = existing
            else:
                if mode == "update_existing":
                    skipped_count += 1
                    errors.append(
                        MouldUploadRowError(
                            row=row_num,
                            part_no=part_no,
                            reason=f"Mould '{part_no} — {mould_name}' does not exist (mode=update_existing).",
                        )
                    )
                    continue

                new_mould = Mould(
                    part_no=part_no,
                    mould_name=mould_name,
                    pm_cycle_target=pm_cycle_target,
                    plastic_raw_material=plastic_raw_material,
                    is_active=True,
                    created_by=current_user.user_id,
                    updated_by=current_user.user_id,
                    created_at=now,
                    updated_at=now,
                )
                db.add(new_mould)
                db.flush()

                bucket.append(new_mould)
                created_count += 1
                affected_by_id[new_mould.mould_id] = new_mould

        db.commit()
        for mould_obj in affected_by_id.values():
            db.refresh(mould_obj)
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to import moulds from Excel: {exc}",
        ) from exc

    affected_items = [
        MouldResponse.model_validate(m)
        for m in sorted(affected_by_id.values(), key=lambda x: x.mould_id)
    ]

    return MouldUploadResponse(
        success=True,
        message=(
            f"Processed {total_rows} row(s): {created_count} created, "
            f"{updated_count} updated, {skipped_count} skipped."
        ),
        mode=mode,
        total_rows=total_rows,
        created_count=created_count,
        updated_count=updated_count,
        skipped_count=skipped_count,
        errors=errors,
        items=affected_items,
    )


@router.delete("/all", response_model=MouldDeleteAllResponse)
def delete_all_moulds(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> MouldDeleteAllResponse:
    now = datetime.now()
    try:
        deleted_count = (
            db.query(Mould)
            .filter(Mould.is_active == 1)
            .update(
                {
                    Mould.is_active: False,
                    Mould.updated_by: current_user.user_id,
                    Mould.updated_at: now,
                },
                synchronize_session=False,
            )
        )
        db.commit()
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to delete all moulds: {exc}",
        ) from exc

    return MouldDeleteAllResponse(
        success=True,
        deleted_count=deleted_count,
        message=(
            f"Deleted {deleted_count} mould(s) successfully."
            if deleted_count > 0
            else "No active moulds to delete."
        ),
    )


@router.get("/{mould_id}", response_model=MouldSingleResponse)
def get_mould(
    mould_id: int,
    include_inactive: bool = Query(default=False),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> MouldSingleResponse:
    query = db.query(Mould).filter(Mould.mould_id == mould_id)
    if not include_inactive:
        query = query.filter(Mould.is_active == 1)

    mould = query.first()
    if mould is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Mould with ID {mould_id} not found.",
        )

    return MouldSingleResponse(
        success=True,
        message="Mould fetched successfully.",
        data=MouldResponse.model_validate(mould),
    )


@router.post(
    "",
    response_model=MouldSingleResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_mould(
    payload: MouldCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> MouldSingleResponse:
    existing = (
        db.query(Mould)
        .filter(func.lower(Mould.part_no) == payload.part_no.lower())
        .first()
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"A mould with Part No '{payload.part_no}' already exists.",
        )

    now = datetime.now()
    mould = Mould(
        part_no=payload.part_no,
        mould_name=payload.mould_name,
        pm_cycle_target=payload.pm_cycle_target,
        plastic_raw_material=payload.plastic_raw_material,
        is_active=True,
        created_by=current_user.user_id,
        updated_by=current_user.user_id,
        created_at=now,
        updated_at=now,
    )
    db.add(mould)
    db.commit()
    db.refresh(mould)

    return MouldSingleResponse(
        success=True,
        message="Mould created successfully.",
        data=MouldResponse.model_validate(mould),
    )


def _update_mould_impl(
    mould_id: int,
    payload: MouldUpdate,
    db: Session,
    current_user: User,
) -> MouldSingleResponse:
    mould = db.query(Mould).filter(Mould.mould_id == mould_id).first()
    if mould is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Mould with ID {mould_id} not found.",
        )

    updates = payload.model_dump(exclude_unset=True)

    if "part_no" in updates and updates["part_no"] is not None:
        conflict = (
            db.query(Mould)
            .filter(
                func.lower(Mould.part_no) == updates["part_no"].lower(),
                Mould.mould_id != mould_id,
            )
            .first()
        )
        if conflict is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"A mould with Part No '{updates['part_no']}' already exists.",
            )

    for field_name, value in updates.items():
        setattr(mould, field_name, value)

    mould.updated_by = current_user.user_id
    mould.updated_at = datetime.now()

    db.commit()
    db.refresh(mould)

    return MouldSingleResponse(
        success=True,
        message="Mould updated successfully.",
        data=MouldResponse.model_validate(mould),
    )


@router.put("/{mould_id}", response_model=MouldSingleResponse)
def update_mould_put(
    mould_id: int,
    payload: MouldUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> MouldSingleResponse:
    return _update_mould_impl(mould_id, payload, db, current_user)


@router.patch("/{mould_id}", response_model=MouldSingleResponse)
def update_mould_patch(
    mould_id: int,
    payload: MouldUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> MouldSingleResponse:
    return _update_mould_impl(mould_id, payload, db, current_user)


@router.delete("/{mould_id}", response_model=MouldDeleteResponse)
def delete_mould(
    mould_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> MouldDeleteResponse:
    mould = (
        db.query(Mould)
        .filter(Mould.mould_id == mould_id, Mould.is_active == 1)
        .first()
    )
    if mould is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Mould with ID {mould_id} not found.",
        )

    mould.is_active = False
    mould.updated_by = current_user.user_id
    mould.updated_at = datetime.now()
    db.commit()

    return MouldDeleteResponse(
        success=True,
        message="Mould deleted successfully.",
        mould_id=mould.mould_id,
    )

