from datetime import date, datetime
import re
from typing import Any, Literal, Optional, Union

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator, model_validator

FoundAtType = Literal["INCOMING", "INPROCESS", "FINAL", "CUSTOMER", "OTHERS"]
RCAStatusType = Literal["DRAFT", "PENDING_REVIEW", "OPEN", "REJECTED", "CLOSED"]
WhyAnalysisType = Literal["OCCURRENCE", "OUTFLOW"]
DocCheckStatusType = Literal["OPEN", "CLOSED", "NA"]

_FOUND_AT_VALUES = {"INCOMING", "INPROCESS", "FINAL", "CUSTOMER", "OTHERS"}
_DOC_STATUS_VALUES = {"OPEN", "CLOSED", "NA"}

_STATUS_ALIAS_MAP = {
    "draft": "DRAFT",
    "pending_review": "PENDING_REVIEW",
    "pending review": "PENDING_REVIEW",
    "pending admin review": "PENDING_REVIEW",
    "pending_admin_review": "PENDING_REVIEW",
    "submitted": "PENDING_REVIEW",
    "submit": "PENDING_REVIEW",
    "resubmit": "PENDING_REVIEW",
    "open": "OPEN",
    "rejected": "REJECTED",
    "reject": "REJECTED",
    "closed": "CLOSED",
}

_DATE_FORMATS = (
    "%Y-%m-%d",
    "%d.%m.%Y",
    "%d-%m-%Y",
    "%d/%m/%Y",
    "%Y/%m/%d",
    "%d.%m.%y",
    "%d-%m-%y",
    "%d/%m/%y",
)


def _clean_text(value: Any, max_length: Optional[int] = None) -> Optional[str]:
    if value is None:
        return None
    cleaned = str(value).strip()
    if not cleaned:
        return None
    if max_length is not None and len(cleaned) > max_length:
        cleaned = cleaned[:max_length]
    return cleaned


def _strip_doc_prefix(value: Any, prefixes: tuple[str, ...], max_length: int) -> Optional[str]:
    cleaned = _clean_text(value)
    if not cleaned:
        return None
    for prefix in prefixes:
        cleaned = re.sub(prefix, "", cleaned, flags=re.IGNORECASE).strip()
    if not cleaned:
        return None
    return cleaned[:max_length]


def _parse_optional_date(value: Any) -> Optional[date]:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text_val = str(value).strip()
    if not text_val:
        return None
    # Strip optional frontend label prefix like "Rev. Date- 18.09.2026"
    text_val = re.sub(r"^rev\.?\s*date\s*[-:]\s*", "", text_val, flags=re.IGNORECASE).strip()
    if not text_val:
        return None
    if "T" in text_val:
        text_val = text_val.split("T", 1)[0]
    elif " " in text_val:
        text_val = text_val.split(" ", 1)[0]
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text_val, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Invalid date format: '{value}'. Expected YYYY-MM-DD or DD.MM.YYYY.")


def _parse_optional_int(value: Any) -> Optional[int]:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError("Invalid integer value.")
    if isinstance(value, int):
        return value
    cleaned = str(value).strip()
    if not cleaned:
        return None
    try:
        return int(cleaned)
    except ValueError as exc:
        raise ValueError(f"Invalid integer value: '{value}'.") from exc


def _normalize_found_at(value: Any) -> str:
    if value is None:
        return "INPROCESS"
    if isinstance(value, dict):
        # Support frontend ProblemAnalysisSheet checkbox map: {INCOMING: bool, ...}
        for key in ("INPROCESS", "INCOMING", "FINAL", "CUSTOMER", "OTHERS"):
            for raw_k, raw_v in value.items():
                if str(raw_k).strip().upper() == key and bool(raw_v):
                    return key
        return "INPROCESS"
    cleaned = str(value).strip().upper().replace(" ", "").replace("-", "").replace("_", "")
    if cleaned in _FOUND_AT_VALUES:
        return cleaned
    if cleaned == "OTHER":
        return "OTHERS"
    raise ValueError(
        "found_at must be one of: INCOMING, INPROCESS, FINAL, CUSTOMER, OTHERS."
    )


def _normalize_rca_status(value: Any, *, default: str = "PENDING_REVIEW") -> str:
    if value is None or str(value).strip() == "":
        return default
    key = str(value).strip().lower()
    if key in _STATUS_ALIAS_MAP:
        return _STATUS_ALIAS_MAP[key]
    raise ValueError("status must be one of: DRAFT, PENDING_REVIEW, OPEN, REJECTED, CLOSED.")


