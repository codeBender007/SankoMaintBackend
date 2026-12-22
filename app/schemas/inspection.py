from datetime import date, datetime
import re
from typing import Any, Literal, Optional

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator

InspectionStatusType = Literal[
    "OPEN",
    "DRAFT",
    "IN_PROGRESS",
    "PENDING_ENGINEER_REVIEW",
    "PENDING_ADMIN_APPROVAL",
    "REJECTED",
    "CLOSED",
]
InspectionFrequencyType = Literal["Daily", "Weekly", "Monthly"]
InspectionEntryStatusType = Literal["OK", "NOT_OK", "NOT_CHECKED"]

_DATE_FORMATS = (
    "%Y-%m-%d",
    "%d.%m.%Y",
    "%d-%m-%Y",
    "%d/%m/%Y",
)

_MONTH_YEAR_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def _clean_text(value: Any, max_length: Optional[int] = None) -> Optional[str]:
    if value is None:
        return None
    cleaned = str(value).strip()
    if not cleaned:
        return None
    if max_length is not None and len(cleaned) > max_length:
        cleaned = cleaned[:max_length]
    return cleaned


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
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text_val, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Invalid date format: '{value}'. Expected YYYY-MM-DD or DD.MM.YYYY.")


def _parse_optional_int_id(value: Any) -> Optional[int]:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError("Invalid integer ID.")
    if isinstance(value, int):
        return value
    text_val = str(value).strip()
    if not text_val or text_val.lower() in {"null", "none", "nan"}:
        return None
    try:
        return int(text_val)
    except ValueError as exc:
        raise ValueError(f"Invalid integer ID: '{value}'.") from exc


def _normalize_frequency(value: Any) -> str:
    if value is None or str(value).strip() == "":
        return "Daily"
    key = str(value).strip().lower()
    mapping = {"daily": "Daily", "weekly": "Weekly", "monthly": "Monthly"}
    if key in mapping:
        return mapping[key]
    raise ValueError("frequency must be one of: Daily, Weekly, Monthly.")


def _normalize_month_year(value: Any) -> str:
    if isinstance(value, (date, datetime)):
        return value.strftime("%Y-%m")
    text_val = str(value or "").strip()
    if not text_val:
        raise ValueError("month_year is required (format YYYY-MM).")
    if _MONTH_YEAR_RE.match(text_val):
        return text_val
    # Accept full date string like '2026-11-28' -> '2026-11'
    parsed = _parse_optional_date(text_val)
    if parsed is not None:
        return parsed.strftime("%Y-%m")
    raise ValueError(f"Invalid month_year '{value}'. Expected YYYY-MM (e.g. '2026-11').")


def _normalize_entry_status(value: Any) -> str:
    if value is None or str(value).strip() == "":
        return "NOT_CHECKED"
    key = str(value).strip().upper().replace(" ", "_").replace("-", "_")
    if key in {"OK", "PASS", "✓", "YES", "Y"}:
        return "OK"
    if key in {"NOT_OK", "NG", "FAIL", "FAILED", "X", "✕", "NO", "N"}:
        return "NOT_OK"
    if key in {"NOT_CHECKED", "NA", "N/A", "PENDING", "NONE", "—"}:
        return "NOT_CHECKED"
    raise ValueError("Entry status must be one of: OK, NOT_OK, NOT_CHECKED.")


# ---------------------------------------------------------------------------
# Child Section Input Schemas (Daily Entries & Observations)
# ---------------------------------------------------------------------------


