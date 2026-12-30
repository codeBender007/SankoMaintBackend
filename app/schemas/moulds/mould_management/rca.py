from datetime import date, datetime
from typing import List, Literal, Optional

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator


FoundAtType = Literal["INCOMING", "INPROCESS", "FINAL", "CUSTOMER", "OTHERS"]
RcaStatusType = Literal["DRAFT", "PENDING_REVIEW", "OPEN", "REJECTED", "CLOSED"]
WhyAnalysisType = Literal["OCCURRENCE", "OUTFLOW"]
DocStatusType = Literal["OPEN", "CLOSED", "NA"]


class MouldRCAImmediateActionIn(BaseModel):
    s_no: int = Field(default=1, ge=1)
    immediate_action: str = Field(..., min_length=1)
    responsibility: Optional[str] = Field(default=None, max_length=150)
    action_date: Optional[date] = None

    @field_validator("immediate_action", mode="before")
    @classmethod
    def _strip_action(cls, v: object) -> str:
        return str(v or "").strip()


class MouldRCAImmediateActionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    action_id: int
    s_no: int
    immediate_action: str
    responsibility: Optional[str] = None
    action_date: Optional[date] = None
    created_at: Optional[datetime] = None


class MouldRCAWhyAnalysisIn(BaseModel):
    analysis_type: WhyAnalysisType
    why_level: int = Field(..., ge=1, le=5)
    reason_text: Optional[str] = None

    @field_validator("analysis_type", mode="before")
    @classmethod
    def _upper_type(cls, v: object) -> str:
        return str(v or "OCCURRENCE").strip().upper()


class MouldRCAWhyAnalysisOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    why_id: int
    analysis_type: str
    why_level: int
    reason_text: Optional[str] = None


class MouldRCACapaActionIn(BaseModel):
    s_no: int = Field(default=1, ge=1)
    capa_description: str = Field(..., min_length=1)
    responsibility: Optional[str] = Field(default=None, max_length=150)
    target_date: Optional[date] = None

    @field_validator("capa_description", mode="before")
    @classmethod
    def _strip_desc(cls, v: object) -> str:
        return str(v or "").strip()


class MouldRCACapaActionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    capa_id: int
    s_no: int
    capa_description: str
    responsibility: Optional[str] = None
    target_date: Optional[date] = None
    created_at: Optional[datetime] = None


class MouldRCADocumentCheckIn(BaseModel):
    document_name: str = Field(..., min_length=1, max_length=100)
    standardization_desc: Optional[str] = None
    target_date: Optional[date] = None
    status: DocStatusType = "OPEN"

    @field_validator("status", mode="before")
    @classmethod
    def _norm_status(cls, v: object) -> str:
        raw = str(v or "OPEN").strip().upper()
        if raw == "CLOSE":
            return "CLOSED"
        return raw if raw in ("OPEN", "CLOSED", "NA") else "OPEN"


class MouldRCADocumentCheckOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    doc_check_id: int
    document_name: str
    standardization_desc: Optional[str] = None
    target_date: Optional[date] = None
    status: str


class MouldRCARevisionIn(BaseModel):
    revision_no: str = Field(..., min_length=1, max_length=20)
    revision_details: str = Field(..., min_length=1)
    revision_date: date
    revised_by: Optional[str] = Field(default=None, max_length=150)
    approved_by: Optional[str] = Field(default=None, max_length=150)


class MouldRCARevisionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    revision_id: int
    revision_no: str
    revision_details: str
    revision_date: date
    revised_by: Optional[str] = None
    approved_by: Optional[str] = None


