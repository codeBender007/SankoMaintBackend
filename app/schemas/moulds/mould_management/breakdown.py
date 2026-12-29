from datetime import date, datetime
import re
from typing import Any, Literal, Optional

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator

MouldBreakdownPriority = Literal["Critical", "High", "Medium", "Low"]
MouldBreakdownCategory = Literal["Minor", "Major"]
MouldBreakdownStatus = Literal[
    "Pending Engineer Update",
    "Pending Prod Eng Sign-off",
    "Resolved",
    "Pending RCA",
    "Pending Admin Approval",
    "Closed",
]


def _clean_text(value: Any, max_len: Optional[int] = None) -> Optional[str]:
    if value is None:
        return None
    cleaned = str(value).strip()
    if not cleaned:
        return None
    return cleaned[:max_len] if max_len else cleaned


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
    if "T" in text_val:
        text_val = text_val.split("T", 1)[0]
    elif " " in text_val:
        text_val = text_val.split(" ", 1)[0]
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(text_val, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Invalid date format: '{value}'. Expected YYYY-MM-DD.")


def _parse_optional_datetime(value: Any) -> Optional[datetime]:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=None)
    text_val = str(value).strip()
    if not text_val:
        return None
    try:
        iso_str = text_val[:-1] + "+00:00" if text_val.endswith("Z") else text_val
        return datetime.fromisoformat(iso_str).replace(tzinfo=None)
    except ValueError:
        pass
    for fmt in (
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%dT%H:%M",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
    ):
        try:
            return datetime.strptime(text_val, fmt)
        except ValueError:
            continue
    raise ValueError(f"Invalid datetime format: '{value}'.")


def _parse_optional_time_str(value: Any) -> Optional[str]:
    if value is None or value == "":
        return None
    text_val = str(value).strip()
    if not text_val:
        return None
    match = re.fullmatch(r"(\d{1,2}):(\d{2})(?::(\d{2}))?", text_val)
    if not match:
        raise ValueError(f"Invalid time format: '{value}'. Expected HH:MM.")
    hh, mm = int(match.group(1)), int(match.group(2))
    if not (0 <= hh <= 23 and 0 <= mm <= 59):
        raise ValueError(f"Invalid time value: '{value}'.")
    return f"{hh:02d}:{mm:02d}"


class MouldBreakdownSparePartIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    part_id: int = Field(
        ...,
        ge=1,
        validation_alias=AliasChoices("part_id", "PartId", "partId"),
    )
    quantity_used: int = Field(
        ...,
        gt=0,
        validation_alias=AliasChoices("quantity_used", "quantityUsed", "quantity"),
    )


class MouldBreakdownSparePartOut(BaseModel):
    usage_id: int
    part_id: int
    part_name: Optional[str] = None
    quantity_used: int
    used_by_user_id: Optional[int] = None
    created_at: datetime


class MouldBreakdownCreate(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    mould_id: int = Field(
        ...,
        ge=1,
        validation_alias=AliasChoices("mould_id", "mouldId"),
    )
    machine_id: Optional[int] = Field(
        default=None,
        ge=1,
        validation_alias=AliasChoices("machine_id", "machineId", "MachineId"),
    )
    machine_name_no: Optional[str] = Field(
        default=None,
        max_length=450,
        validation_alias=AliasChoices("machine_name_no", "machineNameNo", "press_ref"),
    )
    breakdown_date: Optional[date] = Field(
        default=None,
        validation_alias=AliasChoices("breakdown_date", "breakdownDate", "date"),
    )
    breakdown_time: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("breakdown_time", "breakdownTime", "time"),
    )
    shift: Optional[str] = Field(default=None, max_length=30)
    raised_at: Optional[datetime] = Field(
        default=None,
        validation_alias=AliasChoices("raised_at", "raisedAt"),
    )
    problem_description: str = Field(
        ...,
        min_length=1,
        validation_alias=AliasChoices(
            "problem_description", "problemDescription", "description"
        ),
    )
    priority: MouldBreakdownPriority = Field(default="Medium")
    complain_by: Optional[str] = Field(
        default=None,
        max_length=150,
        validation_alias=AliasChoices("complain_by", "complainBy", "reported_by"),
    )
    attended_by: Optional[str] = Field(
        default=None,
        max_length=150,
        validation_alias=AliasChoices("attended_by", "attendedBy"),
    )
    assigned_engineer_id: Optional[int] = Field(
        default=None,
        ge=1,
        validation_alias=AliasChoices("assigned_engineer_id", "assignedEngineerId"),
    )

    @field_validator("breakdown_date", mode="before")
    @classmethod
    def _val_date(cls, v: Any) -> Optional[date]:
        return _parse_optional_date(v)

    @field_validator("breakdown_time", mode="before")
    @classmethod
    def _val_time(cls, v: Any) -> Optional[str]:
        return _parse_optional_time_str(v)

    @field_validator("raised_at", mode="before")
    @classmethod
    def _val_dt(cls, v: Any) -> Optional[datetime]:
        return _parse_optional_datetime(v)

    @field_validator("problem_description", mode="before")
    @classmethod
    def _val_problem(cls, v: Any) -> str:
        cleaned = _clean_text(v)
        if not cleaned:
            raise ValueError("problem_description is required.")
        return cleaned

    @field_validator("machine_name_no", "shift", "complain_by", "attended_by", mode="before")
    @classmethod
    def _val_opt_str(cls, v: Any) -> Optional[str]:
        return _clean_text(v)