class InspectionDailyEntryIn(BaseModel):
    checkpoint_id: Optional[int] = Field(
        default=None,
        ge=1,
        validation_alias=AliasChoices("checkpoint_id", "checkpointId"),
    )
    s_no: Optional[int] = Field(
        default=None,
        ge=1,
        validation_alias=AliasChoices("s_no", "sNo", "sno", "cp_no", "cpNo"),
    )
    day_of_month: int = Field(
        ...,
        ge=1,
        le=31,
        validation_alias=AliasChoices("day_of_month", "dayOfMonth", "day"),
    )
    value_text: Optional[str] = Field(
        default=None,
        max_length=100,
        validation_alias=AliasChoices("value_text", "valueText", "value", "reading"),
    )
    status: InspectionEntryStatusType = Field(
        default="NOT_CHECKED",
        validation_alias=AliasChoices("status", "mark", "result"),
    )
    performed_by_initial: Optional[str] = Field(
        default=None,
        max_length=30,
        validation_alias=AliasChoices("performed_by_initial", "performedByInitial", "performedBy"),
    )
    verified_by_initial: Optional[str] = Field(
        default=None,
        max_length=30,
        validation_alias=AliasChoices("verified_by_initial", "verifiedByInitial", "verifiedBy"),
    )

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @field_validator("checkpoint_id", "s_no", mode="before")
    @classmethod
    def validate_ids(cls, value: Any) -> Optional[int]:
        return _parse_optional_int_id(value)

    @field_validator("day_of_month", mode="before")
    @classmethod
    def validate_day(cls, value: Any) -> int:
        parsed = _parse_optional_int_id(value)
        if parsed is None or not (1 <= parsed <= 31):
            raise ValueError("day_of_month must be between 1 and 31.")
        return parsed

    @field_validator("value_text", mode="before")
    @classmethod
    def validate_value_text(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=100)

    @field_validator("status", mode="before")
    @classmethod
    def validate_status(cls, value: Any) -> str:
        return _normalize_entry_status(value)

    @field_validator("performed_by_initial", "verified_by_initial", mode="before")
    @classmethod
    def validate_initials(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=30)


class InspectionObservationIn(BaseModel):
    obs_date: Optional[date] = Field(
        default=None,
        validation_alias=AliasChoices("obs_date", "obsDate", "date"),
    )
    cp_no: Optional[str] = Field(
        default=None,
        max_length=30,
        validation_alias=AliasChoices("cp_no", "cpNo", "checkpointNo"),
    )
    observation_and_action: str = Field(
        ...,
        min_length=1,
        validation_alias=AliasChoices(
            "observation_and_action", "observationAndAction", "observation", "obs"
        ),
    )

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @field_validator("obs_date", mode="before")
    @classmethod
    def validate_obs_date(cls, value: Any) -> Optional[date]:
        return _parse_optional_date(value)

    @field_validator("cp_no", mode="before")
    @classmethod
    def validate_cp_no(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=30)

    @field_validator("observation_and_action", mode="before")
    @classmethod
    def validate_obs_text(cls, value: Any) -> str:
        cleaned = _clean_text(value)
        if not cleaned:
            raise ValueError("observation_and_action is required.")
        return cleaned


# ---------------------------------------------------------------------------
# Parent Input Schemas (Create, Schedule Update, 3-Stage Workflow Actions)
# ---------------------------------------------------------------------------


