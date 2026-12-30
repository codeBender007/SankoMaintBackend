from datetime import datetime
import re
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy import func, or_
from sqlalchemy.orm import Session, joinedload, selectinload

from app.core.database import get_db
from app.core.security import require_permission
from app.models.moulds.mould_management.breakdown import MouldBreakdown
from app.models.moulds.mould_management.mould import Mould
from app.models.moulds.mould_management.rca import (
    MouldRCA,
    MouldRCACapaAction,
    MouldRCADocumentCheck,
    MouldRCAImmediateAction,
    MouldRCARevision,
    MouldRCAWhyAnalysis,
)
from app.models.user import User
from app.schemas.moulds.mould_management.rca import (
    MouldRCAApproveIn,
    MouldRCACapaActionOut,
    MouldRCACreate,
    MouldRCADeleteResponse,
    MouldRCADocumentCheckOut,
    MouldRCAImmediateActionOut,
    MouldRCAListResponse,
    MouldRCAOut,
    MouldRCARejectIn,
    MouldRCARevisionOut,
    MouldRCASingleResponse,
    MouldRCASubmitIn,
    MouldRCAUpdate,
    MouldRCAVerifyIn,
    MouldRCAWhyAnalysisOut,
)
from app.utils.cloudinary_service import (
    CloudinaryConfigurationError,
    CloudinaryUploadError,
    upload_rca_image,
)

router = APIRouter(prefix="/api/moulds/rca", tags=["Moulds RCA"])

# Moulds-only Minor/Major threshold (Maintenance remains 30 minutes and untouched)
_MOULD_RCA_THRESHOLD_MINUTES = 45
_MOULD_RCA_CLOUDINARY_FOLDER = "sanko_moulds_rca"
_MAX_IMAGE_BYTES = 10 * 1024 * 1024
_SHORT_MRCA_RE = re.compile(r"^MRCA-(\d+)$", re.IGNORECASE)

_require_view = require_permission("breakdowns.view")
_require_submit_rca = require_permission("breakdowns.submit_rca")
_require_close = require_permission("breakdowns.close")


def _is_admin(user: User) -> bool:
    role_name = ""
    if getattr(user, "role", None) is not None:
        role_name = str(
            getattr(user.role, "role_name", "") or getattr(user.role, "name", "")
        )
    return role_name.strip().lower() == "admin"


def _user_display_name(user: User) -> str:
    return (
        str(getattr(user, "full_name", "") or "").strip()
        or str(getattr(user, "employee_code", "") or "").strip()
        or f"User #{user.user_id}"
    )


def _generate_rca_code(db: Session) -> str:
    existing_codes = {
        str(row[0]).strip().upper()
        for row in db.query(MouldRCA.rca_code).all()
        if row[0]
    }
    max_seq = 0
    for code in existing_codes:
        match = _SHORT_MRCA_RE.match(code)
        if match:
            max_seq = max(max_seq, int(match.group(1)))
    next_seq = max_seq + 1
    candidate = f"MRCA-{next_seq:03d}"
    while candidate.upper() in existing_codes:
        next_seq += 1
        candidate = f"MRCA-{next_seq:03d}"
    return candidate


def _base_rca_query(db: Session, *, include_inactive: bool = False):
    query = db.query(MouldRCA).options(
        joinedload(MouldRCA.breakdown),
        joinedload(MouldRCA.mould),
        selectinload(MouldRCA.immediate_actions),
        selectinload(MouldRCA.why_analysis),
        selectinload(MouldRCA.capa_actions),
        selectinload(MouldRCA.document_checks),
        selectinload(MouldRCA.revisions),
    )
    if not include_inactive:
        query = query.filter(MouldRCA.is_active == 1)
    return query


def _load_rca_by_identifier(
    db: Session,
    identifier: str,
    *,
    include_inactive: bool = False,
) -> Optional[MouldRCA]:
    query = _base_rca_query(db, include_inactive=include_inactive)
    cleaned = str(identifier).strip()
    if cleaned.isdigit():
        return query.filter(MouldRCA.mould_rca_id == int(cleaned)).first()
    return query.filter(func.lower(MouldRCA.rca_code) == cleaned.lower()).first()


