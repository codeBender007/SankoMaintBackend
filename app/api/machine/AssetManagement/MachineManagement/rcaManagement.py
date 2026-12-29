from datetime import date, datetime
import logging
import math
import re
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload, selectinload

from app.core.database import get_db
from app.core.security import get_current_user, require_permission
from app.models.machine.breakdown import MachineBreakdown
from app.models.machine.machine import MachineList
from app.models.machine.rca import (
    MachineRCA,
    MachineRCACapaAction,
    MachineRCADocumentCheck,
    MachineRCAImmediateAction,
    MachineRCARevision,
    MachineRCAWhyAnalysis,
)
from app.models.user import RolePermission, User
from app.schemas.machine.rca import (
    RCABreakdownSummary,
    RCACapaActionOut,
    RCACloseRequest,
    RCACreate,
    RCADocumentCheckOut,
    RCAImageUploadResponse,
    RCAImmediateActionOut,
    RCAListResponse,
    RCAMutationResponse,
    RCAOut,
    RCARejectRequest,
    RCARevisionOut,
    RCASingleResponse,
    RCASubmitRequest,
    RCAUpdate,
    RCAUserRef,
    RCAVerifyRequest,
    RCAWhyAnalysisOut,
)
from app.utils.cloudinary_service import (
    CloudinaryConfigurationError,
    CloudinaryUploadError,
    decode_base64_image_data_url,
    delete_rca_image,
    is_base64_image_data_url,
    upload_rca_image,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/rca", tags=["Problem Analysis / RCA (STD/QA/F13)"])

_require_view_rca = require_permission("breakdowns.view")
_require_submit_rca = require_permission("breakdowns.submit_rca")

_CODE_SEQ_RE = re.compile(r"(\d+)$")
_RCA_THRESHOLD_MINUTES = 30
_ALLOWED_IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp")
_MAX_IMAGE_BYTES = 10 * 1024 * 1024  # 10 MB

_STATUS_DISPLAY_MAP = {
    "DRAFT": "Draft",
    "PENDING_REVIEW": "Pending Admin Review",
    "OPEN": "Open",
    "REJECTED": "Rejected",
    "CLOSED": "Closed",
}

_STATUS_QUERY_ALIAS_MAP = {
    "draft": "DRAFT",
    "pending_review": "PENDING_REVIEW",
    "pending review": "PENDING_REVIEW",
    "pending admin review": "PENDING_REVIEW",
    "pending_admin_review": "PENDING_REVIEW",
    "open": "OPEN",
    "rejected": "REJECTED",
    "closed": "CLOSED",
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _is_admin_user(user: User) -> bool:
    return bool(
        user.role
        and (
            (user.role.role_name or "").strip().lower() == "admin"
            or bool(user.role.is_protected)
        )
    )


def _can_verify_rca(db: Session, user: User) -> bool:
    if _is_admin_user(user):
        return True
    allowed_keys = (
        "breakdowns.close",
        "breakdowns.submit_rca",
        "inspections.admin_approve",
        "inspections.engineer_review",
    )
    return (
        db.query(RolePermission.role_permission_id)
        .filter(
            RolePermission.role_id == user.role_id,
            RolePermission.permission_key.in_(allowed_keys),
        )
        .first()
        is not None
    )


def _serialize_user_ref(user: Optional[User]) -> Optional[RCAUserRef]:
    if user is None:
        return None
    return RCAUserRef(
        user_id=user.user_id,
        employee_code=user.employee_code,
        full_name=user.full_name,
        department=user.department,
    )


def _format_ddmmyyyy(d: Optional[date]) -> str:
    return d.strftime("%d.%m.%Y") if d else ""


def _compute_handover_downtime_minutes(breakdown: Optional[MachineBreakdown]) -> Optional[int]:
    if breakdown is None or breakdown.raised_at is None or breakdown.handover_at is None:
        return None
    if breakdown.handover_at < breakdown.raised_at:
        return None
    diff_seconds = (breakdown.handover_at - breakdown.raised_at).total_seconds()
    return max(0, int(round(diff_seconds / 60.0)))


def _is_breakdown_rca_eligible(breakdown: Optional[MachineBreakdown]) -> bool:
    """RCA sheet is eligible strictly when Engineer's (handover_at - raised_at) > 30 min."""
    downtime_mins = _compute_handover_downtime_minutes(breakdown)
    if downtime_mins is None:
        return False
    return downtime_mins > _RCA_THRESHOLD_MINUTES


def _resolve_effective_rca_fields(item: MachineRCA):
    """
    Resolve effective problem_description and date_of_occurrence from the linked breakdown:
    - problem_description: falls back to breakdown.problem_description if empty/null in MachineRCA
    - date_of_occurrence: populated directly from breakdown.raised_at (TIME cell)
    """
    bd = item.breakdown
    bd_problem = (bd.problem_description or "").strip() if bd is not None else ""
    effective_problem_description = (item.problem_description or "").strip() or bd_problem

    if bd is not None and bd.raised_at is not None:
        effective_date_of_occurrence = bd.raised_at
        sheet_date_of_occurrence = bd.raised_at.strftime("%Y-%m-%d %H:%M")
    else:
        effective_date_of_occurrence = item.date_of_occurrence
        sheet_date_of_occurrence = (
            item.date_of_occurrence.isoformat() if item.date_of_occurrence else ""
        )

    return (
        effective_problem_description,
        effective_date_of_occurrence,
        sheet_date_of_occurrence,
    )


def _build_problem_analysis_sheet(item: MachineRCA) -> dict:
    """Build a ProblemAnalysisSheet.jsx-compatible payload from normalized RCA tables."""
    effective_problem_description, _, sheet_date_of_occurrence = _resolve_effective_rca_fields(item)
    found_at_flags = {
        "INCOMING": item.found_at == "INCOMING",
        "INPROCESS": item.found_at == "INPROCESS",
        "FINAL": item.found_at == "FINAL",
        "CUSTOMER": item.found_at == "CUSTOMER",
        "OTHERS": item.found_at == "OTHERS",
    }

    occurrence = ["", "", "", "", ""]
    outflow = ["", "", "", "", ""]
    for why in item.why_analysis or []:
        if 1 <= why.why_level <= 5:
            if why.analysis_type == "OCCURRENCE":
                occurrence[why.why_level - 1] = why.reason_text or ""
            elif why.analysis_type == "OUTFLOW":
                outflow[why.why_level - 1] = why.reason_text or ""

    imm_rows = [
        {
            "sno": str(row.s_no),
            "action": row.immediate_action or "",
            "responsibility": row.responsibility or "",
            "date": row.action_date.isoformat() if row.action_date else "",
        }
        for row in sorted(item.immediate_actions or [], key=lambda r: (r.s_no, r.action_id))
    ]
    while len(imm_rows) < 5:
        imm_rows.append({"sno": "", "action": "", "responsibility": "", "date": ""})

    capa_rows = [
        {
            "sno": str(row.s_no),
            "action": row.capa_description or "",
            "responsibility": row.responsibility or "",
            "date": row.target_date.isoformat() if row.target_date else "",
        }
        for row in sorted(item.capa_actions or [], key=lambda r: (r.s_no, r.capa_id))
    ]
    while len(capa_rows) < 7:
        capa_rows.append({"sno": "", "action": "", "responsibility": "", "date": ""})

    doc_rows = [
        {
            "processDocument": row.document_name or "",
            "description": row.standardization_desc or "",
            "targetDate": row.target_date.isoformat() if row.target_date else "",
            "status": row.status or "OPEN",
        }
        for row in sorted(item.document_checks or [], key=lambda r: r.doc_check_id)
    ]

    sorted_revs = sorted(item.revisions or [], key=lambda r: r.revision_id)
    rev_yellow = (
        {
            "revisionNo": sorted_revs[0].revision_no,
            "revisionDetails": sorted_revs[0].revision_details,
            "revisionDate": _format_ddmmyyyy(sorted_revs[0].revision_date),
            "revisedBy": sorted_revs[0].revised_by or "",
            "approvedBy": sorted_revs[0].approved_by or "",
        }
        if len(sorted_revs) >= 1
        else {
            "revisionNo": item.rev_no or "01",
            "revisionDetails": "",
            "revisionDate": _format_ddmmyyyy(item.rev_date),
            "revisedBy": "",
            "approvedBy": "",
        }
    )
    rev_current = (
        {
            "revisionNo": sorted_revs[-1].revision_no,
            "revisionDetails": sorted_revs[-1].revision_details,
            "revisionDate": _format_ddmmyyyy(sorted_revs[-1].revision_date),
            "revisedBy": sorted_revs[-1].revised_by or "",
            "approvedBy": sorted_revs[-1].approved_by or "",
        }
        if len(sorted_revs) >= 2
        else {
            "revisionNo": "",
            "revisionDetails": "",
            "revisionDate": "",
            "revisedBy": "",
            "approvedBy": "",
        }
    )

    return {
        "docNo": item.doc_no,
        "revNo": item.rev_no,
        "revDate": _format_ddmmyyyy(item.rev_date),
        "problemDescription": effective_problem_description,
        "dateOfOccurrence": sheet_date_of_occurrence,
        "teamMembers": item.team_members or "",
        "foundAt": found_at_flags,
        "foundAtOther": item.found_at_other or "",
        "photoLeftUrl": item.problem_image_url,
        "photoRightUrl": None,
        "immediateActions": imm_rows,
        "fiveWhy": {"occurrence": occurrence, "outflow": outflow},
        "capaActions": capa_rows,
        "verificationCheckpoints": doc_rows,
        "effectivenessCheck": {
            "month1": item.effectiveness_month_1 or "",
            "month2": item.effectiveness_month_2 or "",
            "month3": item.effectiveness_month_3 or "",
        },
        "horizontalDeployment": item.horizontal_deployment or "",
        "overallStatus": "CLOSED" if item.status == "CLOSED" else ("OPEN" if item.status == "OPEN" else ""),
        "revisionRowYellow": rev_yellow,
        "revisionRowCurrent": rev_current,
        "preparedBy": item.prepared_by_name
        or (item.prepared_by_user.full_name if item.prepared_by_user else ""),
        "verifiedByHod": item.verified_by_name
        or (item.verified_by_user.full_name if item.verified_by_user else ""),
        "approvedByQaHod": item.approved_by_name
        or (item.approved_by_user.full_name if item.approved_by_user else ""),
    }


def _serialize_rca(item: MachineRCA) -> RCAOut:
    bd = item.breakdown
    (
        effective_problem_description,
        effective_date_of_occurrence,
        _,
    ) = _resolve_effective_rca_fields(item)

    bd_summary: Optional[RCABreakdownSummary] = None
    if bd is not None:
        handover_mins = _compute_handover_downtime_minutes(bd)
        effective_downtime = handover_mins if handover_mins is not None else bd.downtime_minutes
        effective_requires_rca = (
            handover_mins > _RCA_THRESHOLD_MINUTES
            if handover_mins is not None
            else False
        )
        bd_summary = RCABreakdownSummary(
            breakdown_id=bd.breakdown_id,
            breakdown_code=bd.breakdown_code,
            machine_id=bd.machine_id,
            machine_name=bd.machine.MachineName if bd.machine else "",
            main_machine=bd.machine.MainMachine if bd.machine else "",
            sub_machine_id=bd.sub_machine_id,
            sub_machine_name=bd.sub_machine.MachineName if bd.sub_machine else None,
            sub_category=bd.sub_machine.SubCategory if bd.sub_machine else None,
            breakdown_date=bd.breakdown_date,
            raised_at=bd.raised_at,
            handover_at=bd.handover_at,
            resolved_at=bd.resolved_at,
            downtime_minutes=effective_downtime,
            category="Major" if effective_requires_rca else "Minor",
            requires_rca=effective_requires_rca,
            status=bd.status,
            problem_description=bd.problem_description or "",
            complain_by=bd.complain_by or "",
            attended_by=bd.attended_by,
        )

    immediate_actions = [
        RCAImmediateActionOut(
            action_id=r.action_id,
            rca_id=r.rca_id,
            s_no=r.s_no,
            immediate_action=r.immediate_action,
            responsibility=r.responsibility,
            action_date=r.action_date,
            created_at=r.created_at,
        )
        for r in sorted(item.immediate_actions or [], key=lambda x: (x.s_no, x.action_id))
    ]

    why_analysis = [
        RCAWhyAnalysisOut(
            why_id=r.why_id,
            rca_id=r.rca_id,
            analysis_type=r.analysis_type,
            why_level=r.why_level,
            reason_text=r.reason_text,
        )
        for r in sorted(
            item.why_analysis or [],
            key=lambda x: (0 if x.analysis_type == "OCCURRENCE" else 1, x.why_level),
        )
    ]

    capa_actions = [
        RCACapaActionOut(
            capa_id=r.capa_id,
            rca_id=r.rca_id,
            s_no=r.s_no,
            capa_description=r.capa_description,
            responsibility=r.responsibility,
            target_date=r.target_date,
            created_at=r.created_at,
        )
        for r in sorted(item.capa_actions or [], key=lambda x: (x.s_no, x.capa_id))
    ]

    document_checks = [
        RCADocumentCheckOut(
            doc_check_id=r.doc_check_id,
            rca_id=r.rca_id,
            document_name=r.document_name,
            standardization_desc=r.standardization_desc,
            target_date=r.target_date,
            status=r.status,
        )
        for r in sorted(item.document_checks or [], key=lambda x: x.doc_check_id)
    ]

    revisions = [
        RCARevisionOut(
            revision_id=r.revision_id,
            rca_id=r.rca_id,
            revision_no=r.revision_no,
            revision_details=r.revision_details,
            revision_date=r.revision_date,
            revised_by=r.revised_by,
            approved_by=r.approved_by,
        )
        for r in sorted(item.revisions or [], key=lambda x: x.revision_id)
    ]

    return RCAOut(
        rca_id=item.rca_id,
        rca_code=item.rca_code,
        breakdown_id=item.breakdown_id,
        breakdown_code=bd.breakdown_code if bd else None,
        doc_no=item.doc_no,
        rev_no=item.rev_no,
        rev_date=item.rev_date,
        problem_description=effective_problem_description,
        date_of_occurrence=effective_date_of_occurrence,
        found_at=item.found_at,
        found_at_other=item.found_at_other,
        team_members=item.team_members,
        problem_image_url=item.problem_image_url,
        problem_image_public_id=item.problem_image_public_id,
        effectiveness_month_1=item.effectiveness_month_1,
        effectiveness_month_2=item.effectiveness_month_2,
        effectiveness_month_3=item.effectiveness_month_3,
        horizontal_deployment=item.horizontal_deployment,
        status=item.status,
        status_display=_STATUS_DISPLAY_MAP.get(item.status, item.status),
        prepared_by_user_id=item.prepared_by_user_id,
        prepared_by_name=item.prepared_by_name
        or (item.prepared_by_user.full_name if item.prepared_by_user else None),
        prepared_by_user=_serialize_user_ref(item.prepared_by_user),
        prepared_at=item.prepared_at,
        verified_by_user_id=item.verified_by_user_id,
        verified_by_name=item.verified_by_name,
        verified_by_user=_serialize_user_ref(item.verified_by_user),
        verified_at=item.verified_at,
        approved_by_user_id=item.approved_by_user_id,
        approved_by_name=item.approved_by_name,
        approved_by_user=_serialize_user_ref(item.approved_by_user),
        approved_at=item.approved_at,
        closed_by_user_id=item.closed_by_user_id,
        closed_by_user=_serialize_user_ref(item.closed_by_user),
        closed_at=item.closed_at,
        admin_remarks=item.admin_remarks,
        rejection_reason=item.admin_remarks if item.status == "REJECTED" else None,
        created_at=item.created_at,
        updated_at=item.updated_at,
        breakdown=bd_summary,
        immediate_actions=immediate_actions,
        why_analysis=why_analysis,
        capa_actions=capa_actions,
        document_checks=document_checks,
        revisions=revisions,
        problem_analysis_sheet=_build_problem_analysis_sheet(item),
    )


def _base_rca_query(db: Session):
    return db.query(MachineRCA).options(
        joinedload(MachineRCA.breakdown).joinedload(MachineBreakdown.machine),
        joinedload(MachineRCA.breakdown).joinedload(MachineBreakdown.sub_machine),
        joinedload(MachineRCA.prepared_by_user),
        joinedload(MachineRCA.verified_by_user),
        joinedload(MachineRCA.approved_by_user),
        joinedload(MachineRCA.closed_by_user),
        selectinload(MachineRCA.immediate_actions),
        selectinload(MachineRCA.why_analysis),
        selectinload(MachineRCA.capa_actions),
        selectinload(MachineRCA.document_checks),
        selectinload(MachineRCA.revisions),
    )


def _get_rca_or_404(db: Session, identifier: str) -> MachineRCA:
    cleaned = str(identifier or "").strip()
    query = _base_rca_query(db)
    record: Optional[MachineRCA] = None
    if cleaned.isdigit():
        record = query.filter(MachineRCA.rca_id == int(cleaned)).first()
    if record is None:
        record = query.filter(func.lower(MachineRCA.rca_code) == cleaned.lower()).first()
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"RCA sheet '{identifier}' not found.",
        )
    return record


def _resolve_breakdown_or_404(db: Session, identifier) -> MachineBreakdown:
    cleaned = str(identifier or "").strip()
    record: Optional[MachineBreakdown] = None
    if cleaned.isdigit():
        record = (
            db.query(MachineBreakdown)
            .filter(MachineBreakdown.breakdown_id == int(cleaned))
            .first()
        )
    if record is None:
        record = (
            db.query(MachineBreakdown)
            .filter(func.lower(MachineBreakdown.breakdown_code) == cleaned.lower())
            .first()
        )
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Breakdown '{identifier}' not found.",
        )
    return record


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