class InspectionCreate(BaseModel):
    """Create a monthly STD/MNT/F04 Inspection CheckSheet (Admin & Maintenance Engineer ONLY)."""

    machine_id: int = Field(
        ...,
        ge=1,
        validation_alias=AliasChoices("machine_id", "machineId", "MachineId"),
    )
    sub_machine_id: Optional[int] = Field(
        default=None,
        ge=1,
        validation_alias=AliasChoices("sub_machine_id", "subMachineId", "SubMachineId"),
    )
    doc_no: str = Field(
        default="STD/MNT/F04",
        max_length=50,
        validation_alias=AliasChoices("doc_no", "docNo"),
    )
    rev_no: str = Field(
        default="00",
        max_length=20,
        validation_alias=AliasChoices("rev_no", "revNo"),
    )
    rev_date: Optional[date] = Field(
        default=None,
        validation_alias=AliasChoices("rev_date", "revDate"),
    )
    month_year: str = Field(
        ...,
        validation_alias=AliasChoices("month_year", "monthYear", "inspectionDate", "scheduled_date", "scheduledDate"),
    )
    frequency: InspectionFrequencyType = Field(
        default="Daily",
        validation_alias=AliasChoices("frequency", "Frequency", "inspection_type", "inspectionType"),
    )
    prepared_by: Optional[str] = Field(
        default=None,
        max_length=150,
        validation_alias=AliasChoices("prepared_by", "preparedBy"),
    )
    approved_by: Optional[str] = Field(
        default=None,
        max_length=150,
        validation_alias=AliasChoices("approved_by", "approvedBy"),
    )
    assigned_technician_id: Optional[int] = Field(
        default=None,
        ge=1,
        validation_alias=AliasChoices("assigned_technician_id", "assignedTechnicianId", "technicianId"),
    )
    assigned_engineer_id: Optional[int] = Field(
        default=None,
        ge=1,
        validation_alias=AliasChoices("assigned_engineer_id", "assignedEngineerId", "engineerId"),
    )
    daily_entries: list[InspectionDailyEntryIn] = Field(
        default_factory=list,
        validation_alias=AliasChoices("daily_entries", "dailyEntries", "entries"),
    )
    observations: list[InspectionObservationIn] = Field(
        default_factory=list,
        validation_alias=AliasChoices("observations", "Observations"),
    )

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @field_validator("machine_id", mode="before")
    @classmethod
    def validate_machine_id(cls, value: Any) -> int:
        parsed = _parse_optional_int_id(value)
        if parsed is None or parsed < 1:
            raise ValueError("Valid machine_id is required.")
        return parsed

    @field_validator("sub_machine_id", "assigned_technician_id", "assigned_engineer_id", mode="before")
    @classmethod
    def validate_optional_ids(cls, value: Any) -> Optional[int]:
        return _parse_optional_int_id(value)

    @field_validator("doc_no", mode="before")
    @classmethod
    def validate_doc_no(cls, value: Any) -> str:
        return _clean_text(value, max_length=50) or "STD/MNT/F04"

    @field_validator("rev_no", mode="before")
    @classmethod
    def validate_rev_no(cls, value: Any) -> str:
        return _clean_text(value, max_length=20) or "00"

    @field_validator("rev_date", mode="before")
    @classmethod
    def validate_rev_date(cls, value: Any) -> Optional[date]:
        return _parse_optional_date(value)

    @field_validator("month_year", mode="before")
    @classmethod
    def validate_month_year(cls, value: Any) -> str:
        return _normalize_month_year(value)

    @field_validator("frequency", mode="before")
    @classmethod
    def validate_frequency(cls, value: Any) -> str:
        return _normalize_frequency(value)

    @field_validator("prepared_by", "approved_by", mode="before")
    @classmethod
    def validate_names(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=150)


class InspectionScheduleUpdate(BaseModel):
    """Update Inspection CheckSheet header metadata (Admin & Maintenance Engineer ONLY)."""

    machine_id: Optional[int] = Field(
        default=None,
        ge=1,
        validation_alias=AliasChoices("machine_id", "machineId", "MachineId"),
    )
    sub_machine_id: Optional[int] = Field(
        default=None,
        ge=1,
        validation_alias=AliasChoices("sub_machine_id", "subMachineId", "SubMachineId"),
    )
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
    month_year: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("month_year", "monthYear"),
    )
    frequency: Optional[InspectionFrequencyType] = Field(
        default=None,
        validation_alias=AliasChoices("frequency", "Frequency", "inspection_type", "inspectionType"),
    )
    prepared_by: Optional[str] = Field(
        default=None,
        max_length=150,
        validation_alias=AliasChoices("prepared_by", "preparedBy"),
    )
    approved_by: Optional[str] = Field(
        default=None,
        max_length=150,
        validation_alias=AliasChoices("approved_by", "approvedBy"),
    )
    assigned_technician_id: Optional[int] = Field(
        default=None,
        ge=1,
        validation_alias=AliasChoices("assigned_technician_id", "assignedTechnicianId", "technicianId"),
    )
    assigned_engineer_id: Optional[int] = Field(
        default=None,
        ge=1,
        validation_alias=AliasChoices("assigned_engineer_id", "assignedEngineerId", "engineerId"),
    )

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @field_validator("machine_id", "sub_machine_id", "assigned_technician_id", "assigned_engineer_id", mode="before")
    @classmethod
    def validate_ids(cls, value: Any) -> Optional[int]:
        return _parse_optional_int_id(value)

    @field_validator("doc_no", mode="before")
    @classmethod
    def validate_doc_no(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=50)

    @field_validator("rev_no", mode="before")
    @classmethod
    def validate_rev_no(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=20)

    @field_validator("rev_date", mode="before")
    @classmethod
    def validate_rev_date(cls, value: Any) -> Optional[date]:
        return _parse_optional_date(value)

    @field_validator("month_year", mode="before")
    @classmethod
    def validate_month_year(cls, value: Any) -> Optional[str]:
        if value is None or str(value).strip() == "":
            return None
        return _normalize_month_year(value)

    @field_validator("frequency", mode="before")
    @classmethod
    def validate_frequency(cls, value: Any) -> Optional[str]:
        if value is None or str(value).strip() == "":
            return None
        return _normalize_frequency(value)

    @field_validator("prepared_by", "approved_by", mode="before")
    @classmethod
    def validate_names(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=150)


