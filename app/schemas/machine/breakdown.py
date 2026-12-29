from datetime import date, datetime
import re
from typing import Any, Literal, Optional

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator

from app.schemas.machine.spare_part import (
    BreakdownSparePartUsedIn,
    BreakdownSparePartUsedOut,
)

BreakdownPriority = Literal["Critical", "High", "Medium", "Low"]
BreakdownCategory = Literal["Minor", "Major"]
BreakdownStatus = Literal[
    "Pending Engineer Update",
    "Pending Prod Eng Sign-off",
    "Resolved",
    "Pending RCA",
    "Pending Admin Approval",
    "Closed",
]

_DATETIME_FORMATS = (
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%dT%H:%M",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%d.%m.%Y %H:%M:%S",
    "%d.%m.%Y %H:%M",
    "%d-%m-%Y %H:%M:%S",
    "%d-%m-%Y %H:%M",
    "%d/%m/%Y %H:%M:%S",
    "%d/%m/%Y %H:%M",
)

_DATE_FORMATS = (
    "%Y-%m-%d",
    "%d.%m.%Y",
    "%d-%m-%Y",
    "%d/%m/%Y",
)


def _clean_text(value: Any, max_length: Optional[int] = None) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if max_length is not None and len(text) > max_length:
        text = text[:max_length]
    return text


def _parse_optional_date(value: Any) -> Optional[date]:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None
    if "T" in text:
        text = text.split("T", 1)[0]
    elif " " in text:
        text = text.split(" ", 1)[0]
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Invalid date format: '{value}'. Expected YYYY-MM-DD.")


def _parse_optional_datetime(value: Any) -> Optional[datetime]:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=None)
    text = str(value).strip()
    if not text:
        return None
    # Handle ISO strings with timezone suffix (Z or +05:30)
    try:
        iso_candidate = text[:-1] + "+00:00" if text.endswith("Z") else text
        parsed = datetime.fromisoformat(iso_candidate)
        return parsed.replace(tzinfo=None)
    except ValueError:
        pass
    for fmt in _DATETIME_FORMATS:
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    raise ValueError(
        f"Invalid datetime format: '{value}'. Expected ISO format (YYYY-MM-DDTHH:MM)."
    )


def _parse_optional_time_str(value: Any) -> Optional[str]:
    if value is None or value == "":
        return None
    text = str(value).strip()
    if not text:
        return None
    match = re.fullmatch(r"(\d{1,2}):(\d{2})(?::(\d{2}))?", text)
    if not match:
        raise ValueError(f"Invalid time format: '{value}'. Expected HH:MM.")
    hh, mm = int(match.group(1)), int(match.group(2))
    if not (0 <= hh <= 23 and 0 <= mm <= 59):
        raise ValueError(f"Invalid time value: '{value}'.")
    return f"{hh:02d}:{mm:02d}"


def _parse_optional_int_id(value: Any) -> Optional[int]:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError("Invalid integer ID.")
    if isinstance(value, int):
        return value
    text = str(value).strip()
    if not text or text.lower() in {"null", "none", "nan"}:
        return None
    try:
        return int(text)
    except ValueError as exc:
        raise ValueError(f"Invalid integer ID: '{value}'.") from exc


# ---------------------------------------------------------------------------
# Input Schemas (Stage 1 Raise, Stage 2 Resolve, Stage 3 Close, Admin Edit)
# ---------------------------------------------------------------------------