def _serialize_rca(item: MouldRCA) -> MouldRCAOut:
    doc_checks_out = [
        MouldRCADocumentCheckOut.model_validate(d)
        for d in sorted(item.document_checks or [], key=lambda x: x.doc_check_id)
    ]
    return MouldRCAOut(
        mould_rca_id=item.mould_rca_id,
        rca_code=item.rca_code,
        mould_breakdown_id=item.mould_breakdown_id,
        breakdown_code=item.breakdown.breakdown_code if item.breakdown else None,
        mould_id=item.mould_id,
        part_no=item.mould.part_no if item.mould else None,
        mould_name=item.mould.mould_name if item.mould else None,
        doc_no=item.doc_no,
        rev_no=item.rev_no,
        rev_date=item.rev_date,
        problem_description=item.problem_description,
        root_cause=item.root_cause,
        date_of_occurrence=item.date_of_occurrence,
        found_at=item.found_at,
        found_at_other=item.found_at_other,
        team_members=item.team_members,
        problem_image_url=item.problem_image_url,
        problem_image_public_id=item.problem_image_public_id,
        public_id=item.problem_image_public_id,
        effectiveness_month_1=item.effectiveness_month_1,
        effectiveness_month_2=item.effectiveness_month_2,
        effectiveness_month_3=item.effectiveness_month_3,
        horizontal_deployment=item.horizontal_deployment,
        status=item.status,
        prepared_by_user_id=item.prepared_by_user_id,
        prepared_by_name=item.prepared_by_name,
        prepared_at=item.prepared_at,
        verified_by_user_id=item.verified_by_user_id,
        verified_by_name=item.verified_by_name,
        verified_at=item.verified_at,
        approved_by_user_id=item.approved_by_user_id,
        approved_by_name=item.approved_by_name,
        approved_at=item.approved_at,
        closed_by_user_id=item.closed_by_user_id,
        closed_at=item.closed_at,
        rejection_reason=item.rejection_reason,
        admin_remarks=item.admin_remarks,
        is_active=bool(item.is_active),
        created_at=item.created_at,
        updated_at=item.updated_at,
        immediate_actions=[
            MouldRCAImmediateActionOut.model_validate(a)
            for a in sorted(item.immediate_actions or [], key=lambda x: x.s_no)
        ],
        why_analysis=[
            MouldRCAWhyAnalysisOut.model_validate(w)
            for w in sorted(
                item.why_analysis or [],
                key=lambda x: (x.analysis_type, x.why_level),
            )
        ],
        capa_actions=[
            MouldRCACapaActionOut.model_validate(c)
            for c in sorted(item.capa_actions or [], key=lambda x: x.s_no)
        ],
        document_checks=doc_checks_out,
        doc_checks=doc_checks_out,
        revisions=[
            MouldRCARevisionOut.model_validate(r)
            for r in sorted(item.revisions or [], key=lambda x: x.revision_id)
        ],
    )


def _replace_child_sections(
    record: MouldRCA,
    *,
    immediate_actions=None,
    why_analysis=None,
    capa_actions=None,
    document_checks=None,
    revisions=None,
) -> None:
    if immediate_actions is not None:
        record.immediate_actions = [
            MouldRCAImmediateAction(
                s_no=a.s_no or idx,
                immediate_action=a.immediate_action,
                responsibility=a.responsibility,
                action_date=a.action_date,
            )
            for idx, a in enumerate(immediate_actions, start=1)
            if a.immediate_action
        ]

    if why_analysis is not None:
        deduped = {}
        for w in why_analysis:
            deduped[(w.analysis_type, w.why_level)] = w.reason_text
        record.why_analysis = [
            MouldRCAWhyAnalysis(
                analysis_type=atype,
                why_level=level,
                reason_text=reason,
            )
            for (atype, level), reason in sorted(deduped.items())
        ]

    if capa_actions is not None:
        record.capa_actions = [
            MouldRCACapaAction(
                s_no=c.s_no or idx,
                capa_description=c.capa_description,
                responsibility=c.responsibility,
                target_date=c.target_date,
            )
            for idx, c in enumerate(capa_actions, start=1)
            if c.capa_description
        ]

    if document_checks is not None:
        record.document_checks = [
            MouldRCADocumentCheck(
                document_name=d.document_name,
                standardization_desc=d.standardization_desc,
                target_date=d.target_date,
                status=d.status,
            )
            for d in document_checks
            if d.document_name
        ]

    if revisions is not None:
        record.revisions = [
            MouldRCARevision(
                revision_no=r.revision_no,
                revision_details=r.revision_details,
                revision_date=r.revision_date,
                revised_by=r.revised_by,
                approved_by=r.approved_by,
            )
            for r in revisions
            if r.revision_no and r.revision_details
        ]