def _normalize_doc_status(value: Any) -> str:
    if value is None or str(value).strip() == "":
        return "OPEN"
    cleaned = str(value).strip().upper()
    if cleaned in {"N/A", "NOT APPLICABLE", "NA", "-"}:
        return "NA"
    if cleaned in {"CLOSE", "CLOSED", "DONE", "COMPLETED", "OK"}:
        return "CLOSED"
    if cleaned in {"OPEN", "PENDING", "IN PROGRESS"}:
        return "OPEN"
    raise ValueError("Document check status must be one of: OPEN, CLOSED, NA.")


def _normalize_why_analysis_input(value: Any) -> list[dict[str, Any]]:
    """Accept either list[WhyAnalysisItemIn] or frontend fiveWhy {occurrence: [...], outflow: [...]}."""
    if value is None:
        return []
    if isinstance(value, dict):
        items: list[dict[str, Any]] = []
        for raw_key, analysis_type in (("occurrence", "OCCURRENCE"), ("outflow", "OUTFLOW")):
            entries = value.get(raw_key) or value.get(analysis_type) or []
            if isinstance(entries, list):
                for idx, reason in enumerate(entries[:5], start=1):
                    cleaned = _clean_text(reason)
                    if cleaned is not None:
                        items.append(
                            {
                                "analysis_type": analysis_type,
                                "why_level": idx,
                                "reason_text": cleaned,
                            }
                        )
        return items
    if isinstance(value, list):
        return value
    raise ValueError("why_analysis must be a list of items or a {occurrence, outflow} object.")


# ---------------------------------------------------------------------------
# Child Section Input Schemas
# ---------------------------------------------------------------------------


class RCAImmediateActionIn(BaseModel):
    s_no: Optional[int] = Field(
        default=None,
        ge=1,
        validation_alias=AliasChoices("s_no", "sno", "sNo"),
    )
    immediate_action: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("immediate_action", "immediateAction", "action"),
    )
    responsibility: Optional[str] = Field(
        default=None,
        max_length=150,
        validation_alias=AliasChoices("responsibility", "Responsibility"),
    )
    action_date: Optional[date] = Field(
        default=None,
        validation_alias=AliasChoices("action_date", "actionDate", "date"),
    )

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @field_validator("s_no", mode="before")
    @classmethod
    def validate_s_no(cls, value: Any) -> Optional[int]:
        return _parse_optional_int(value)

    @field_validator("immediate_action", mode="before")
    @classmethod
    def validate_action(cls, value: Any) -> Optional[str]:
        return _clean_text(value)

    @field_validator("responsibility", mode="before")
    @classmethod
    def validate_resp(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=150)

    @field_validator("action_date", mode="before")
    @classmethod
    def validate_date(cls, value: Any) -> Optional[date]:
        return _parse_optional_date(value)


class RCAWhyAnalysisIn(BaseModel):
    analysis_type: WhyAnalysisType = Field(
        ...,
        validation_alias=AliasChoices("analysis_type", "analysisType", "type"),
    )
    why_level: int = Field(
        ...,
        ge=1,
        le=5,
        validation_alias=AliasChoices("why_level", "whyLevel", "level"),
    )
    reason_text: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("reason_text", "reasonText", "reason", "text"),
    )

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @field_validator("analysis_type", mode="before")
    @classmethod
    def validate_type(cls, value: Any) -> str:
        cleaned = str(value or "").strip().upper()
        if cleaned not in {"OCCURRENCE", "OUTFLOW"}:
            raise ValueError("analysis_type must be OCCURRENCE or OUTFLOW.")
        return cleaned

    @field_validator("why_level", mode="before")
    @classmethod
    def validate_level(cls, value: Any) -> int:
        parsed = _parse_optional_int(value)
        if parsed is None or not (1 <= parsed <= 5):
            raise ValueError("why_level must be between 1 and 5.")
        return parsed

    @field_validator("reason_text", mode="before")
    @classmethod
    def validate_reason(cls, value: Any) -> Optional[str]:
        return _clean_text(value)