class BreakdownCreate(BaseModel):
    """Stage 1 — Production Engineer raises a new Breakdown Call Slip."""

    machine_id: int = Field(
        ...,
        ge=1,
        validation_alias=AliasChoices("machineId", "machine_id", "MachineId"),
    )
    sub_machine_id: Optional[int] = Field(
        default=None,
        ge=1,
        validation_alias=AliasChoices(
            "subMachineId", "sub_machine_id", "SubMachineId"
        ),
    )
    machine_name_no: Optional[str] = Field(
        default=None,
        max_length=450,
        validation_alias=AliasChoices("machineNameNo", "machine_name_no"),
    )
    breakdown_date: Optional[date] = Field(
        default=None,
        validation_alias=AliasChoices("date", "breakdownDate", "breakdown_date"),
    )
    breakdown_time: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("time", "breakdownTime", "breakdown_time"),
    )
    raised_at: Optional[datetime] = Field(
        default=None,
        validation_alias=AliasChoices(
            "raised_at",
            "raisedAt",
            "startTime",
            "breakdownStartTime",
            "breakdown_start_time",
        ),
    )
    problem_description: str = Field(
        ...,
        min_length=1,
        validation_alias=AliasChoices(
            "problemDescription",
            "problem_description",
            "issueDescription",
            "description",
        ),
    )
    priority: BreakdownPriority = Field(
        default="Medium",
        validation_alias=AliasChoices("priority", "Priority"),
    )
    complain_by: Optional[str] = Field(
        default=None,
        max_length=150,
        validation_alias=AliasChoices(
            "complainBy", "complain_by", "reportedBy", "reported_by"
        ),
    )
    attended_by: Optional[str] = Field(
        default=None,
        max_length=150,
        validation_alias=AliasChoices(
            "attendedBy", "attended_by", "assignedEngineer", "assigned_engineer"
        ),
    )
    spare_parts_used: list[BreakdownSparePartUsedIn] = Field(
        default_factory=list,
        validation_alias=AliasChoices("spare_parts_used", "sparePartsUsed"),
    )
    assigned_engineer_id: Optional[int] = Field(
        default=None,
        ge=1,
        validation_alias=AliasChoices("assignedEngineerId", "assigned_engineer_id"),
    )
    machineStartTime: Optional[datetime] = Field(
        default=None,
        validation_alias=AliasChoices("machineStartTime", "machine_start_time"),
    )
    preventiveAction: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("preventiveAction", "preventive_action"),
    )

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @field_validator("machine_id", mode="before")
    @classmethod
    def validate_machine_id(cls, value: Any) -> int:
        parsed = _parse_optional_int_id(value)
        if parsed is None or parsed < 1:
            raise ValueError("Valid machineId is required.")
        return parsed

    @field_validator("sub_machine_id", "assigned_engineer_id", mode="before")
    @classmethod
    def validate_optional_ids(cls, value: Any) -> Optional[int]:
        return _parse_optional_int_id(value)

    @field_validator("breakdown_date", mode="before")
    @classmethod
    def validate_date(cls, value: Any) -> Optional[date]:
        return _parse_optional_date(value)

    @field_validator("breakdown_time", mode="before")
    @classmethod
    def validate_time(cls, value: Any) -> Optional[str]:
        return _parse_optional_time_str(value)

    @field_validator("raised_at", "machineStartTime", mode="before")
    @classmethod
    def validate_raised_at(cls, value: Any) -> Optional[datetime]:
        return _parse_optional_datetime(value)

    @field_validator("problem_description", mode="before")
    @classmethod
    def validate_problem_description(cls, value: Any) -> str:
        cleaned = _clean_text(value)
        if not cleaned:
            raise ValueError("problemDescription is required.")
        return cleaned

    @field_validator("machine_name_no", mode="before")
    @classmethod
    def validate_machine_name_no(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=450)

    @field_validator("complain_by", "attended_by", mode="before")
    @classmethod
    def validate_names(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=150)

    @field_validator("preventiveAction", mode="before")
    @classmethod
    def validate_preventive_action(cls, value: Any) -> Optional[str]:
        return _clean_text(value)

    @field_validator("priority", mode="before")
    @classmethod
    def validate_priority(cls, value: Any) -> str:
        if value is None or str(value).strip() == "":
            return "Medium"
        norm = str(value).strip().capitalize()
        if norm not in {"Critical", "High", "Medium", "Low"}:
            raise ValueError(
                "Priority must be one of: Critical, High, Medium, Low."
            )
        return norm