class InspectionFillSubmitRequest(BaseModel):
    """Stage 1 — Technician fills daily grid entries & observations and saves or submits."""

    prepared_by: Optional[str] = Field(
        default=None,
        max_length=150,
        validation_alias=AliasChoices("prepared_by", "preparedBy"),
    )
    daily_entries: Optional[list[InspectionDailyEntryIn]] = Field(
        default=None,
        validation_alias=AliasChoices("daily_entries", "dailyEntries", "entries"),
    )
    observations: Optional[list[InspectionObservationIn]] = Field(
        default=None,
        validation_alias=AliasChoices("observations", "Observations"),
    )
    technician_remarks: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("technician_remarks", "technicianRemarks", "remarks", "notes"),
    )

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @field_validator("prepared_by", mode="before")
    @classmethod
    def validate_prepared_by(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=150)

    @field_validator("technician_remarks", mode="before")
    @classmethod
    def validate_remarks(cls, value: Any) -> Optional[str]:
        return _clean_text(value)


class InspectionEngineerReviewRequest(BaseModel):
    """Stage 2 — Maintenance Engineer reviews Technician-submitted checksheet and submits to Admin."""

    engineer_remarks: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("engineer_remarks", "engineerRemarks", "reviewRemarks", "remarks"),
    )
    verified_by_initial: Optional[str] = Field(
        default=None,
        max_length=30,
        validation_alias=AliasChoices("verified_by_initial", "verifiedByInitial"),
    )

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @field_validator("engineer_remarks", mode="before")
    @classmethod
    def validate_remarks(cls, value: Any) -> Optional[str]:
        return _clean_text(value)

    @field_validator("verified_by_initial", mode="before")
    @classmethod
    def validate_initial(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=30)


class InspectionAdminApproveRequest(BaseModel):
    """Stage 3 — Admin approves & closes reviewed Inspection CheckSheet."""

    approved_by: Optional[str] = Field(
        default=None,
        max_length=150,
        validation_alias=AliasChoices("approved_by", "approvedBy"),
    )
    admin_remarks: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("admin_remarks", "adminRemarks", "approvalRemarks", "remarks"),
    )

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @field_validator("approved_by", mode="before")
    @classmethod
    def validate_approved_by(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=150)

    @field_validator("admin_remarks", mode="before")
    @classmethod
    def validate_remarks(cls, value: Any) -> Optional[str]:
        return _clean_text(value)


class InspectionRejectRequest(BaseModel):
    """Maintenance Engineer (Stage 2) or Admin (Stage 3) rejection request."""

    rejection_reason: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices(
            "rejection_reason",
            "rejectionReason",
            "reason",
            "remarks",
            "engineer_remarks",
            "engineerRemarks",
            "admin_remarks",
            "adminRemarks",
        ),
    )

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @field_validator("rejection_reason", mode="before")
    @classmethod
    def validate_reason(cls, value: Any) -> Optional[str]:
        return _clean_text(value)