class RCACapaActionIn(BaseModel):
    s_no: Optional[int] = Field(
        default=None,
        ge=1,
        validation_alias=AliasChoices("s_no", "sno", "sNo"),
    )
    capa_description: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("capa_description", "capaDescription", "action", "description"),
    )
    responsibility: Optional[str] = Field(
        default=None,
        max_length=150,
        validation_alias=AliasChoices("responsibility", "Responsibility"),
    )
    target_date: Optional[date] = Field(
        default=None,
        validation_alias=AliasChoices("target_date", "targetDate", "date"),
    )

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @field_validator("s_no", mode="before")
    @classmethod
    def validate_s_no(cls, value: Any) -> Optional[int]:
        return _parse_optional_int(value)

    @field_validator("capa_description", mode="before")
    @classmethod
    def validate_desc(cls, value: Any) -> Optional[str]:
        return _clean_text(value)

    @field_validator("responsibility", mode="before")
    @classmethod
    def validate_resp(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=150)

    @field_validator("target_date", mode="before")
    @classmethod
    def validate_date(cls, value: Any) -> Optional[date]:
        return _parse_optional_date(value)


class RCADocumentCheckIn(BaseModel):
    document_name: Optional[str] = Field(
        default=None,
        max_length=100,
        validation_alias=AliasChoices("document_name", "documentName", "processDocument", "process_document"),
    )
    standardization_desc: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("standardization_desc", "standardizationDesc", "description"),
    )
    target_date: Optional[date] = Field(
        default=None,
        validation_alias=AliasChoices("target_date", "targetDate", "date"),
    )
    status: DocCheckStatusType = Field(
        default="OPEN",
        validation_alias=AliasChoices("status", "Status"),
    )

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @field_validator("document_name", mode="before")
    @classmethod
    def validate_doc_name(cls, value: Any) -> Optional[str]:
        cleaned = _clean_text(value, max_length=100)
        if cleaned and cleaned.replace(" ", "").upper() == "SOP/WI":
            return "SOP/WI"
        return cleaned

    @field_validator("standardization_desc", mode="before")
    @classmethod
    def validate_desc(cls, value: Any) -> Optional[str]:
        return _clean_text(value)

    @field_validator("target_date", mode="before")
    @classmethod
    def validate_date(cls, value: Any) -> Optional[date]:
        return _parse_optional_date(value)

    @field_validator("status", mode="before")
    @classmethod
    def validate_status(cls, value: Any) -> str:
        return _normalize_doc_status(value)


class RCARevisionIn(BaseModel):
    revision_no: Optional[str] = Field(
        default=None,
        max_length=20,
        validation_alias=AliasChoices("revision_no", "revisionNo"),
    )
    revision_details: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("revision_details", "revisionDetails"),
    )
    revision_date: Optional[date] = Field(
        default=None,
        validation_alias=AliasChoices("revision_date", "revisionDate"),
    )
    revised_by: Optional[str] = Field(
        default=None,
        max_length=150,
        validation_alias=AliasChoices("revised_by", "revisedBy"),
    )
    approved_by: Optional[str] = Field(
        default=None,
        max_length=150,
        validation_alias=AliasChoices("approved_by", "approvedBy"),
    )

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @field_validator("revision_no", mode="before")
    @classmethod
    def validate_rev_no(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=20)

    @field_validator("revision_details", mode="before")
    @classmethod
    def validate_details(cls, value: Any) -> Optional[str]:
        return _clean_text(value)

    @field_validator("revision_date", mode="before")
    @classmethod
    def validate_date(cls, value: Any) -> Optional[date]:
        return _parse_optional_date(value)

    @field_validator("revised_by", "approved_by", mode="before")
    @classmethod
    def validate_names(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=150)


# ---------------------------------------------------------------------------
# Parent RCA Input Schemas (Create, Update, Verify, Close)
# ---------------------------------------------------------------------------