class BreakdownResolve(BaseModel):
    """Stage 2 — Maintenance Engineer submits corrective action & handover time."""

    corrective_action: str = Field(
        ...,
        min_length=1,
        validation_alias=AliasChoices(
            "correctiveAction",
            "corrective_action",
            "actionTaken",
            "action_taken",
        ),
    )
    root_cause: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("rootCause", "root_cause"),
    )
    preventiveAction: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("preventiveAction", "preventive_action"),
    )
    maintenance_remarks: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices(
            "maintenanceRemarks", "maintenance_remarks", "remarks"
        ),
    )
    handover_at: Optional[datetime] = Field(
        default=None,
        validation_alias=AliasChoices(
            "handoverDateTime",
            "handover_date_time",
            "handover_at",
            "machineHandoverTime",
            "machine_handover_time",
        ),
    )
    resolved_at: Optional[datetime] = Field(
        default=None,
        validation_alias=AliasChoices(
            "resolvedAt",
            "resolved_at",
            "actualRepairCompletionTime",
        ),
    )
    machineStartTime: Optional[datetime] = Field(
        default=None,
        validation_alias=AliasChoices("machineStartTime", "machine_start_time"),
    )
    maintenance_incharge_sig: Optional[str] = Field(
        default=None,
        max_length=150,
        validation_alias=AliasChoices(
            "maintenanceInchargeSig", "maintenance_incharge_sig"
        ),
    )
    attended_by: Optional[str] = Field(
        default=None,
        max_length=150,
        validation_alias=AliasChoices(
            "attendedBy", "attended_by", "assignedEngineer", "assigned_engineer"
        ),
    )
    spare_parts_used: list[BreakdownSparePartUsedIn] = Field(
        default_factory=list,
        validation_alias=AliasChoices("spare_parts_used", "sparePartsUsed"),
    )

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @field_validator("corrective_action", mode="before")
    @classmethod
    def validate_corrective_action(cls, value: Any) -> str:
        cleaned = _clean_text(value)
        if not cleaned:
            raise ValueError("correctiveAction is required.")
        return cleaned

    @field_validator("root_cause", "preventiveAction", "maintenance_remarks", mode="before")
    @classmethod
    def validate_optional_texts(cls, value: Any) -> Optional[str]:
        return _clean_text(value)

    @field_validator("handover_at", "resolved_at", "machineStartTime", mode="before")
    @classmethod
    def validate_resolved_at(cls, value: Any) -> Optional[datetime]:
        return _parse_optional_datetime(value)

    @field_validator("maintenance_incharge_sig", "attended_by", mode="before")
    @classmethod
    def validate_sigs(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=150)


class BreakdownClose(BaseModel):
    """Stage 3 — Production Engineer sign-off / closure (<= 30 min rule) or Admin closure."""

    production_incharge_sig: Optional[str] = Field(
        default=None,
        max_length=150,
        validation_alias=AliasChoices(
            "productionInchargeSig", "production_incharge_sig"
        ),
    )
    admin_remarks: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("adminRemarks", "admin_remarks", "remarks"),
    )
    closed_at: Optional[datetime] = Field(
        default=None,
        validation_alias=AliasChoices("closedAt", "closed_at"),
    )
    machineStartTime: Optional[datetime] = Field(
        default=None,
        validation_alias=AliasChoices("machineStartTime", "machine_start_time"),
    )
    preventiveAction: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("preventiveAction", "preventive_action"),
    )

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @field_validator("production_incharge_sig", mode="before")
    @classmethod
    def validate_prod_sig(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=150)

    @field_validator("admin_remarks", "preventiveAction", mode="before")
    @classmethod
    def validate_remarks(cls, value: Any) -> Optional[str]:
        return _clean_text(value)

    @field_validator("closed_at", "machineStartTime", mode="before")
    @classmethod
    def validate_closed_at(cls, value: Any) -> Optional[datetime]:
        return _parse_optional_datetime(value)