# ============================================================================
# List & Lookup Endpoints
# ============================================================================


@router.get("", response_model=MouldRCAListResponse)
def list_mould_rcas(
    search: Optional[str] = Query(default=None),
    rca_status: Optional[str] = Query(default=None, alias="status"),
    mould_id: Optional[int] = Query(default=None, ge=1),
    include_inactive: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_view),
) -> MouldRCAListResponse:
    query = _base_rca_query(db, include_inactive=include_inactive)

    # Admin portal excludes DRAFT RCAs so Admin only reviews submitted/filled RCAs
    if _is_admin(current_user) and (
        not rca_status or rca_status.strip().upper() != "DRAFT"
    ):
        query = query.filter(MouldRCA.status != "DRAFT")

    if rca_status:
        query = query.filter(MouldRCA.status == rca_status.strip().upper())

    if mould_id is not None:
        query = query.filter(MouldRCA.mould_id == mould_id)

    if search and search.strip():
        like_term = f"%{search.strip()}%"
        query = query.outerjoin(Mould, MouldRCA.mould_id == Mould.mould_id).outerjoin(
            MouldBreakdown,
            MouldRCA.mould_breakdown_id == MouldBreakdown.mould_breakdown_id,
        )
        query = query.filter(
            or_(
                MouldRCA.rca_code.ilike(like_term),
                MouldRCA.problem_description.ilike(like_term),
                MouldRCA.team_members.ilike(like_term),
                MouldRCA.prepared_by_name.ilike(like_term),
                MouldBreakdown.breakdown_code.ilike(like_term),
                Mould.part_no.ilike(like_term),
                Mould.mould_name.ilike(like_term),
            )
        )

    total = query.count()
    items = (
        query.order_by(MouldRCA.created_at.desc(), MouldRCA.mould_rca_id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )

    return MouldRCAListResponse(
        success=True,
        total=total,
        page=page,
        page_size=page_size,
        items=[_serialize_rca(i) for i in items],
    )


@router.get(
    "/by-breakdown/{breakdown_identifier}",
    response_model=MouldRCASingleResponse,
)
def get_mould_rca_by_breakdown(
    breakdown_identifier: str,
    include_inactive: bool = Query(default=False),
    db: Session = Depends(get_db),
    _: User = Depends(_require_view),
) -> MouldRCASingleResponse:
    cleaned = str(breakdown_identifier).strip()
    bd_query = db.query(MouldBreakdown).filter(MouldBreakdown.is_active == 1)
    if cleaned.isdigit():
        bd = bd_query.filter(
            MouldBreakdown.mould_breakdown_id == int(cleaned)
        ).first()
    else:
        bd = bd_query.filter(
            func.lower(MouldBreakdown.breakdown_code) == cleaned.lower()
        ).first()

    if bd is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Mould breakdown '{breakdown_identifier}' not found.",
        )

    rca = (
        _base_rca_query(db, include_inactive=include_inactive)
        .filter(MouldRCA.mould_breakdown_id == bd.mould_breakdown_id)
        .first()
    )
    if rca is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No Mould RCA found for breakdown '{bd.breakdown_code}'.",
        )

    return MouldRCASingleResponse(
        success=True,
        message="Mould RCA fetched successfully.",
        data=_serialize_rca(rca),
    )


@router.get("/{rca_identifier}", response_model=MouldRCASingleResponse)
def get_mould_rca(
    rca_identifier: str,
    include_inactive: bool = Query(default=False),
    db: Session = Depends(get_db),
    _: User = Depends(_require_view),
) -> MouldRCASingleResponse:
    record = _load_rca_by_identifier(
        db, rca_identifier, include_inactive=include_inactive
    )
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Mould RCA '{rca_identifier}' not found.",
        )

    return MouldRCASingleResponse(
        success=True,
        message="Mould RCA fetched successfully.",
        data=_serialize_rca(record),
    )


# ============================================================================
# Create & Update (Engineer / Admin)
# ============================================================================