def _flatten_problem_analysis_sheet(data: Any) -> Any:
    """Support payloads that nest fields inside `problemAnalysisSheet` / `problem_analysis_sheet`."""
    if not isinstance(data, dict):
        return data
    nested = data.get("problemAnalysisSheet") or data.get("problem_analysis_sheet")
    if not isinstance(nested, dict):
        return data

    merged = dict(data)
    header_map = {
        "docNo": "doc_no",
        "revNo": "rev_no",
        "revDate": "rev_date",
        "problemDescription": "problem_description",
        "dateOfOccurrence": "date_of_occurrence",
        "foundAt": "found_at",
        "foundAtOther": "found_at_other",
        "teamMembers": "team_members",
        "horizontalDeployment": "horizontal_deployment",
        "preparedBy": "prepared_by_name",
        "verifiedByHod": "verified_by_name",
        "approvedByQaHod": "approved_by_name",
        "immediateActions": "immediate_actions",
        "fiveWhy": "why_analysis",
        "capaActions": "capa_actions",
        "verificationCheckpoints": "document_checks",
    }
    for src_key, dst_key in header_map.items():
        if src_key in nested and dst_key not in merged and src_key not in merged:
            merged[dst_key] = nested[src_key]

    eff = nested.get("effectivenessCheck")
    if isinstance(eff, dict):
        if "effectiveness_month_1" not in merged and "month1" in eff:
            merged["effectiveness_month_1"] = eff["month1"]
        if "effectiveness_month_2" not in merged and "month2" in eff:
            merged["effectiveness_month_2"] = eff["month2"]
        if "effectiveness_month_3" not in merged and "month3" in eff:
            merged["effectiveness_month_3"] = eff["month3"]

    if "revisions" not in merged:
        rev_rows = []
        for k in ("revisionRowYellow", "revisionRowCurrent"):
            row = nested.get(k)
            if isinstance(row, dict) and (
                _clean_text(row.get("revisionNo")) or _clean_text(row.get("revisionDetails"))
            ):
                rev_rows.append(row)
        if rev_rows:
            merged["revisions"] = rev_rows

    # Preserve inline photo data URLs / URLs from ProblemAnalysisSheet (photoLeftUrl / photoRightUrl)
    if "problem_image_data" not in merged and "problemImageData" not in merged:
        photo_left = _clean_text(nested.get("photoLeftUrl"))
        photo_right = _clean_text(nested.get("photoRightUrl"))
        # Prefer a freshly uploaded base64 data URL (left first, then right)
        if photo_left and photo_left.lower().startswith("data:image/"):
            merged["problem_image_data"] = photo_left
        elif photo_right and photo_right.lower().startswith("data:image/"):
            merged["problem_image_data"] = photo_right
        elif photo_left and "problem_image_url" not in merged and "problemImageUrl" not in merged:
            merged["problem_image_url"] = photo_left
        elif photo_right and "problem_image_url" not in merged and "problemImageUrl" not in merged:
            merged["problem_image_url"] = photo_right

    return merged