def _replace_child_sections(
    db: Session,
    rca: MachineRCA,
    *,
    immediate_actions=None,
    why_analysis=None,
    capa_actions=None,
    document_checks=None,
    revisions=None,
    replace_existing: bool = False,
) -> None:
    rca_id = rca.rca_id
    if immediate_actions is not None:
        if replace_existing:
            rca.immediate_actions.clear()
            db.flush()
        seq = 1
        for item in immediate_actions:
            if not item.immediate_action:
                continue
            db.add(
                MachineRCAImmediateAction(
                    rca_id=rca_id,
                    s_no=item.s_no if item.s_no is not None else seq,
                    immediate_action=item.immediate_action,
                    responsibility=item.responsibility,
                    action_date=item.action_date,
                )
            )
            seq += 1

    if why_analysis is not None:
        if replace_existing:
            rca.why_analysis.clear()
            db.flush()
        seen_keys: set[tuple[str, int]] = set()
        for item in why_analysis:
            key = (item.analysis_type, item.why_level)
            if key in seen_keys:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        f"Duplicate 5-Why entry for analysis_type='{item.analysis_type}' "
                        f"and why_level={item.why_level}."
                    ),
                )
            seen_keys.add(key)
            db.add(
                MachineRCAWhyAnalysis(
                    rca_id=rca_id,
                    analysis_type=item.analysis_type,
                    why_level=item.why_level,
                    reason_text=item.reason_text,
                )
            )

    if capa_actions is not None:
        if replace_existing:
            rca.capa_actions.clear()
            db.flush()
        seq = 1
        for item in capa_actions:
            if not item.capa_description:
                continue
            db.add(
                MachineRCACapaAction(
                    rca_id=rca_id,
                    s_no=item.s_no if item.s_no is not None else seq,
                    capa_description=item.capa_description,
                    responsibility=item.responsibility,
                    target_date=item.target_date,
                )
            )
            seq += 1

    if document_checks is not None:
        if replace_existing:
            rca.document_checks.clear()
            db.flush()
        for item in document_checks:
            if not item.document_name:
                continue
            db.add(
                MachineRCADocumentCheck(
                    rca_id=rca_id,
                    document_name=item.document_name,
                    standardization_desc=item.standardization_desc,
                    target_date=item.target_date,
                    status=item.status,
                )
            )

    if revisions is not None:
        if replace_existing:
            rca.revisions.clear()
            db.flush()
        for idx, item in enumerate(revisions, start=1):
            if not item.revision_no and not item.revision_details:
                continue
            db.add(
                MachineRCARevision(
                    rca_id=rca_id,
                    revision_no=item.revision_no or f"{idx:02d}",
                    revision_details=item.revision_details or "Initial RCA submission",
                    revision_date=item.revision_date or date.today(),
                    revised_by=item.revised_by,
                    approved_by=item.approved_by,
                )
            )