@router.post(
    "",
    response_model=MouldRCASingleResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_mould_rca(
    payload: MouldRCACreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_submit_rca),
) -> MouldRCASingleResponse:
    bd = (
        db.query(MouldBreakdown)
        .filter(
            MouldBreakdown.mould_breakdown_id == payload.mould_breakdown_id,
            MouldBreakdown.is_active == 1,
        )
        .first()
    )
    if bd is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Active mould breakdown with ID {payload.mould_breakdown_id} not found.",
        )

    is_major = bool(bd.requires_rca) or (
        bd.downtime_minutes is not None
        and bd.downtime_minutes > _MOULD_RCA_THRESHOLD_MINUTES
    )
    if not is_major:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Breakdown '{bd.breakdown_code}' does not require RCA "
                f"(downtime must exceed {_MOULD_RCA_THRESHOLD_MINUTES} minutes)."
            ),
        )

    existing = (
        _base_rca_query(db, include_inactive=True)
        .filter(MouldRCA.mould_breakdown_id == bd.mould_breakdown_id)
        .first()
    )
    if existing is not None and bool(existing.is_active):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"An active Mould RCA ('{existing.rca_code}') already exists for breakdown '{bd.breakdown_code}'.",
        )

    now = datetime.now()
    initial_status = (
        payload.status
        if payload.status in ("DRAFT", "PENDING_REVIEW")
        else "DRAFT"
    )
    problem_desc = (
        str(payload.problem_description or "").strip() or bd.problem_description
    )
    occ_date = payload.date_of_occurrence or bd.breakdown_date or now.date()
    prep_name = payload.prepared_by_name or _user_display_name(current_user)

    if existing is not None and not bool(existing.is_active):
        record = existing
        record.is_active = True
        record.doc_no = payload.doc_no
        record.rev_no = payload.rev_no
        record.rev_date = payload.rev_date
        record.problem_description = problem_desc
        record.root_cause = payload.root_cause or bd.root_cause
        record.date_of_occurrence = occ_date
        record.found_at = payload.found_at
        record.found_at_other = payload.found_at_other
        record.team_members = payload.team_members
        record.problem_image_url = payload.problem_image_url
        record.problem_image_public_id = payload.problem_image_public_id
        record.effectiveness_month_1 = payload.effectiveness_month_1
        record.effectiveness_month_2 = payload.effectiveness_month_2
        record.effectiveness_month_3 = payload.effectiveness_month_3
        record.horizontal_deployment = payload.horizontal_deployment
        record.status = initial_status
        record.prepared_by_user_id = current_user.user_id
        record.prepared_by_name = prep_name
        record.prepared_at = now
        record.rejection_reason = None
        record.updated_by = current_user.user_id
        record.updated_at = now
    else:
        record = MouldRCA(
            rca_code=_generate_rca_code(db),
            mould_breakdown_id=bd.mould_breakdown_id,
            mould_id=bd.mould_id,
            doc_no=payload.doc_no,
            rev_no=payload.rev_no,
            rev_date=payload.rev_date,
            problem_description=problem_desc,
            root_cause=payload.root_cause or bd.root_cause,
            date_of_occurrence=occ_date,
            found_at=payload.found_at,
            found_at_other=payload.found_at_other,
            team_members=payload.team_members,
            problem_image_url=payload.problem_image_url,
            problem_image_public_id=payload.problem_image_public_id,
            effectiveness_month_1=payload.effectiveness_month_1,
            effectiveness_month_2=payload.effectiveness_month_2,
            effectiveness_month_3=payload.effectiveness_month_3,
            horizontal_deployment=payload.horizontal_deployment,
            status=initial_status,
            prepared_by_user_id=current_user.user_id,
            prepared_by_name=prep_name,
            prepared_at=now,
            is_active=True,
            created_by=current_user.user_id,
            updated_by=current_user.user_id,
            created_at=now,
            updated_at=now,
        )
        db.add(record)

    _replace_child_sections(
        record,
        immediate_actions=payload.immediate_actions,
        why_analysis=payload.why_analysis,
        capa_actions=payload.capa_actions,
        document_checks=payload.document_checks,
        revisions=payload.revisions,
    )

    try:
        db.commit()
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to create Mould RCA: {exc}",
        ) from exc

    loaded = _load_rca_by_identifier(db, str(record.mould_rca_id))
    return MouldRCASingleResponse(
        success=True,
        message=f"Mould RCA '{record.rca_code}' created successfully.",
        data=_serialize_rca(loaded or record),
    )