class RCACreate(BaseModel):
    breakdown_id: Union[int, str] = Field(
        ...,
        validation_alias=AliasChoices("breakdown_id", "breakdownId"),
    )
    doc_no: str = Field(
        default="STD/QA/F13",
        max_length=50,
        validation_alias=AliasChoices("doc_no", "docNo"),
    )
    rev_no: str = Field(
        default="01",
        max_length=20,
        validation_alias=AliasChoices("rev_no", "revNo"),
    )
    rev_date: Optional[date] = Field(
        default=None,
        validation_alias=AliasChoices("rev_date", "revDate"),
    )
    problem_description: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("problem_description", "problemDescription"),
    )
    date_of_occurrence: Optional[date] = Field(
        default=None,
        validation_alias=AliasChoices("date_of_occurrence", "dateOfOccurrence"),
    )
    found_at: FoundAtType = Field(
        default="INPROCESS",
        validation_alias=AliasChoices("found_at", "foundAt"),
    )
    found_at_other: Optional[str] = Field(
        default=None,
        max_length=200,
        validation_alias=AliasChoices("found_at_other", "foundAtOther"),
    )
    team_members: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("team_members", "teamMembers"),
    )
    problem_image_data: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices(
            "problem_image_data",
            "problemImageData",
            "problem_image_base64",
            "problemImageBase64",
            "problem_image",
            "problemImage",
            "photoLeftUrl",
            "photo_left_url",
            "photoRightUrl",
            "photo_right_url",
        ),
    )
    problem_image_url: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("problem_image_url", "problemImageUrl"),
    )
    effectiveness_month_1: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("effectiveness_month_1", "effectivenessMonth1"),
    )
    effectiveness_month_2: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("effectiveness_month_2", "effectivenessMonth2"),
    )
    effectiveness_month_3: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("effectiveness_month_3", "effectivenessMonth3"),
    )
    horizontal_deployment: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("horizontal_deployment", "horizontalDeployment"),
    )
    status: RCAStatusType = Field(
        default="PENDING_REVIEW",
        validation_alias=AliasChoices("status", "Status"),
    )
    prepared_by_name: Optional[str] = Field(
        default=None,
        max_length=150,
        validation_alias=AliasChoices("prepared_by_name", "preparedByName", "preparedBy"),
    )
    verified_by_name: Optional[str] = Field(
        default=None,
        max_length=150,
        validation_alias=AliasChoices("verified_by_name", "verifiedByName", "verifiedByHod"),
    )
    approved_by_name: Optional[str] = Field(
        default=None,
        max_length=150,
        validation_alias=AliasChoices("approved_by_name", "approvedByName", "approvedByQaHod"),
    )

    immediate_actions: list[RCAImmediateActionIn] = Field(
        default_factory=list,
        validation_alias=AliasChoices("immediate_actions", "immediateActions"),
    )
    why_analysis: list[RCAWhyAnalysisIn] = Field(
        default_factory=list,
        validation_alias=AliasChoices("why_analysis", "whyAnalysis", "fiveWhy"),
    )
    capa_actions: list[RCACapaActionIn] = Field(
        default_factory=list,
        validation_alias=AliasChoices("capa_actions", "capaActions"),
    )
    document_checks: list[RCADocumentCheckIn] = Field(
        default_factory=list,
        validation_alias=AliasChoices("document_checks", "documentChecks", "verificationCheckpoints"),
    )
    revisions: list[RCARevisionIn] = Field(
        default_factory=list,
        validation_alias=AliasChoices("revisions", "Revisions"),
    )

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @model_validator(mode="before")
    @classmethod
    def merge_sheet_payload(cls, data: Any) -> Any:
        return _flatten_problem_analysis_sheet(data)

    @field_validator("doc_no", mode="before")
    @classmethod
    def validate_doc_no(cls, value: Any) -> str:
        cleaned = _strip_doc_prefix(value, (r"^doc\.?\s*no\.?\s*[-:]\s*",), 50)
        return cleaned or "STD/QA/F13"

    @field_validator("rev_no", mode="before")
    @classmethod
    def validate_rev_no(cls, value: Any) -> str:
        cleaned = _strip_doc_prefix(value, (r"^rev\.?\s*no\.?\s*[-:]\s*",), 20)
        return cleaned or "01"

    @field_validator("rev_date", "date_of_occurrence", mode="before")
    @classmethod
    def validate_dates(cls, value: Any) -> Optional[date]:
        return _parse_optional_date(value)

    @field_validator("problem_description", mode="before")
    @classmethod
    def validate_problem_desc(cls, value: Any) -> Optional[str]:
        return _clean_text(value)

    @field_validator("found_at", mode="before")
    @classmethod
    def validate_found_at(cls, value: Any) -> str:
        return _normalize_found_at(value)

    @field_validator("status", mode="before")
    @classmethod
    def validate_status(cls, value: Any) -> str:
        return _normalize_rca_status(value, default="PENDING_REVIEW")

    @field_validator("found_at_other", mode="before")
    @classmethod
    def validate_found_at_other(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=200)

    @field_validator(
        "team_members",
        "problem_image_data",
        "problem_image_url",
        "effectiveness_month_1",
        "effectiveness_month_2",
        "effectiveness_month_3",
        "horizontal_deployment",
        mode="before",
    )
    @classmethod
    def validate_optional_texts(cls, value: Any) -> Optional[str]:
        return _clean_text(value)

    @field_validator("prepared_by_name", "verified_by_name", "approved_by_name", mode="before")
    @classmethod
    def validate_signoff_names(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=150)

    @field_validator("why_analysis", mode="before")
    @classmethod
    def validate_why_analysis(cls, value: Any) -> list[Any]:
        return _normalize_why_analysis_input(value)