class BreakdownAdminUpdate(BaseModel):
    """Admin full edit matching BreakdownManagement.jsx edit mode."""

    machine_id: Optional[int] = Field(
        default=None,
        ge=1,
        validation_alias=AliasChoices("machineId", "machine_id", "MachineId"),
    )
    sub_machine_id: Optional[int] = Field(
        default=None,
        ge=1,
        validation_alias=AliasChoices(
            "subMachineId", "sub_machine_id", "SubMachineId"
        ),
    )
    machine_name_no: Optional[str] = Field(
        default=None,
        max_length=450,
        validation_alias=AliasChoices("machineNameNo", "machine_name_no"),
    )
    breakdown_date: Optional[date] = Field(
        default=None,
        validation_alias=AliasChoices("date", "breakdownDate", "breakdown_date"),
    )
    breakdown_time: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("time", "breakdownTime", "breakdown_time"),
    )
    raised_at: Optional[datetime] = Field(
        default=None,
        validation_alias=AliasChoices(
            "raised_at", "raisedAt", "startTime", "breakdownStartTime"
        ),
    )
    problem_description: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("problemDescription", "problem_description"),
    )
    priority: Optional[BreakdownPriority] = Field(
        default=None,
        validation_alias=AliasChoices("priority", "Priority"),
    )
    complain_by: Optional[str] = Field(
        default=None,
        max_length=150,
        validation_alias=AliasChoices("complainBy", "complain_by", "reportedBy"),
    )
    attended_by: Optional[str] = Field(
        default=None,
        max_length=150,
        validation_alias=AliasChoices("attendedBy", "attended_by", "assignedEngineer"),
    )
    assigned_engineer_id: Optional[int] = Field(
        default=None,
        ge=1,
        validation_alias=AliasChoices("assignedEngineerId", "assigned_engineer_id"),
    )
    corrective_action: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("correctiveAction", "corrective_action"),
    )
    root_cause: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("rootCause", "root_cause"),
    )
    preventiveAction: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("preventiveAction", "preventive_action"),
    )
    maintenance_remarks: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices(
            "maintenanceRemarks", "maintenance_remarks", "remarks"
        ),
    )
    handover_at: Optional[datetime] = Field(
        default=None,
        validation_alias=AliasChoices(
            "handoverDateTime",
            "handover_date_time",
            "handover_at",
            "machineHandoverTime",
            "machine_handover_time",
            "resolvedAt",
            "resolved_at",
        ),
    )
    machineStartTime: Optional[datetime] = Field(
        default=None,
        validation_alias=AliasChoices("machineStartTime", "machine_start_time"),
    )
    maintenance_incharge_sig: Optional[str] = Field(
        default=None,
        max_length=150,
        validation_alias=AliasChoices(
            "maintenanceInchargeSig", "maintenance_incharge_sig"
        ),
    )
    production_incharge_sig: Optional[str] = Field(
        default=None,
        max_length=150,
        validation_alias=AliasChoices(
            "productionInchargeSig", "production_incharge_sig"
        ),
    )
    admin_remarks: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("adminRemarks", "admin_remarks"),
    )
    status: Optional[BreakdownStatus] = Field(
        default=None,
        validation_alias=AliasChoices("status", "Status"),
    )

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @field_validator("machine_id", "sub_machine_id", "assigned_engineer_id", mode="before")
    @classmethod
    def validate_ids(cls, value: Any) -> Optional[int]:
        return _parse_optional_int_id(value)

    @field_validator("breakdown_date", mode="before")
    @classmethod
    def validate_date(cls, value: Any) -> Optional[date]:
        return _parse_optional_date(value)

    @field_validator("breakdown_time", mode="before")
    @classmethod
    def validate_time(cls, value: Any) -> Optional[str]:
        return _parse_optional_time_str(value)

    @field_validator("raised_at", "handover_at", "machineStartTime", mode="before")
    @classmethod
    def validate_datetimes(cls, value: Any) -> Optional[datetime]:
        return _parse_optional_datetime(value)

    @field_validator("problem_description", "corrective_action", "root_cause", "preventiveAction", "maintenance_remarks", "admin_remarks", mode="before")
    @classmethod
    def validate_texts(cls, value: Any) -> Optional[str]:
        return _clean_text(value)

    @field_validator("machine_name_no", mode="before")
    @classmethod
    def validate_machine_name_no(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=450)

    @field_validator("complain_by", "attended_by", "maintenance_incharge_sig", "production_incharge_sig", mode="before")
    @classmethod
    def validate_sigs(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=150)