def _upload_inline_image_if_present(
    image_data: Optional[str],
    image_url: Optional[str],
) -> tuple[Optional[str], Optional[str]]:
    """
    If payload contains a base64 data URL (in problem_image_data or problem_image_url),
    decode and upload it to Cloudinary (folder='sanko_rca') and return (secure_url, public_id).
    Returns (None, None) when no inline base64 image was supplied.
    """
    candidate = None
    if is_base64_image_data_url(image_data):
        candidate = image_data
    elif is_base64_image_data_url(image_url):
        candidate = image_url

    if not candidate:
        return None, None

    try:
        image_bytes, filename = decode_base64_image_data_url(
            candidate, max_bytes=_MAX_IMAGE_BYTES
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        )

    try:
        return upload_rca_image(
            file_bytes=image_bytes,
            filename=filename,
            folder="sanko_rca",
        )
    except CloudinaryConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        )
    except CloudinaryUploadError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        )


def _sync_breakdown_status_for_rca(breakdown: MachineBreakdown, rca_status: str) -> None:
    """Keep linked breakdown workflow status aligned when RCA is saved, submitted, or rejected."""
    if breakdown.status == "Closed":
        return
    if rca_status == "PENDING_REVIEW":
        if breakdown.status in {"Pending RCA", "Pending Prod Eng Sign-off", "Resolved"}:
            breakdown.status = "Pending Admin Approval"
            breakdown.updated_at = func.sysdatetime()
    elif rca_status in {"DRAFT", "REJECTED"}:
        if breakdown.status in {"Pending Admin Approval", "Pending Prod Eng Sign-off", "Resolved"}:
            breakdown.status = "Pending RCA"
            breakdown.updated_at = func.sysdatetime()