class RCAUpdate(BaseModel):
    doc_no: Optional[str] = Field(
        default=None,
        max_length=50,
        validation_alias=AliasChoices("doc_no", "docNo"),
    )
    rev_no: Optional[str] = Field(
        default=None,
        max_length=20,
        validation_alias=AliasChoices("rev_no", "revNo"),
    )
    rev_date: Optional[date] = Field(
        default=None,
        validation_alias=AliasChoices("rev_date", "revDate"),
    )
    problem_description: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("problem_description", "problemDescription"),
    )
    date_of_occurrence: Optional[date] = Field(
        default=None,
        validation_alias=AliasChoices("date_of_occurrence", "dateOfOccurrence"),
    )
    found_at: Optional[FoundAtType] = Field(
        default=None,
        validation_alias=AliasChoices("found_at", "foundAt"),
    )
    found_at_other: Optional[str] = Field(
        default=None,
        max_length=200,
        validation_alias=AliasChoices("found_at_other", "foundAtOther"),
    )
    team_members: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("team_members", "teamMembers"),
    )
    problem_image_data: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices(
            "problem_image_data",
            "problemImageData",
            "problem_image_base64",
            "problemImageBase64",
            "problem_image",
            "problemImage",
            "photoLeftUrl",
            "photo_left_url",
            "photoRightUrl",
            "photo_right_url",
        ),
    )
    problem_image_url: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("problem_image_url", "problemImageUrl"),
    )
    effectiveness_month_1: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("effectiveness_month_1", "effectivenessMonth1"),
    )
    effectiveness_month_2: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("effectiveness_month_2", "effectivenessMonth2"),
    )
    effectiveness_month_3: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("effectiveness_month_3", "effectivenessMonth3"),
    )
    horizontal_deployment: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("horizontal_deployment", "horizontalDeployment"),
    )
    status: Optional[RCAStatusType] = Field(
        default=None,
        validation_alias=AliasChoices("status", "Status"),
    )
    prepared_by_name: Optional[str] = Field(
        default=None,
        max_length=150,
        validation_alias=AliasChoices("prepared_by_name", "preparedByName", "preparedBy"),
    )
    verified_by_name: Optional[str] = Field(
        default=None,
        max_length=150,
        validation_alias=AliasChoices("verified_by_name", "verifiedByName", "verifiedByHod"),
    )
    approved_by_name: Optional[str] = Field(
        default=None,
        max_length=150,
        validation_alias=AliasChoices("approved_by_name", "approvedByName", "approvedByQaHod"),
    )

    immediate_actions: Optional[list[RCAImmediateActionIn]] = Field(
        default=None,
        validation_alias=AliasChoices("immediate_actions", "immediateActions"),
    )
    why_analysis: Optional[list[RCAWhyAnalysisIn]] = Field(
        default=None,
        validation_alias=AliasChoices("why_analysis", "whyAnalysis", "fiveWhy"),
    )
    capa_actions: Optional[list[RCACapaActionIn]] = Field(
        default=None,
        validation_alias=AliasChoices("capa_actions", "capaActions"),
    )
    document_checks: Optional[list[RCADocumentCheckIn]] = Field(
        default=None,
        validation_alias=AliasChoices("document_checks", "documentChecks", "verificationCheckpoints"),
    )
    revisions: Optional[list[RCARevisionIn]] = Field(
        default=None,
        validation_alias=AliasChoices("revisions", "Revisions"),
    )

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @model_validator(mode="before")
    @classmethod
    def merge_sheet_payload(cls, data: Any) -> Any:
        return _flatten_problem_analysis_sheet(data)

    @field_validator("doc_no", mode="before")
    @classmethod
    def validate_doc_no(cls, value: Any) -> Optional[str]:
        if value is None:
            return None
        return _strip_doc_prefix(value, (r"^doc\.?\s*no\.?\s*[-:]\s*",), 50)

    @field_validator("rev_no", mode="before")
    @classmethod
    def validate_rev_no(cls, value: Any) -> Optional[str]:
        if value is None:
            return None
        return _strip_doc_prefix(value, (r"^rev\.?\s*no\.?\s*[-:]\s*",), 20)

    @field_validator("rev_date", "date_of_occurrence", mode="before")
    @classmethod
    def validate_dates(cls, value: Any) -> Optional[date]:
        return _parse_optional_date(value)

    @field_validator("problem_description", mode="before")
    @classmethod
    def validate_problem_desc(cls, value: Any) -> Optional[str]:
        if value is None:
            return None
        cleaned = _clean_text(value)
        if not cleaned:
            raise ValueError("problem_description cannot be empty.")
        return cleaned

    @field_validator("found_at", mode="before")
    @classmethod
    def validate_found_at(cls, value: Any) -> Optional[str]:
        if value is None:
            return None
        return _normalize_found_at(value)

    @field_validator("status", mode="before")
    @classmethod
    def validate_status(cls, value: Any) -> Optional[str]:
        if value is None:
            return None
        return _normalize_rca_status(value)

    @field_validator("found_at_other", mode="before")
    @classmethod
    def validate_found_at_other(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=200)

    @field_validator(
        "team_members",
        "problem_image_data",
        "problem_image_url",
        "effectiveness_month_1",
        "effectiveness_month_2",
        "effectiveness_month_3",
        "horizontal_deployment",
        mode="before",
    )
    @classmethod
    def validate_optional_texts(cls, value: Any) -> Optional[str]:
        return _clean_text(value)

    @field_validator("prepared_by_name", "verified_by_name", "approved_by_name", mode="before")
    @classmethod
    def validate_signoff_names(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=150)

    @field_validator("why_analysis", mode="before")
    @classmethod
    def validate_why_analysis(cls, value: Any) -> Optional[list[Any]]:
        if value is None:
            return None
        return _normalize_why_analysis_input(value)