def _update_rca_impl(
    rca_identifier: str,
    payload: MouldRCAUpdate,
    db: Session,
    current_user: User,
) -> MouldRCASingleResponse:
    record = _load_rca_by_identifier(db, rca_identifier)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Mould RCA '{rca_identifier}' not found.",
        )

    is_admin = _is_admin(current_user)
    if record.status == "CLOSED":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Mould RCA '{record.rca_code}' is CLOSED and cannot be edited.",
        )
    if not is_admin and record.status in ("PENDING_REVIEW", "OPEN"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                f"Mould RCA '{record.rca_code}' is currently '{record.status}' "
                "and locked for Engineer edits until reviewed by Admin."
            ),
        )

    updates = payload.model_dump(
        exclude_unset=True,
        exclude={
            "immediate_actions",
            "why_analysis",
            "capa_actions",
            "document_checks",
            "revisions",
        },
    )
    if "status" in updates:
        next_st = updates["status"]
        if not is_admin and next_st not in ("DRAFT", "PENDING_REVIEW"):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Engineers can only set RCA status to DRAFT or PENDING_REVIEW.",
            )
        if next_st == "PENDING_REVIEW":
            record.rejection_reason = None

    for field_name, val in updates.items():
        if val is not None or field_name in (
            "found_at_other",
            "team_members",
            "root_cause",
            "effectiveness_month_1",
            "effectiveness_month_2",
            "effectiveness_month_3",
            "horizontal_deployment",
            "admin_remarks",
        ):
            setattr(record, field_name, val)

    _replace_child_sections(
        record,
        immediate_actions=payload.immediate_actions,
        why_analysis=payload.why_analysis,
        capa_actions=payload.capa_actions,
        document_checks=payload.document_checks,
        revisions=payload.revisions,
    )

    record.updated_by = current_user.user_id
    record.updated_at = datetime.now()

    try:
        db.commit()
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to update Mould RCA: {exc}",
        ) from exc

    loaded = _load_rca_by_identifier(db, str(record.mould_rca_id))
    return MouldRCASingleResponse(
        success=True,
        message=f"Mould RCA '{record.rca_code}' updated successfully.",
        data=_serialize_rca(loaded or record),
    )


@router.put("/{rca_identifier}", response_model=MouldRCASingleResponse)
def update_mould_rca_put(
    rca_identifier: str,
    payload: MouldRCAUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_submit_rca),
) -> MouldRCASingleResponse:
    return _update_rca_impl(rca_identifier, payload, db, current_user)


@router.patch("/{rca_identifier}", response_model=MouldRCASingleResponse)
def update_mould_rca_patch(
    rca_identifier: str,
    payload: MouldRCAUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_submit_rca),
) -> MouldRCASingleResponse:
    return _update_rca_impl(rca_identifier, payload, db, current_user)


# ============================================================================
# Workflow Transitions: Submit, Verify, Approve/Close, Reject
# ============================================================================


@router.post("/{rca_identifier}/submit", response_model=MouldRCASingleResponse)
def submit_mould_rca(
    rca_identifier: str,
    payload: Optional[MouldRCASubmitIn] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_submit_rca),
) -> MouldRCASingleResponse:
    record = _load_rca_by_identifier(db, rca_identifier)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Mould RCA '{rca_identifier}' not found.",
        )

    if record.status not in ("DRAFT", "REJECTED"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Mould RCA '{record.rca_code}' cannot be submitted from status '{record.status}'.",
        )

    now = datetime.now()
    record.status = "PENDING_REVIEW"
    record.prepared_by_user_id = current_user.user_id
    record.prepared_by_name = (
        (payload.prepared_by_name if payload else None)
        or record.prepared_by_name
        or _user_display_name(current_user)
    )
    record.prepared_at = now
    record.rejection_reason = None
    record.updated_by = current_user.user_id
    record.updated_at = now

    if record.breakdown and record.breakdown.status == "Pending RCA":
        record.breakdown.status = "Pending Admin Approval"
        record.breakdown.updated_by = current_user.user_id
        record.breakdown.updated_at = now

    db.commit()
    loaded = _load_rca_by_identifier(db, str(record.mould_rca_id))
    return MouldRCASingleResponse(
        success=True,
        message=f"Mould RCA '{record.rca_code}' submitted for Admin review.",
        data=_serialize_rca(loaded or record),
    )