# ---------------------------------------------------------------------------
# 1. Create / Submit Problem Analysis Sheet (RCA)
# ---------------------------------------------------------------------------


@router.post(
    "",
    response_model=RCAMutationResponse,
    status_code=status.HTTP_201_CREATED,
)
@router.post(
    "/",
    response_model=RCAMutationResponse,
    status_code=status.HTTP_201_CREATED,
    include_in_schema=False,
)
def create_rca(
    payload: RCACreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_submit_rca),
) -> RCAMutationResponse:
    breakdown = _resolve_breakdown_or_404(db, payload.breakdown_id)

    if not _is_breakdown_rca_eligible(breakdown):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Breakdown '{breakdown.breakdown_code}' does not require RCA "
                "(Engineer handover time is missing or handover_at - raised_at <= 30 minutes)."
            ),
        )

    if breakdown.status == "Closed":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot create RCA for already closed breakdown '{breakdown.breakdown_code}'.",
        )

    existing_rca = (
        _base_rca_query(db)
        .filter(MachineRCA.breakdown_id == breakdown.breakdown_id)
        .first()
    )
    if existing_rca is not None and existing_rca.status != "DRAFT":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"An RCA sheet ('{existing_rca.rca_code}') already exists for breakdown "
                f"'{breakdown.breakdown_code}'."
            ),
        )

    if payload.status in {"CLOSED", "REJECTED"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"RCA cannot be created directly as {payload.status}. "
                "Use the Admin close or reject endpoint after submission."
            ),
        )

    effective_problem_desc = (
        (payload.problem_description or "").strip()
        or (breakdown.problem_description or "").strip()
    )
    if not effective_problem_desc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="problem_description is required.",
        )

    occurrence_date = (
        breakdown.raised_at.date()
        if breakdown.raised_at is not None
        else (payload.date_of_occurrence or breakdown.breakdown_date or date.today())
    )
    now_dt = datetime.now().replace(microsecond=0)

    uploaded_url, uploaded_public_id = _upload_inline_image_if_present(
        payload.problem_image_data,
        payload.problem_image_url,
    )
    final_image_url = uploaded_url or (
        payload.problem_image_url
        if payload.problem_image_url and not is_base64_image_data_url(payload.problem_image_url)
        else None
    )

    old_public_id: Optional[str] = None
    if existing_rca is not None:
        # Seamless upgrade of an auto-created DRAFT RCA when caller uses POST /api/rca
        rca = existing_rca
        rca.doc_no = payload.doc_no
        rca.rev_no = payload.rev_no
        rca.rev_date = payload.rev_date
        rca.problem_description = effective_problem_desc
        rca.date_of_occurrence = occurrence_date
        rca.found_at = payload.found_at
        rca.found_at_other = payload.found_at_other
        rca.team_members = payload.team_members
        if uploaded_url and uploaded_public_id:
            old_public_id = rca.problem_image_public_id
            rca.problem_image_url = uploaded_url
            rca.problem_image_public_id = uploaded_public_id
        elif final_image_url:
            rca.problem_image_url = final_image_url
        rca.effectiveness_month_1 = payload.effectiveness_month_1
        rca.effectiveness_month_2 = payload.effectiveness_month_2
        rca.effectiveness_month_3 = payload.effectiveness_month_3
        rca.horizontal_deployment = payload.horizontal_deployment
        rca.status = payload.status
        rca.prepared_by_user_id = current_user.user_id
        rca.prepared_by_name = payload.prepared_by_name or current_user.full_name
        rca.prepared_at = now_dt
        rca.verified_by_name = payload.verified_by_name
        rca.approved_by_name = payload.approved_by_name
        rca.updated_at = func.sysdatetime()
        is_existing_draft = True
    else:
        rca_code = _generate_next_rca_code(db, occurrence_date.year)
        rca = MachineRCA(
            rca_code=rca_code,
            breakdown_id=breakdown.breakdown_id,
            doc_no=payload.doc_no,
            rev_no=payload.rev_no,
            rev_date=payload.rev_date,
            problem_description=effective_problem_desc,
            date_of_occurrence=occurrence_date,
            found_at=payload.found_at,
            found_at_other=payload.found_at_other,
            team_members=payload.team_members,
            problem_image_url=final_image_url,
            problem_image_public_id=uploaded_public_id,
            effectiveness_month_1=payload.effectiveness_month_1,
            effectiveness_month_2=payload.effectiveness_month_2,
            effectiveness_month_3=payload.effectiveness_month_3,
            horizontal_deployment=payload.horizontal_deployment,
            status=payload.status,
            prepared_by_user_id=current_user.user_id,
            prepared_by_name=payload.prepared_by_name or current_user.full_name,
            prepared_at=now_dt,
            verified_by_name=payload.verified_by_name,
            approved_by_name=payload.approved_by_name,
        )
        is_existing_draft = False

    try:
        if not is_existing_draft:
            db.add(rca)
            db.flush()  # Populate rca_id inside the single transaction

        _replace_child_sections(
            db,
            rca,
            immediate_actions=payload.immediate_actions,
            why_analysis=payload.why_analysis,
            capa_actions=payload.capa_actions,
            document_checks=payload.document_checks,
            revisions=payload.revisions,
            replace_existing=is_existing_draft,
        )
        _sync_breakdown_status_for_rca(breakdown, rca.status)
        db.commit()
    except HTTPException:
        db.rollback()
        if uploaded_public_id:
            delete_rca_image(uploaded_public_id)
        raise
    except IntegrityError as exc:
        db.rollback()
        if uploaded_public_id:
            delete_rca_image(uploaded_public_id)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Unable to save RCA sheet due to a database constraint conflict ({exc.orig}).",
        )
    except Exception as exc:
        db.rollback()
        if uploaded_public_id:
            delete_rca_image(uploaded_public_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to save RCA sheet: {exc}",
        )

    if old_public_id and old_public_id != uploaded_public_id:
        delete_rca_image(old_public_id)

    loaded = _get_rca_or_404(db, str(rca.rca_id))
    action_label = "saved as draft" if loaded.status == "DRAFT" else "submitted for Admin review"
    return RCAMutationResponse(
        success=True,
        message=f"RCA sheet '{loaded.rca_code}' {action_label} successfully.",
        rca=_serialize_rca(loaded),
    )