class RCAVerifyRequest(BaseModel):
    """HOD Verification and/or QA Approval sign-off."""

    stage: Optional[Literal["verify", "approve", "both"]] = Field(
        default=None,
        description="Optional explicit sign-off stage: 'verify' (HOD), 'approve' (QA), or 'both'.",
    )
    verified_by_name: Optional[str] = Field(
        default=None,
        max_length=150,
        validation_alias=AliasChoices("verified_by_name", "verifiedByName", "verifiedByHod"),
    )
    approved_by_name: Optional[str] = Field(
        default=None,
        max_length=150,
        validation_alias=AliasChoices("approved_by_name", "approvedByName", "approvedByQaHod"),
    )
    mark_verified: Optional[bool] = Field(
        default=None,
        validation_alias=AliasChoices("mark_verified", "markVerified", "verify"),
    )
    mark_approved: Optional[bool] = Field(
        default=None,
        validation_alias=AliasChoices("mark_approved", "markApproved", "approve"),
    )

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @field_validator("verified_by_name", "approved_by_name", mode="before")
    @classmethod
    def validate_names(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=150)


class RCACloseRequest(BaseModel):
    """Admin Review & Closure request."""

    admin_remarks: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("admin_remarks", "adminRemarks", "remarks"),
    )
    verified_by_name: Optional[str] = Field(
        default=None,
        max_length=150,
        validation_alias=AliasChoices("verified_by_name", "verifiedByName", "verifiedByHod"),
    )
    approved_by_name: Optional[str] = Field(
        default=None,
        max_length=150,
        validation_alias=AliasChoices("approved_by_name", "approvedByName", "approvedByQaHod"),
    )
    closed_at: Optional[datetime] = Field(
        default=None,
        validation_alias=AliasChoices("closed_at", "closedAt"),
    )

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @field_validator("admin_remarks", mode="before")
    @classmethod
    def validate_remarks(cls, value: Any) -> Optional[str]:
        return _clean_text(value)

    @field_validator("verified_by_name", "approved_by_name", mode="before")
    @classmethod
    def validate_names(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=150)


class RCARejectRequest(BaseModel):
    """Admin Rejection request for a submitted (PENDING_REVIEW) RCA sheet."""

    admin_remarks: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices(
            "admin_remarks",
            "adminRemarks",
            "rejection_reason",
            "rejectionReason",
            "remarks",
            "reason",
        ),
    )

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @field_validator("admin_remarks", mode="before")
    @classmethod
    def validate_remarks(cls, value: Any) -> Optional[str]:
        return _clean_text(value)


class RCASubmitRequest(BaseModel):
    """Maintenance Engineer submit / resubmit request (DRAFT or REJECTED -> PENDING_REVIEW)."""

    prepared_by_name: Optional[str] = Field(
        default=None,
        max_length=150,
        validation_alias=AliasChoices("prepared_by_name", "preparedByName", "preparedBy"),
    )

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @field_validator("prepared_by_name", mode="before")
    @classmethod
    def validate_name(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=150)


# ---------------------------------------------------------------------------
# Output / Response Schemas
# ---------------------------------------------------------------------------


class RCAUserRef(BaseModel):
    user_id: int
    employee_code: str
    full_name: str
    department: Optional[str] = None


class RCABreakdownSummary(BaseModel):
    breakdown_id: int
    breakdown_code: str
    machine_id: int
    machine_name: str
    main_machine: str
    sub_machine_id: Optional[int] = None
    sub_machine_name: Optional[str] = None
    sub_category: Optional[str] = None
    breakdown_date: date
    raised_at: datetime
    handover_at: Optional[datetime] = None
    resolved_at: Optional[datetime] = None
    downtime_minutes: Optional[int] = None
    category: str
    requires_rca: bool
    status: str
    problem_description: str
    complain_by: str
    attended_by: Optional[str] = None