class MouldBreakdownUpdate(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    machine_id: Optional[int] = Field(default=None, ge=1)
    machine_name_no: Optional[str] = Field(default=None, max_length=450)
    breakdown_date: Optional[date] = None
    shift: Optional[str] = Field(default=None, max_length=30)
    problem_description: Optional[str] = None
    priority: Optional[MouldBreakdownPriority] = None
    complain_by: Optional[str] = Field(default=None, max_length=150)
    attended_by: Optional[str] = Field(default=None, max_length=150)
    assigned_engineer_id: Optional[int] = Field(default=None, ge=1)
    corrective_action: Optional[str] = None
    root_cause: Optional[str] = None
    preventive_action: Optional[str] = None
    maintenance_remarks: Optional[str] = None
    downtime_minutes: Optional[int] = Field(default=None, ge=0)
    admin_remarks: Optional[str] = None

    @field_validator("breakdown_date", mode="before")
    @classmethod
    def _val_date(cls, v: Any) -> Optional[date]:
        return _parse_optional_date(v)


class MouldBreakdownResolveIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    downtime_minutes: Optional[int] = Field(
        default=None,
        ge=0,
        validation_alias=AliasChoices("downtime_minutes", "downtimeMinutes"),
    )
    handover_at: Optional[datetime] = Field(
        default=None,
        validation_alias=AliasChoices("handover_at", "handoverAt"),
    )
    corrective_action: str = Field(
        ...,
        min_length=1,
        validation_alias=AliasChoices("corrective_action", "correctiveAction"),
    )
    root_cause: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("root_cause", "rootCause"),
    )
    preventive_action: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("preventive_action", "preventiveAction"),
    )
    maintenance_remarks: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("maintenance_remarks", "maintenanceRemarks"),
    )
    attended_by: Optional[str] = Field(
        default=None,
        max_length=150,
        validation_alias=AliasChoices("attended_by", "attendedBy"),
    )
    maintenance_incharge_sig: Optional[str] = Field(
        default=None,
        max_length=150,
        validation_alias=AliasChoices(
            "maintenance_incharge_sig", "maintenanceInchargeSig"
        ),
    )
    spare_parts_used: list[MouldBreakdownSparePartIn] = Field(
        default_factory=list,
        validation_alias=AliasChoices("spare_parts_used", "sparePartsUsed"),
    )

    @field_validator("handover_at", mode="before")
    @classmethod
    def _val_handover(cls, v: Any) -> Optional[datetime]:
        return _parse_optional_datetime(v)

    @field_validator("corrective_action", mode="before")
    @classmethod
    def _val_corrective(cls, v: Any) -> str:
        cleaned = _clean_text(v)
        if not cleaned:
            raise ValueError("corrective_action is required.")
        return cleaned

    @field_validator(
        "root_cause",
        "preventive_action",
        "maintenance_remarks",
        "attended_by",
        "maintenance_incharge_sig",
        mode="before",
    )
    @classmethod
    def _val_opt_str(cls, v: Any) -> Optional[str]:
        return _clean_text(v)


class MouldBreakdownCloseIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    production_incharge_sig: Optional[str] = Field(
        default=None,
        max_length=150,
        validation_alias=AliasChoices(
            "production_incharge_sig", "productionInchargeSig"
        ),
    )
    mould_start_time: Optional[datetime] = Field(
        default=None,
        validation_alias=AliasChoices(
            "mould_start_time", "mouldStartTime", "actual_repair_completion_time"
        ),
    )
    admin_remarks: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("admin_remarks", "adminRemarks"),
    )

    @field_validator("mould_start_time", mode="before")
    @classmethod
    def _val_start(cls, v: Any) -> Optional[datetime]:
        return _parse_optional_datetime(v)

    @field_validator("production_incharge_sig", "admin_remarks", mode="before")
    @classmethod
    def _val_opt_str(cls, v: Any) -> Optional[str]:
        return _clean_text(v)


class MouldBreakdownOut(BaseModel):
    mould_breakdown_id: int
    breakdown_code: str
    mould_id: int
    part_no: Optional[str] = None
    mould_name: Optional[str] = None
    machine_id: Optional[int] = None
    machine_name_no: Optional[str] = None
    breakdown_date: date
    shift: Optional[str] = None
    raised_at: datetime
    problem_description: str
    priority: str
    complain_by: str
    raised_by_user_id: int
    attended_by: Optional[str] = None
    assigned_engineer_id: Optional[int] = None
    corrective_action: Optional[str] = None
    root_cause: Optional[str] = None
    preventive_action: Optional[str] = None
    maintenance_remarks: Optional[str] = None
    handover_at: Optional[datetime] = None
    mould_start_time: Optional[datetime] = None
    resolved_at: Optional[datetime] = None
    resolved_by_user_id: Optional[int] = None
    maintenance_incharge_sig: Optional[str] = None
    downtime_minutes: Optional[int] = None
    category: str
    requires_rca: bool
    production_incharge_sig: Optional[str] = None
    actual_repair_completion_time: Optional[datetime] = None
    closed_by_user_id: Optional[int] = None
    closed_at: Optional[datetime] = None
    admin_remarks: Optional[str] = None
    status: str
    is_active: bool
    spare_parts_used: list[MouldBreakdownSparePartOut] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class MouldBreakdownSingleResponse(BaseModel):
    success: bool = True
    message: str
    data: MouldBreakdownOut


class MouldBreakdownListResponse(BaseModel):
    success: bool = True
    total: int
    page: int
    page_size: int
    items: list[MouldBreakdownOut]


class MouldBreakdownDeleteResponse(BaseModel):
    success: bool = True
    message: str
    mould_breakdown_id: int
    restored_parts_count: int = 0