# ---------------------------------------------------------------------------
# 2. Upload Problem Sketch / Photo to Cloudinary
# ---------------------------------------------------------------------------


@router.post(
    "/{rca_identifier}/upload-image",
    response_model=RCAImageUploadResponse,
    status_code=status.HTTP_200_OK,
)
async def upload_rca_problem_image(
    rca_identifier: str,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_submit_rca),
) -> RCAImageUploadResponse:
    rca = _get_rca_or_404(db, rca_identifier)

    if rca.status == "CLOSED" and not _is_admin_user(current_user):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"RCA sheet '{rca.rca_code}' is closed and cannot be modified.",
        )

    filename = (file.filename or "").strip()
    content_type = (file.content_type or "").strip().lower()
    if not (
        content_type.startswith("image/")
        or filename.lower().endswith(_ALLOWED_IMAGE_EXTENSIONS)
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid file type. Please upload an image file (PNG, JPG, JPEG, WEBP, GIF, BMP).",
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
            file_bytes=file_bytes,
            filename=filename or None,
            folder="sanko_rca",
        )
    except CloudinaryConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        )
    except CloudinaryUploadError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        )

    old_public_id = rca.problem_image_public_id
    rca.problem_image_url = secure_url
    rca.problem_image_public_id = public_id
    rca.updated_at = func.sysdatetime()

    try:
        db.commit()
    except Exception as exc:
        db.rollback()
        # Best-effort cleanup of newly uploaded image if DB commit fails
        delete_rca_image(public_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Image uploaded to Cloudinary but failed to update RCA record: {exc}",
        )

    if old_public_id and old_public_id != public_id:
        delete_rca_image(old_public_id)

    loaded = _get_rca_or_404(db, str(rca.rca_id))
    return RCAImageUploadResponse(
        success=True,
        message=f"Problem photo uploaded for RCA '{loaded.rca_code}'.",
        rca_id=loaded.rca_id,
        rca_code=loaded.rca_code,
        problem_image_url=secure_url,
        problem_image_public_id=public_id,
        rca=_serialize_rca(loaded),
    )


# ---------------------------------------------------------------------------
# 3. List RCA Sheets (Paginated + Filters)
# ---------------------------------------------------------------------------