class MouldRCACreate(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    mould_breakdown_id: int = Field(
        ...,
        ge=1,
        validation_alias=AliasChoices("mould_breakdown_id", "breakdown_id"),
    )
    doc_no: str = Field(default="STD/QA/F13", max_length=50)
    rev_no: str = Field(default="01", max_length=20)
    rev_date: Optional[date] = None
    problem_description: Optional[str] = None
    root_cause: Optional[str] = None
    date_of_occurrence: Optional[date] = None
    found_at: FoundAtType = "INPROCESS"
    found_at_other: Optional[str] = Field(default=None, max_length=200)
    team_members: Optional[str] = None
    problem_image_url: Optional[str] = Field(default=None, max_length=1000)
    problem_image_public_id: Optional[str] = Field(
        default=None,
        max_length=300,
        validation_alias=AliasChoices("problem_image_public_id", "public_id"),
    )
    effectiveness_month_1: Optional[str] = None
    effectiveness_month_2: Optional[str] = None
    effectiveness_month_3: Optional[str] = None
    horizontal_deployment: Optional[str] = None
    status: Optional[RcaStatusType] = "DRAFT"
    prepared_by_name: Optional[str] = Field(default=None, max_length=150)

    immediate_actions: List[MouldRCAImmediateActionIn] = Field(default_factory=list)
    why_analysis: List[MouldRCAWhyAnalysisIn] = Field(default_factory=list)
    capa_actions: List[MouldRCACapaActionIn] = Field(default_factory=list)
    document_checks: List[MouldRCADocumentCheckIn] = Field(
        default_factory=list,
        validation_alias=AliasChoices("document_checks", "doc_checks"),
    )
    revisions: List[MouldRCARevisionIn] = Field(default_factory=list)

    @field_validator("found_at", mode="before")
    @classmethod
    def _upper_found_at(cls, v: object) -> str:
        raw = str(v or "INPROCESS").strip().upper()
        return raw if raw in ("INCOMING", "INPROCESS", "FINAL", "CUSTOMER", "OTHERS") else "INPROCESS"


class MouldRCAUpdate(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    doc_no: Optional[str] = Field(default=None, max_length=50)
    rev_no: Optional[str] = Field(default=None, max_length=20)
    rev_date: Optional[date] = None
    problem_description: Optional[str] = None
    root_cause: Optional[str] = None
    date_of_occurrence: Optional[date] = None
    found_at: Optional[FoundAtType] = None
    found_at_other: Optional[str] = Field(default=None, max_length=200)
    team_members: Optional[str] = None
    problem_image_url: Optional[str] = Field(default=None, max_length=1000)
    problem_image_public_id: Optional[str] = Field(
        default=None,
        max_length=300,
        validation_alias=AliasChoices("problem_image_public_id", "public_id"),
    )
    effectiveness_month_1: Optional[str] = None
    effectiveness_month_2: Optional[str] = None
    effectiveness_month_3: Optional[str] = None
    horizontal_deployment: Optional[str] = None
    status: Optional[RcaStatusType] = None
    prepared_by_name: Optional[str] = Field(default=None, max_length=150)
    admin_remarks: Optional[str] = None

    immediate_actions: Optional[List[MouldRCAImmediateActionIn]] = None
    why_analysis: Optional[List[MouldRCAWhyAnalysisIn]] = None
    capa_actions: Optional[List[MouldRCACapaActionIn]] = None
    document_checks: Optional[List[MouldRCADocumentCheckIn]] = Field(
        default=None,
        validation_alias=AliasChoices("document_checks", "doc_checks"),
    )
    revisions: Optional[List[MouldRCARevisionIn]] = None


class MouldRCASubmitIn(BaseModel):
    prepared_by_name: Optional[str] = Field(default=None, max_length=150)


class MouldRCAVerifyIn(BaseModel):
    verified_by_name: Optional[str] = Field(default=None, max_length=150)
    admin_remarks: Optional[str] = None


class MouldRCAApproveIn(BaseModel):
    approved_by_name: Optional[str] = Field(default=None, max_length=150)
    verified_by_name: Optional[str] = Field(default=None, max_length=150)
    admin_remarks: Optional[str] = None


class MouldRCARejectIn(BaseModel):
    rejection_reason: str = Field(
        ...,
        min_length=1,
        validation_alias=AliasChoices("rejection_reason", "admin_remarks", "reason"),
    )
    admin_remarks: Optional[str] = None

    @field_validator("rejection_reason", mode="before")
    @classmethod
    def _strip_reason(cls, v: object) -> str:
        return str(v or "").strip()


class MouldRCAOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    mould_rca_id: int
    rca_code: str
    mould_breakdown_id: int
    breakdown_code: Optional[str] = None
    mould_id: int
    part_no: Optional[str] = None
    mould_name: Optional[str] = None

    doc_no: str
    rev_no: str
    rev_date: Optional[date] = None

    problem_description: str
    root_cause: Optional[str] = None
    date_of_occurrence: date
    found_at: str
    found_at_other: Optional[str] = None
    team_members: Optional[str] = None

    problem_image_url: Optional[str] = None
    problem_image_public_id: Optional[str] = None
    public_id: Optional[str] = None

    effectiveness_month_1: Optional[str] = None
    effectiveness_month_2: Optional[str] = None
    effectiveness_month_3: Optional[str] = None
    horizontal_deployment: Optional[str] = None

    status: str
    prepared_by_user_id: int
    prepared_by_name: Optional[str] = None
    prepared_at: Optional[datetime] = None

    verified_by_user_id: Optional[int] = None
    verified_by_name: Optional[str] = None
    verified_at: Optional[datetime] = None

    approved_by_user_id: Optional[int] = None
    approved_by_name: Optional[str] = None
    approved_at: Optional[datetime] = None

    closed_by_user_id: Optional[int] = None
    closed_at: Optional[datetime] = None

    rejection_reason: Optional[str] = None
    admin_remarks: Optional[str] = None

    is_active: bool = True
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    immediate_actions: List[MouldRCAImmediateActionOut] = Field(default_factory=list)
    why_analysis: List[MouldRCAWhyAnalysisOut] = Field(default_factory=list)
    capa_actions: List[MouldRCACapaActionOut] = Field(default_factory=list)
    document_checks: List[MouldRCADocumentCheckOut] = Field(default_factory=list)
    doc_checks: List[MouldRCADocumentCheckOut] = Field(default_factory=list)
    revisions: List[MouldRCARevisionOut] = Field(default_factory=list)


class MouldRCASingleResponse(BaseModel):
    success: bool = True
    message: str
    data: MouldRCAOut


class MouldRCAListResponse(BaseModel):
    success: bool = True
    total: int
    page: int
    page_size: int
    items: List[MouldRCAOut]


class MouldRCADeleteResponse(BaseModel):
    success: bool = True
    message: str
    mould_rca_id: int
    rca_code: str