def _verify_rca_impl(
    rca_identifier: str,
    payload: Optional[MouldRCAVerifyIn],
    db: Session,
    current_user: User,
) -> MouldRCASingleResponse:
    record = _load_rca_by_identifier(db, rca_identifier)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Mould RCA '{rca_identifier}' not found.",
        )

    if record.status != "PENDING_REVIEW":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Only PENDING_REVIEW RCAs can be verified (current status: '{record.status}').",
        )

    now = datetime.now()
    record.status = "OPEN"
    record.verified_by_user_id = current_user.user_id
    record.verified_by_name = (
        (payload.verified_by_name if payload else None)
        or _user_display_name(current_user)
    )
    record.verified_at = now
    if payload and payload.admin_remarks is not None:
        record.admin_remarks = payload.admin_remarks
    record.updated_by = current_user.user_id
    record.updated_at = now

    db.commit()
    loaded = _load_rca_by_identifier(db, str(record.mould_rca_id))
    return MouldRCASingleResponse(
        success=True,
        message=f"Mould RCA '{record.rca_code}' verified (OPEN).",
        data=_serialize_rca(loaded or record),
    )


@router.put("/{rca_identifier}/verify", response_model=MouldRCASingleResponse)
def verify_mould_rca_put(
    rca_identifier: str,
    payload: Optional[MouldRCAVerifyIn] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_close),
) -> MouldRCASingleResponse:
    return _verify_rca_impl(rca_identifier, payload, db, current_user)


@router.post("/{rca_identifier}/verify", response_model=MouldRCASingleResponse)
def verify_mould_rca_post(
    rca_identifier: str,
    payload: Optional[MouldRCAVerifyIn] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_close),
) -> MouldRCASingleResponse:
    return _verify_rca_impl(rca_identifier, payload, db, current_user)


def _approve_and_close_rca_impl(
    rca_identifier: str,
    payload: Optional[MouldRCAApproveIn],
    db: Session,
    current_user: User,
) -> MouldRCASingleResponse:
    record = _load_rca_by_identifier(db, rca_identifier)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Mould RCA '{rca_identifier}' not found.",
        )

    if record.status == "CLOSED":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Mould RCA '{record.rca_code}' is already CLOSED.",
        )
    if record.status not in ("PENDING_REVIEW", "OPEN"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Mould RCA '{record.rca_code}' must be PENDING_REVIEW or OPEN "
                f"before approval (current status: '{record.status}')."
            ),
        )

    now = datetime.now()
    approver_name = (
        (payload.approved_by_name if payload else None)
        or _user_display_name(current_user)
    )
    if not record.verified_by_user_id:
        record.verified_by_user_id = current_user.user_id
        record.verified_by_name = (
            (payload.verified_by_name if payload else None) or approver_name
        )
        record.verified_at = now

    record.approved_by_user_id = current_user.user_id
    record.approved_by_name = approver_name
    record.approved_at = now
    record.closed_by_user_id = current_user.user_id
    record.closed_at = now
    record.status = "CLOSED"
    record.rejection_reason = None
    if payload and payload.admin_remarks is not None:
        record.admin_remarks = payload.admin_remarks
    record.updated_by = current_user.user_id
    record.updated_at = now

    # Unlock Production Engineer Sign-Off on the linked Mould Breakdown
    if record.breakdown and record.breakdown.status != "Closed":
        record.breakdown.status = "Pending Prod Eng Sign-off"
        if payload and payload.admin_remarks is not None:
            record.breakdown.admin_remarks = payload.admin_remarks
        record.breakdown.updated_by = current_user.user_id
        record.breakdown.updated_at = now

    db.commit()
    loaded = _load_rca_by_identifier(db, str(record.mould_rca_id))
    return MouldRCASingleResponse(
        success=True,
        message=(
            f"Mould RCA '{record.rca_code}' approved & closed. "
            "Production Engineer sign-off is now unlocked on the linked breakdown."
        ),
        data=_serialize_rca(loaded or record),
    )