@router.get(
    "",
    response_model=RCAListResponse,
    status_code=status.HTTP_200_OK,
)
@router.get(
    "/",
    response_model=RCAListResponse,
    status_code=status.HTTP_200_OK,
    include_in_schema=False,
)
def list_rca_sheets(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    breakdown_id: Optional[str] = Query(default=None),
    found_at: Optional[str] = Query(default=None),
    date_from: Optional[date] = Query(default=None),
    date_to: Optional[date] = Query(default=None),
    search: Optional[str] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    db: Session = Depends(get_db),
    _: User = Depends(_require_view_rca),
) -> RCAListResponse:
    # Only show RCA sheets for breakdowns with handover_at submitted and requires_rca = True (> 30 min)
    query = (
        _base_rca_query(db)
        .join(MachineRCA.breakdown)
        .filter(
            MachineBreakdown.requires_rca == True,
            MachineBreakdown.handover_at.isnot(None),
            or_(
                MachineBreakdown.downtime_minutes > _RCA_THRESHOLD_MINUTES,
                MachineBreakdown.downtime_minutes.is_(None),
            ),
        )
    )

    if status_filter and status_filter.strip() and status_filter.strip().lower() not in {"all", "all status"}:
        normalized_status = _STATUS_QUERY_ALIAS_MAP.get(
            status_filter.strip().lower(),
            status_filter.strip().upper(),
        )
        query = query.filter(MachineRCA.status == normalized_status)

    if breakdown_id and breakdown_id.strip():
        bd_cleaned = breakdown_id.strip()
        if bd_cleaned.isdigit():
            query = query.filter(MachineRCA.breakdown_id == int(bd_cleaned))
        else:
            query = query.filter(
                func.lower(MachineBreakdown.breakdown_code) == bd_cleaned.lower()
            )

    if found_at and found_at.strip() and found_at.strip().lower() != "all":
        query = query.filter(
            func.upper(MachineRCA.found_at) == found_at.strip().upper()
        )

    if date_from is not None:
        query = query.filter(MachineRCA.date_of_occurrence >= date_from)

    if date_to is not None:
        query = query.filter(MachineRCA.date_of_occurrence <= date_to)

    if search and search.strip():
        term = f"%{search.strip().lower()}%"
        query = query.outerjoin(MachineBreakdown.machine).filter(
            or_(
                func.lower(MachineRCA.rca_code).like(term),
                func.lower(MachineRCA.problem_description).like(term),
                func.lower(MachineRCA.team_members).like(term),
                func.lower(MachineRCA.prepared_by_name).like(term),
                func.lower(MachineBreakdown.breakdown_code).like(term),
                func.lower(MachineList.MachineName).like(term),
            )
        )

    all_candidate_rows = (
        query.order_by(MachineRCA.created_at.desc(), MachineRCA.rca_id.desc()).all()
    )
    eligible_rows = [r for r in all_candidate_rows if _is_breakdown_rca_eligible(r.breakdown)]

    total = len(eligible_rows)
    total_pages = math.ceil(total / page_size) if total > 0 else 1
    offset = (page - 1) * page_size
    rows = eligible_rows[offset : offset + page_size]

    return RCAListResponse(
        success=True,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
        rca_list=[_serialize_rca(r) for r in rows],
    )


# ---------------------------------------------------------------------------
# 4. Get RCA by Breakdown ID / Code (Declared BEFORE /{rca_identifier})
# ---------------------------------------------------------------------------


@router.get(
    "/by-breakdown/{breakdown_identifier}",
    response_model=RCASingleResponse,
    status_code=status.HTTP_200_OK,
)
def get_rca_by_breakdown(
    breakdown_identifier: str,
    db: Session = Depends(get_db),
    _: User = Depends(_require_view_rca),
) -> RCASingleResponse:
    breakdown = _resolve_breakdown_or_404(db, breakdown_identifier)
    if not _is_breakdown_rca_eligible(breakdown):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                f"No RCA sheet available for breakdown '{breakdown.breakdown_code}' "
                "(handover downtime <= 30 minutes or handover not submitted)."
            ),
        )
    record = (
        _base_rca_query(db)
        .filter(MachineRCA.breakdown_id == breakdown.breakdown_id)
        .first()
    )
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No RCA sheet found for breakdown '{breakdown.breakdown_code}'.",
        )
    return RCASingleResponse(success=True, rca=_serialize_rca(record))


# ---------------------------------------------------------------------------
# 5. Get Single RCA Sheet by rca_id or rca_code
# ---------------------------------------------------------------------------


@router.get(
    "/{rca_identifier}",
    response_model=RCASingleResponse,
    status_code=status.HTTP_200_OK,
)
def get_rca_detail(
    rca_identifier: str,
    db: Session = Depends(get_db),
    _: User = Depends(_require_view_rca),
) -> RCASingleResponse:
    record = _get_rca_or_404(db, rca_identifier)
    if not _is_breakdown_rca_eligible(record.breakdown):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                f"RCA sheet '{record.rca_code}' is not available because the linked breakdown "
                "does not exceed 30 minutes based on handover time."
            ),
        )
    return RCASingleResponse(success=True, rca=_serialize_rca(record))


# ---------------------------------------------------------------------------
# 6. Update Draft / Rejected / Pending RCA Sheet (Header + Transactional Child Sync)
# ---------------------------------------------------------------------------


@router.put(
    "/{rca_identifier}",
    response_model=RCAMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.patch(
    "/{rca_identifier}",
    response_model=RCAMutationResponse,
    status_code=status.HTTP_200_OK,
)
def update_rca(
    rca_identifier: str,
    payload: RCAUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_submit_rca),
) -> RCAMutationResponse:
    rca = _get_rca_or_404(db, rca_identifier)

    if rca.status == "CLOSED":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"RCA sheet '{rca.rca_code}' is closed and cannot be edited.",
        )

    if payload.status in {"CLOSED", "REJECTED"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Cannot set status to {payload.status} via PUT/PATCH /api/rca/{{id}}. "
                "Use the Admin close or reject endpoint."
            ),
        )

    was_rejected = rca.status == "REJECTED"
    fields_set = payload.model_fields_set
    header_fields = (
        "doc_no",
        "rev_no",
        "rev_date",
        "problem_description",
        "date_of_occurrence",
        "found_at",
        "found_at_other",
        "team_members",
        "effectiveness_month_1",
        "effectiveness_month_2",
        "effectiveness_month_3",
        "horizontal_deployment",
        "status",
        "prepared_by_name",
        "verified_by_name",
        "approved_by_name",
    )
    for field_name in header_fields:
        if field_name in fields_set:
            val = getattr(payload, field_name)
            if field_name in {"doc_no", "rev_no", "problem_description", "date_of_occurrence", "found_at", "status"} and val is None:
                continue
            setattr(rca, field_name, val)

    # When resubmitting a rejected RCA to PENDING_REVIEW, refresh prepared metadata
    if was_rejected and rca.status == "PENDING_REVIEW":
        rca.prepared_by_user_id = current_user.user_id
        if not rca.prepared_by_name:
            rca.prepared_by_name = current_user.full_name
        rca.prepared_at = datetime.now().replace(microsecond=0)

    uploaded_url, uploaded_public_id = _upload_inline_image_if_present(
        payload.problem_image_data,
        payload.problem_image_url,
    )
    old_public_id: Optional[str] = None
    if uploaded_url and uploaded_public_id:
        old_public_id = rca.problem_image_public_id
        rca.problem_image_url = uploaded_url
        rca.problem_image_public_id = uploaded_public_id

    rca.updated_at = func.sysdatetime()

    try:
        _replace_child_sections(
            db,
            rca,
            immediate_actions=payload.immediate_actions if "immediate_actions" in fields_set else None,
            why_analysis=payload.why_analysis if "why_analysis" in fields_set else None,
            capa_actions=payload.capa_actions if "capa_actions" in fields_set else None,
            document_checks=payload.document_checks if "document_checks" in fields_set else None,
            revisions=payload.revisions if "revisions" in fields_set else None,
            replace_existing=True,
        )

        if rca.breakdown is not None:
            _sync_breakdown_status_for_rca(rca.breakdown, rca.status)

        db.commit()
    except HTTPException:
        db.rollback()
        if uploaded_public_id:
            delete_rca_image(uploaded_public_id)
        raise
    except IntegrityError as exc:
        db.rollback()
        if uploaded_public_id:
            delete_rca_image(uploaded_public_id)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Unable to update RCA sheet due to a database constraint conflict ({exc.orig}).",
        )
    except Exception as exc:
        db.rollback()
        if uploaded_public_id:
            delete_rca_image(uploaded_public_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to update RCA sheet: {exc}",
        )

    if old_public_id and old_public_id != uploaded_public_id:
        delete_rca_image(old_public_id)

    loaded = _get_rca_or_404(db, str(rca.rca_id))
    return RCAMutationResponse(
        success=True,
        message=f"RCA sheet '{loaded.rca_code}' updated successfully.",
        rca=_serialize_rca(loaded),
    )