# ---------------------------------------------------------------------------
# Output / Response Schemas
# ---------------------------------------------------------------------------


class BreakdownUserRef(BaseModel):
    user_id: int
    employee_code: str
    full_name: str
    department: Optional[str] = None


class BreakdownOut(BaseModel):
    # Identifiers (numeric DB PK + human-readable BD-YYYY-NNN code used by frontend)
    breakdown_id: int
    id: str
    breakdownId: str

    # Linked Machine & optional Sub-Machine
    machineId: int
    machineName: str
    mainMachine: str
    machineSrNo: Optional[str] = None
    subMachineId: Optional[int] = None
    subMachineName: Optional[str] = None
    subCategory: Optional[str] = None
    machineNameNo: str

    # Stage 1: Breakdown Call Slip Start
    date: str
    time: str
    startTime: str
    breakdownDate: str
    breakdownStartTime: str
    raised_at: datetime
    problemDescription: str
    priority: str
    complainBy: str
    raised_by_user_id: int
    raisedByUser: Optional[BreakdownUserRef] = None
    attendedBy: str
    assignedEngineer: str
    assigned_engineer_id: Optional[int] = None
    assignedEngineerUser: Optional[BreakdownUserRef] = None

    # Stage 2: Maintenance Engineer Resolution
    correctiveAction: str
    rootCause: Optional[str] = None
    preventiveAction: Optional[str] = None
    preventive_action: Optional[str] = None
    maintenanceRemarks: Optional[str] = None
    handoverDateTime: str
    handover_at: Optional[datetime] = None
    machineHandoverTime: Optional[datetime] = None
    machineStartTime: Optional[datetime] = None
    machine_start_time: Optional[datetime] = None
    resolved_at: Optional[datetime] = None
    resolved_by_user_id: Optional[int] = None
    resolvedByUser: Optional[BreakdownUserRef] = None
    maintenanceInchargeSig: str

    # Downtime & 30-Minute Rule
    downtime_minutes: Optional[int] = None
    downtimeMinutes: Optional[int] = None
    category: str
    requires_rca: bool
    requiresRca: bool

    # Stage 3: Production Sign-Off & Closure
    productionInchargeSig: str
    actualRepairCompletionTime: str
    closed_by_user_id: Optional[int] = None
    closedBy: str
    closedByUser: Optional[BreakdownUserRef] = None
    closed_at: Optional[datetime] = None
    closedAt: str
    adminRemarks: str

    # Spare Parts Used during repair
    spare_parts_used: list[BreakdownSparePartUsedOut] = Field(default_factory=list)
    sparePartsUsed: list[BreakdownSparePartUsedOut] = Field(default_factory=list)

    # Status & Audit
    status: str
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class BreakdownListResponse(BaseModel):
    success: bool = True
    total: int
    page: int
    page_size: int
    total_pages: int
    breakdowns: list[BreakdownOut] = Field(default_factory=list)


class BreakdownSingleResponse(BaseModel):
    success: bool = True
    breakdown: BreakdownOut


class BreakdownMutationResponse(BaseModel):
    success: bool = True
    message: str
    breakdown: BreakdownOut


class BreakdownDeleteResponse(BaseModel):
    success: bool = True
    message: str
    deletedBreakdownId: int
    deletedBreakdownCode: str