class RCAImmediateActionOut(BaseModel):
    action_id: int
    rca_id: int
    s_no: int
    immediate_action: str
    responsibility: Optional[str] = None
    action_date: Optional[date] = None
    created_at: Optional[datetime] = None


class RCAWhyAnalysisOut(BaseModel):
    why_id: int
    rca_id: int
    analysis_type: WhyAnalysisType
    why_level: int
    reason_text: Optional[str] = None


class RCACapaActionOut(BaseModel):
    capa_id: int
    rca_id: int
    s_no: int
    capa_description: str
    responsibility: Optional[str] = None
    target_date: Optional[date] = None
    created_at: Optional[datetime] = None


class RCADocumentCheckOut(BaseModel):
    doc_check_id: int
    rca_id: int
    document_name: str
    standardization_desc: Optional[str] = None
    target_date: Optional[date] = None
    status: DocCheckStatusType


class RCARevisionOut(BaseModel):
    revision_id: int
    rca_id: int
    revision_no: str
    revision_details: str
    revision_date: date
    revised_by: Optional[str] = None
    approved_by: Optional[str] = None


class RCAOut(BaseModel):
    # Identifiers
    rca_id: int
    rca_code: str
    breakdown_id: int
    breakdown_code: Optional[str] = None

    # Header & Problem Details
    doc_no: str
    rev_no: str
    rev_date: Optional[date] = None
    problem_description: str
    date_of_occurrence: Union[datetime, date, str]
    found_at: FoundAtType
    found_at_other: Optional[str] = None
    team_members: Optional[str] = None

    # Cloudinary Photo
    problem_image_url: Optional[str] = None
    problem_image_public_id: Optional[str] = None

    # Effectiveness & Horizontal Deployment
    effectiveness_month_1: Optional[str] = None
    effectiveness_month_2: Optional[str] = None
    effectiveness_month_3: Optional[str] = None
    horizontal_deployment: Optional[str] = None

    # Status & Sign-offs
    status: RCAStatusType
    status_display: str
    prepared_by_user_id: int
    prepared_by_name: Optional[str] = None
    prepared_by_user: Optional[RCAUserRef] = None
    prepared_at: datetime

    verified_by_user_id: Optional[int] = None
    verified_by_name: Optional[str] = None
    verified_by_user: Optional[RCAUserRef] = None
    verified_at: Optional[datetime] = None

    approved_by_user_id: Optional[int] = None
    approved_by_name: Optional[str] = None
    approved_by_user: Optional[RCAUserRef] = None
    approved_at: Optional[datetime] = None

    closed_by_user_id: Optional[int] = None
    closed_by_user: Optional[RCAUserRef] = None
    closed_at: Optional[datetime] = None
    admin_remarks: Optional[str] = None
    rejection_reason: Optional[str] = None

    created_at: datetime
    updated_at: datetime

    # Joined Breakdown & Machine Metadata
    breakdown: Optional[RCABreakdownSummary] = None

    # 5 Child Sections
    immediate_actions: list[RCAImmediateActionOut] = Field(default_factory=list)
    why_analysis: list[RCAWhyAnalysisOut] = Field(default_factory=list)
    capa_actions: list[RCACapaActionOut] = Field(default_factory=list)
    document_checks: list[RCADocumentCheckOut] = Field(default_factory=list)
    revisions: list[RCARevisionOut] = Field(default_factory=list)

    # Pre-mapped structure matching ProblemAnalysisSheet.jsx
    problem_analysis_sheet: Optional[dict[str, Any]] = None


class RCAListResponse(BaseModel):
    success: bool = True
    total: int
    page: int
    page_size: int
    total_pages: int
    rca_list: list[RCAOut] = Field(default_factory=list)


class RCASingleResponse(BaseModel):
    success: bool = True
    rca: RCAOut


class RCAMutationResponse(BaseModel):
    success: bool = True
    message: str
    rca: RCAOut


class RCAImageUploadResponse(BaseModel):
    success: bool = True
    message: str
    rca_id: int
    rca_code: str
    problem_image_url: str
    problem_image_public_id: str
    rca: RCAOut