# ---------------------------------------------------------------------------
# Output / Response Schemas
# ---------------------------------------------------------------------------


class InspectionUserRef(BaseModel):
    user_id: int
    employee_code: str
    full_name: str
    department: Optional[str] = None


class InspectionCheckPointOut(BaseModel):
    checkpoint_id: int
    s_no: int
    check_point: str
    where_to_check_spec: Optional[str] = None
    how_to_check: Optional[str] = None
    reaction_plan: Optional[str] = None
    frequency: str
    is_active: bool = True


class InspectionDailyEntryOut(BaseModel):
    entry_id: int
    inspection_id: int
    checkpoint_id: int
    s_no: Optional[int] = None
    check_point: Optional[str] = None
    day_of_month: int
    value_text: Optional[str] = None
    status: InspectionEntryStatusType
    performed_by_initial: Optional[str] = None
    verified_by_initial: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class InspectionObservationOut(BaseModel):
    obs_id: int
    inspection_id: int
    obs_date: Optional[date] = None
    cp_no: Optional[str] = None
    observation_and_action: str
    created_at: Optional[datetime] = None


class InspectionOut(BaseModel):
    inspection_id: int
    inspection_code: str
    doc_no: str
    rev_no: str
    rev_date: Optional[date] = None

    machine_id: int
    machine_name: str
    main_machine: str
    sub_machine_id: Optional[int] = None
    sub_machine_name: Optional[str] = None
    sub_category: Optional[str] = None

    month_year: str
    frequency: str
    prepared_by: Optional[str] = None
    approved_by: Optional[str] = None

    status: InspectionStatusType
    status_display: str

    created_by_user_id: int
    created_by_user: Optional[InspectionUserRef] = None
    assigned_technician_id: Optional[int] = None
    assigned_technician_user: Optional[InspectionUserRef] = None
    assigned_engineer_id: Optional[int] = None
    assigned_engineer_user: Optional[InspectionUserRef] = None

    # Stage 1: Technician
    submitted_by_user_id: Optional[int] = None
    submitted_by_user: Optional[InspectionUserRef] = None
    submitted_at: Optional[datetime] = None
    technician_remarks: Optional[str] = None

    # Stage 2: Maintenance Engineer
    reviewed_by_user_id: Optional[int] = None
    reviewed_by_user: Optional[InspectionUserRef] = None
    reviewed_at: Optional[datetime] = None
    engineer_remarks: Optional[str] = None

    # Stage 3: Admin
    approved_by_user_id: Optional[int] = None
    approved_by_user: Optional[InspectionUserRef] = None
    approved_at: Optional[datetime] = None
    closed_by_user_id: Optional[int] = None
    closed_by_user: Optional[InspectionUserRef] = None
    closed_at: Optional[datetime] = None
    admin_remarks: Optional[str] = None
    rejection_reason: Optional[str] = None

    # Normalized Child Tables
    daily_entries: list[InspectionDailyEntryOut] = Field(default_factory=list)
    observations: list[InspectionObservationOut] = Field(default_factory=list)

    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class InspectionCheckPointListResponse(BaseModel):
    success: bool = True
    total: int
    checkpoints: list[InspectionCheckPointOut] = Field(default_factory=list)


class InspectionListResponse(BaseModel):
    success: bool = True
    total: int
    page: int
    page_size: int
    total_pages: int
    items: list[InspectionOut] = Field(default_factory=list)


class InspectionSingleResponse(BaseModel):
    success: bool = True
    inspection: InspectionOut


class InspectionMutationResponse(BaseModel):
    success: bool = True
    message: str
    inspection: InspectionOut


class InspectionDeleteResponse(BaseModel):
    success: bool = True
    message: str
    deleted_inspection_id: int
    deleted_inspection_code: str