@router.post("/{rca_identifier}/approve", response_model=MouldRCASingleResponse)
def approve_mould_rca(
    rca_identifier: str,
    payload: Optional[MouldRCAApproveIn] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_close),
) -> MouldRCASingleResponse:
    return _approve_and_close_rca_impl(rca_identifier, payload, db, current_user)


@router.put("/{rca_identifier}/close", response_model=MouldRCASingleResponse)
def close_mould_rca_put(
    rca_identifier: str,
    payload: Optional[MouldRCAApproveIn] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_close),
) -> MouldRCASingleResponse:
    return _approve_and_close_rca_impl(rca_identifier, payload, db, current_user)


@router.post("/{rca_identifier}/reject", response_model=MouldRCASingleResponse)
def reject_mould_rca(
    rca_identifier: str,
    payload: MouldRCARejectIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_close),
) -> MouldRCASingleResponse:
    record = _load_rca_by_identifier(db, rca_identifier)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Mould RCA '{rca_identifier}' not found.",
        )

    if record.status == "CLOSED":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Mould RCA '{record.rca_code}' is already CLOSED and cannot be rejected.",
        )

    now = datetime.now()
    reason = payload.rejection_reason.strip()
    if not reason:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Rejection reason is required.",
        )

    record.status = "REJECTED"
    record.rejection_reason = reason
    record.admin_remarks = (payload.admin_remarks or reason).strip()
    record.updated_by = current_user.user_id
    record.updated_at = now

    if record.breakdown and record.breakdown.status != "Closed":
        record.breakdown.status = "Pending RCA"
        record.breakdown.updated_by = current_user.user_id
        record.breakdown.updated_at = now

    db.commit()
    loaded = _load_rca_by_identifier(db, str(record.mould_rca_id))
    return MouldRCASingleResponse(
        success=True,
        message=f"Mould RCA '{record.rca_code}' rejected and returned to Engineer.",
        data=_serialize_rca(loaded or record),
    )


# ============================================================================
# Cloudinary Problem Image Upload (folder: sanko_moulds_rca/)
# ============================================================================


@router.post(
    "/{rca_identifier}/upload-image",
    response_model=MouldRCASingleResponse,
)
async def upload_mould_rca_image(
    rca_identifier: str,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_submit_rca),
) -> MouldRCASingleResponse:
    record = _load_rca_by_identifier(db, rca_identifier)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Mould RCA '{rca_identifier}' not found.",
        )

    is_admin = _is_admin(current_user)
    if record.status == "CLOSED" or (
        not is_admin and record.status in ("PENDING_REVIEW", "OPEN")
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Cannot upload image while Mould RCA '{record.rca_code}' is '{record.status}'.",
        )

    content_type = str(file.content_type or "").lower()
    if content_type and not content_type.startswith("image/"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only image files are allowed for problem sketch/photo upload.",
        )

    file_bytes = await file.read()
    if not file_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded image file is empty.",
        )
    if len(file_bytes) > _MAX_IMAGE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Image file exceeds maximum allowed size of 10 MB.",
        )

    try:
        secure_url, public_id = upload_rca_image(
            file_bytes,
            filename=file.filename or "mould_rca_photo.png",
            folder=_MOULD_RCA_CLOUDINARY_FOLDER,
        )
    except CloudinaryConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except CloudinaryUploadError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    record.problem_image_url = secure_url
    record.problem_image_public_id = public_id
    record.updated_by = current_user.user_id
    record.updated_at = datetime.now()
    db.commit()

    loaded = _load_rca_by_identifier(db, str(record.mould_rca_id))
    return MouldRCASingleResponse(
        success=True,
        message="Problem sketch/photo uploaded successfully.",
        data=_serialize_rca(loaded or record),
    )


# ============================================================================
# Soft-Delete (is_active = 0)
# ============================================================================


@router.delete("/{rca_identifier}", response_model=MouldRCADeleteResponse)
def delete_mould_rca(
    rca_identifier: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_close),
) -> MouldRCADeleteResponse:
    record = _load_rca_by_identifier(db, rca_identifier)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Mould RCA '{rca_identifier}' not found.",
        )

    record.is_active = False
    record.updated_by = current_user.user_id
    record.updated_at = datetime.now()
    db.commit()

    return MouldRCADeleteResponse(
        success=True,
        message=f"Mould RCA '{record.rca_code}' deleted successfully.",
        mould_rca_id=record.mould_rca_id,
        rca_code=record.rca_code,
    )
