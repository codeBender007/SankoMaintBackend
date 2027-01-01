from datetime import date, datetime
from decimal import Decimal
from typing import Dict, List, Literal, Optional

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator


MouldPMFrequency = Literal["Daily", "Quarterly", "Yearly"]
MouldPMStatus = Literal[
    "OPEN",
    "DRAFT",
    "PENDING_ENGINEER_REVIEW",
    "PENDING_ADMIN_APPROVAL",
    "REJECTED_BY_ENGINEER",
    "REJECTED_BY_ADMIN",
    "CLOSED",
]


def _normalize_frequency(value: object) -> object:
    if value is None:
        return value
    raw = str(value).strip().lower()
    if raw in ("d", "daily"):
        return "Daily"
    if raw in ("q", "quarterly"):
        return "Quarterly"
    if raw in ("y", "yearly"):
        return "Yearly"
    return str(value).strip()


# ============================================================================
# Schedule Schemas (No assigned_technician, No notes)
# ============================================================================


class MouldPMScheduleCreate(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    mould_id: int = Field(
        ...,
        ge=1,
        validation_alias=AliasChoices("mould_id", "mouldId"),
    )
    frequency: MouldPMFrequency
    scheduled_date: date = Field(
        ...,
        validation_alias=AliasChoices("scheduled_date", "scheduledDate"),
    )

    @field_validator("frequency", mode="before")
    @classmethod
    def _norm_freq(cls, v: object) -> object:
        return _normalize_frequency(v)


class MouldPMScheduleUpdate(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    mould_id: Optional[int] = Field(
        default=None,
        ge=1,
        validation_alias=AliasChoices("mould_id", "mouldId"),
    )
    frequency: Optional[MouldPMFrequency] = None
    scheduled_date: Optional[date] = Field(
        default=None,
        validation_alias=AliasChoices("scheduled_date", "scheduledDate"),
    )

    @field_validator("frequency", mode="before")
    @classmethod
    def _norm_freq(cls, v: object) -> object:
        return _normalize_frequency(v)


class MouldPMScheduleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    schedule_id: int
    pm_code: str
    mould_id: int
    part_no: Optional[str] = None
    mould_name: Optional[str] = None
    frequency: str
    scheduled_date: date
    status: str
    created_by: Optional[int] = None
    is_active: bool = True
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class MouldPMScheduleSingleResponse(BaseModel):
    success: bool = True
    message: str
    data: MouldPMScheduleOut


class MouldPMScheduleListResponse(BaseModel):
    success: bool = True
    total: int
    page: int
    page_size: int
    items: List[MouldPMScheduleOut]


class MouldPMScheduleDeleteResponse(BaseModel):
    success: bool = True
    message: str
    schedule_id: int
    pm_code: str


# ============================================================================
# Template Schemas (Empty-Safe)
# ============================================================================


class MouldPMTemplateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    template_id: int
    frequency: str
    sr_no: Optional[int] = None
    area: Optional[str] = None
    check_point: str
    procedure_text: Optional[str] = None
    checking_method: Optional[str] = None
    specification: Optional[str] = None
    reaction_plan: Optional[str] = None
    input_type: str = "OK_NG"
    is_active: bool = True


class MouldPMTemplateListResponse(BaseModel):
    success: bool = True
    total: int
    items: List[MouldPMTemplateOut]


# ============================================================================
# Inspection, Response & Spare Part Schemas
# ============================================================================


class MouldPMResponseIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    template_id: Optional[int] = Field(
        default=None,
        ge=1,
        validation_alias=AliasChoices("template_id", "templateId"),
    )
    day_number: Optional[int] = Field(
        default=None,
        ge=1,
        le=31,
        validation_alias=AliasChoices("day_number", "dayNumber"),
    )
    observation: Optional[str] = Field(default=None, max_length=500)
    judge: Optional[str] = Field(default=None, max_length=20)
    action_taken: Optional[str] = Field(
        default=None,
        max_length=500,
        validation_alias=AliasChoices("action_taken", "actionTaken"),
    )
    decision: Optional[str] = Field(default=None, max_length=20)


class MouldPMResponseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    response_id: int
    template_id: Optional[int] = None
    day_number: Optional[int] = None
    observation: Optional[str] = None
    judge: Optional[str] = None
    action_taken: Optional[str] = None
    decision: Optional[str] = None


class MouldPMSparePartIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    part_id: int = Field(
        ...,
        ge=1,
        validation_alias=AliasChoices("part_id", "PartId", "partId"),
    )
    quantity_used: Decimal = Field(
        ...,
        gt=0,
        validation_alias=AliasChoices("quantity_used", "quantityUsed", "qty"),
    )
    day_number: Optional[int] = Field(
        default=None,
        ge=1,
        le=31,
        validation_alias=AliasChoices("day_number", "dayNumber"),
    )


class MouldPMSparePartOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    pm_spare_id: int
    part_id: int
    part_name: Optional[str] = None
    quantity_used: float
    day_number: Optional[int] = None


class MouldPMInspectionDraftIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    inspection_id: Optional[int] = Field(
        default=None,
        ge=1,
        validation_alias=AliasChoices("inspection_id", "inspectionId"),
    )
    schedule_id: int = Field(
        ...,
        ge=1,
        validation_alias=AliasChoices("schedule_id", "scheduleId"),
    )
    period_key: Optional[str] = Field(
        default=None,
        max_length=20,
        validation_alias=AliasChoices("period_key", "periodKey"),
    )
    day_number: Optional[int] = Field(
        default=None,
        ge=1,
        le=31,
        validation_alias=AliasChoices("day_number", "dayNumber", "activeDay"),
    )
    inspection_date: Optional[date] = Field(
        default=None,
        validation_alias=AliasChoices("inspection_date", "inspectionDate", "date"),
    )
    start_time: Optional[str] = Field(
        default=None,
        max_length=20,
        validation_alias=AliasChoices("start_time", "startTime"),
    )
    end_time: Optional[str] = Field(
        default=None,
        max_length=20,
        validation_alias=AliasChoices("end_time", "endTime"),
    )
    observations: Optional[str] = None
    responses: Optional[List[MouldPMResponseIn]] = None
    spare_parts: Optional[List[MouldPMSparePartIn]] = Field(
        default=None,
        validation_alias=AliasChoices("spare_parts", "spare_parts_used", "spareParts"),
    )


class MouldPMDayActionIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    day_number: Optional[int] = Field(
        default=None,
        ge=1,
        le=31,
        validation_alias=AliasChoices("day_number", "dayNumber", "activeDay"),
    )
    spare_parts: Optional[List[MouldPMSparePartIn]] = Field(
        default=None,
        validation_alias=AliasChoices("spare_parts", "spare_parts_used", "spareParts"),
    )


class MouldPMRejectIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    day_number: Optional[int] = Field(
        default=None,
        ge=1,
        le=31,
        validation_alias=AliasChoices("day_number", "dayNumber", "activeDay"),
    )
    rejection_remarks: str = Field(
        ...,
        min_length=1,
        validation_alias=AliasChoices(
            "rejection_remarks",
            "rejectionRemarks",
            "rejection_reason",
            "reason",
        ),
    )

    @field_validator("rejection_remarks", mode="before")
    @classmethod
    def _strip_remarks(cls, v: object) -> str:
        return str(v or "").strip()


class MouldPMDayStateOut(BaseModel):
    status: str
    performed_by: Optional[int] = None
    performed_by_name: Optional[str] = None
    verified_by: Optional[int] = None
    verified_by_name: Optional[str] = None
    approved_by: Optional[int] = None
    approved_by_name: Optional[str] = None
    rejection_remarks: Optional[str] = None
    submitted_at: Optional[str] = None
    verified_at: Optional[str] = None
    approved_at: Optional[str] = None


class MouldPMInspectionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    inspection_id: int
    schedule_id: int
    pm_code: Optional[str] = None
    mould_id: int
    part_no: Optional[str] = None
    mould_name: Optional[str] = None
    frequency: str
    period_key: Optional[str] = None
    status: str
    scheduled_date: Optional[date] = None
    inspection_date: Optional[date] = None
    start_time: Optional[str] = None
    end_time: Optional[str] = None
    observations: Optional[str] = None
    rejection_remarks: Optional[str] = None
    performed_by: Optional[int] = None
    performed_by_name: Optional[str] = None
    verified_by: Optional[int] = None
    verified_by_name: Optional[str] = None
    approved_by: Optional[int] = None
    approved_by_name: Optional[str] = None
    submitted_at: Optional[datetime] = None
    verified_at: Optional[datetime] = None
    approved_at: Optional[datetime] = None
    is_active: bool = True
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    responses: List[MouldPMResponseOut] = Field(default_factory=list)
    spare_parts: List[MouldPMSparePartOut] = Field(default_factory=list)
    day_statuses: Dict[str, str] = Field(default_factory=dict)
    day_verified_by: Dict[str, str] = Field(default_factory=dict)
    day_approved_by: Dict[str, str] = Field(default_factory=dict)
    day_rejection_remarks: Dict[str, str] = Field(default_factory=dict)
    day_details: Dict[str, MouldPMDayStateOut] = Field(default_factory=dict)


class MouldPMInspectionSingleResponse(BaseModel):
    success: bool = True
    message: str
    data: MouldPMInspectionOut
    next_schedule: Optional[MouldPMScheduleOut] = None


class MouldPMInspectionListResponse(BaseModel):
    success: bool = True
    total: int
    page: int
    page_size: int
    items: List[MouldPMInspectionOut]