# ---------------------------------------------------------------------------
# 6b. Submit / Resubmit Draft or Rejected RCA Sheet (Maintenance Engineer)
# ---------------------------------------------------------------------------


@router.post(
    "/{rca_identifier}/submit",
    response_model=RCAMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.put(
    "/{rca_identifier}/submit",
    response_model=RCAMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.patch(
    "/{rca_identifier}/submit",
    response_model=RCAMutationResponse,
    status_code=status.HTTP_200_OK,
)
def submit_or_resubmit_rca(
    rca_identifier: str,
    payload: Optional[RCASubmitRequest] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_submit_rca),
) -> RCAMutationResponse:
    rca = _get_rca_or_404(db, rca_identifier)

    if rca.status == "CLOSED":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"RCA sheet '{rca.rca_code}' is already closed and cannot be resubmitted.",
        )

    if rca.status not in {"DRAFT", "REJECTED"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"RCA sheet '{rca.rca_code}' is currently '{rca.status}'. "
                "Only DRAFT or REJECTED RCA sheets can be submitted/resubmitted."
            ),
        )

    was_rejected = rca.status == "REJECTED"
    rca.status = "PENDING_REVIEW"
    rca.prepared_by_user_id = current_user.user_id
    if payload is not None and payload.prepared_by_name:
        rca.prepared_by_name = payload.prepared_by_name
    elif not rca.prepared_by_name:
        rca.prepared_by_name = current_user.full_name
    rca.prepared_at = datetime.now().replace(microsecond=0)
    rca.updated_at = func.sysdatetime()

    if rca.breakdown is not None:
        _sync_breakdown_status_for_rca(rca.breakdown, rca.status)

    try:
        db.commit()
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to submit RCA sheet: {exc}",
        )

    loaded = _get_rca_or_404(db, str(rca.rca_id))
    action_label = "resubmitted for Admin re-verification" if was_rejected else "submitted for Admin review"
    return RCAMutationResponse(
        success=True,
        message=f"RCA sheet '{loaded.rca_code}' {action_label} successfully.",
        rca=_serialize_rca(loaded),
    )


# ---------------------------------------------------------------------------
# 7. HOD Verification / QA Approval Sign-Off
# ---------------------------------------------------------------------------


@router.put(
    "/{rca_identifier}/verify",
    response_model=RCAMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.patch(
    "/{rca_identifier}/verify",
    response_model=RCAMutationResponse,
    status_code=status.HTTP_200_OK,
)
def verify_or_approve_rca(
    rca_identifier: str,
    payload: RCAVerifyRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> RCAMutationResponse:
    if not _can_verify_rca(db, current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to verify or approve this RCA sheet.",
        )

    rca = _get_rca_or_404(db, rca_identifier)
    if rca.status == "CLOSED":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"RCA sheet '{rca.rca_code}' is already closed.",
        )
    if rca.status == "REJECTED":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"RCA sheet '{rca.rca_code}' is currently REJECTED. "
                "Wait for the Maintenance Engineer to edit and resubmit it."
            ),
        )

    now_dt = datetime.now().replace(microsecond=0)
    do_verify = False
    do_approve = False

    if payload.stage == "verify":
        do_verify = True
    elif payload.stage == "approve":
        do_approve = True
    elif payload.stage == "both":
        do_verify = True
        do_approve = True
    else:
        if payload.mark_verified is True or payload.verified_by_name is not None:
            do_verify = True
        if payload.mark_approved is True or payload.approved_by_name is not None:
            do_approve = True
        if not do_verify and not do_approve:
            if rca.verified_at is None:
                do_verify = True
            else:
                do_approve = True

    actions_taken: list[str] = []
    if do_verify:
        rca.verified_by_user_id = current_user.user_id
        rca.verified_by_name = payload.verified_by_name or current_user.full_name
        rca.verified_at = now_dt
        actions_taken.append("verified (HOD)")

    if do_approve:
        rca.approved_by_user_id = current_user.user_id
        rca.approved_by_name = payload.approved_by_name or current_user.full_name
        rca.approved_at = now_dt
        actions_taken.append("approved (QA)")

    rca.updated_at = func.sysdatetime()
    db.commit()

    loaded = _get_rca_or_404(db, str(rca.rca_id))
    return RCAMutationResponse(
        success=True,
        message=f"RCA sheet '{loaded.rca_code}' {' and '.join(actions_taken)} successfully.",
        rca=_serialize_rca(loaded),
    )


# ---------------------------------------------------------------------------
# 8. Admin Review & Closure (Syncs Linked MachineBreakdowns Row -> Closed)
# ---------------------------------------------------------------------------


@router.put(
    "/{rca_identifier}/close",
    response_model=RCAMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.patch(
    "/{rca_identifier}/close",
    response_model=RCAMutationResponse,
    status_code=status.HTTP_200_OK,
)
def close_rca(
    rca_identifier: str,
    payload: RCACloseRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> RCAMutationResponse:
    if not _is_admin_user(current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only an Admin can review and close an RCA sheet.",
        )

    rca = _get_rca_or_404(db, rca_identifier)

    if rca.status == "CLOSED":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"RCA sheet '{rca.rca_code}' is already closed.",
        )

    if rca.status == "DRAFT":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"RCA sheet '{rca.rca_code}' is still in DRAFT status. "
                "Submit the RCA sheet before Admin closure."
            ),
        )

    if rca.status == "REJECTED":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"RCA sheet '{rca.rca_code}' is currently REJECTED. "
                "The Maintenance Engineer must edit and resubmit it before Admin closure."
            ),
        )

    closed_at = (
        payload.closed_at.replace(tzinfo=None, microsecond=0)
        if payload.closed_at is not None
        else datetime.now().replace(microsecond=0)
    )
    final_remarks = (
        payload.admin_remarks
        or rca.admin_remarks
        or "Root cause analysis and corrective/preventive actions verified. Approved by Admin."
    )

    rca.status = "CLOSED"
    rca.closed_by_user_id = current_user.user_id
    rca.closed_at = closed_at
    rca.admin_remarks = final_remarks

    if payload.verified_by_name is not None:
        rca.verified_by_user_id = rca.verified_by_user_id or current_user.user_id
        rca.verified_by_name = payload.verified_by_name
        rca.verified_at = rca.verified_at or closed_at

    if payload.approved_by_name is not None:
        rca.approved_by_user_id = rca.approved_by_user_id or current_user.user_id
        rca.approved_by_name = payload.approved_by_name
        rca.approved_at = rca.approved_at or closed_at

    rca.updated_at = func.sysdatetime()

    # Do NOT close the breakdown when Admin closes the RCA — unlock Production Engineer final sign-off instead
    breakdown = (
        db.query(MachineBreakdown)
        .filter(MachineBreakdown.breakdown_id == rca.breakdown_id)
        .first()
    )
    if breakdown is not None and breakdown.status != "Closed":
        if breakdown.status != "Pending Engineer Update":
            breakdown.status = "Pending Prod Eng Sign-off"
        breakdown.admin_remarks = final_remarks
        breakdown.updated_at = func.sysdatetime()

    try:
        db.commit()
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to close RCA sheet: {exc}",
        )

    loaded = _get_rca_or_404(db, str(rca.rca_id))
    bd_label = loaded.breakdown.breakdown_code if loaded.breakdown else str(loaded.breakdown_id)
    return RCAMutationResponse(
        success=True,
        message=(
            f"RCA sheet '{loaded.rca_code}' approved & closed. "
            f"Breakdown '{bd_label}' is now ready for Production Engineer final sign-off."
        ),
        rca=_serialize_rca(loaded),
    )


# ---------------------------------------------------------------------------
# 9. Admin Reject Action (PENDING_REVIEW -> REJECTED; Breakdown -> Pending RCA)
# ---------------------------------------------------------------------------


@router.post(
    "/{rca_identifier}/reject",
    response_model=RCAMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.put(
    "/{rca_identifier}/reject",
    response_model=RCAMutationResponse,
    status_code=status.HTTP_200_OK,
)
@router.patch(
    "/{rca_identifier}/reject",
    response_model=RCAMutationResponse,
    status_code=status.HTTP_200_OK,
)
def reject_rca(
    rca_identifier: str,
    payload: Optional[RCARejectRequest] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> RCAMutationResponse:
    if not _is_admin_user(current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only an Admin can reject an RCA sheet.",
        )

    rca = _get_rca_or_404(db, rca_identifier)

    if rca.status == "CLOSED":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"RCA sheet '{rca.rca_code}' is already closed and cannot be rejected.",
        )

    if rca.status == "DRAFT":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"RCA sheet '{rca.rca_code}' is still in DRAFT status. "
                "Only submitted (PENDING_REVIEW) RCA sheets can be rejected."
            ),
        )

    if rca.status == "REJECTED":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"RCA sheet '{rca.rca_code}' is already rejected and awaiting Engineer resubmission.",
        )

    final_remarks = (
        (payload.admin_remarks if payload is not None else None)
        or "Rejected by Admin."
    )

    rca.status = "REJECTED"
    rca.admin_remarks = final_remarks
    # Clear prior verification/approval/closure sign-off stamps so resubmission starts fresh
    rca.verified_by_user_id = None
    rca.verified_by_name = None
    rca.verified_at = None
    rca.approved_by_user_id = None
    rca.approved_by_name = None
    rca.approved_at = None
    rca.closed_by_user_id = None
    rca.closed_at = None
    rca.updated_at = func.sysdatetime()

    # Keep linked breakdown open (Pending RCA) — do NOT close the breakdown
    breakdown = (
        db.query(MachineBreakdown)
        .filter(MachineBreakdown.breakdown_id == rca.breakdown_id)
        .first()
    )
    if breakdown is not None and breakdown.status != "Closed":
        if breakdown.status != "Pending Engineer Update":
            breakdown.status = "Pending RCA"
        breakdown.admin_remarks = final_remarks
        breakdown.updated_at = func.sysdatetime()

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        err_text = str(exc.orig or exc)
        if "CHK_MachineRCA_status" in err_text or "CHECK constraint" in err_text:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=(
                    "Database CHECK constraint 'CHK_MachineRCA_status' on dbo.MachineRCA "
                    "does not yet allow status 'REJECTED'. Please run the ALTER TABLE script "
                    "to include 'REJECTED' in CHK_MachineRCA_status."
                ),
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Unable to reject RCA sheet due to a database constraint conflict ({err_text}).",
        )
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to reject RCA sheet: {exc}",
        )

    loaded = _get_rca_or_404(db, str(rca.rca_id))
    bd_label = loaded.breakdown.breakdown_code if loaded.breakdown else str(loaded.breakdown_id)
    return RCAMutationResponse(
        success=True,
        message=(
            f"RCA sheet '{loaded.rca_code}' rejected by Admin. "
            f"Breakdown '{bd_label}' remains open (Pending RCA) for Maintenance Engineer revision and resubmission."
        ),
        rca=_serialize_rca(loaded),
    )
