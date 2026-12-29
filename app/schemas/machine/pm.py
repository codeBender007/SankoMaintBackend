from datetime import date, datetime
import re
from typing import Any, Literal, Optional

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator, model_validator

PMStatusType = Literal[
    "OPEN",
    "DRAFT",
    "IN_PROGRESS",
    "PENDING_ENGINEER_REVIEW",
    "PENDING_ADMIN_APPROVAL",
    "REJECTED",
    "CLOSED",
]
PMFrequencyCode = Literal["M", "Q", "H", "Y"]
PMMonthCode = Literal[
    "JAN", "FEB", "MAR", "APR", "MAY", "JUN",
    "JUL", "AUG", "SEP", "OCT", "NOV", "DEC",
]
PMResultType = Literal["OK", "NOT_OK"]

_MONTH_CODES = (
    "JAN", "FEB", "MAR", "APR", "MAY", "JUN",
    "JUL", "AUG", "SEP", "OCT", "NOV", "DEC",
)

_FREQ_MAP = {
    "m": "M",
    "monthly": "M",
    "q": "Q",
    "quarterly": "Q",
    "h": "H",
    "half-yearly": "H",
    "half yearly": "H",
    "half_yearly": "H",
    "semi-annual": "H",
    "y": "Y",
    "yearly": "Y",
    "annual": "Y",
}

_DATE_FORMATS = (
    "%Y-%m-%d",
    "%d.%m.%Y",
    "%d-%m-%Y",
    "%d/%m/%Y",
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


def _normalize_pm_frequency(value: Any, *, default: str = "Q") -> str:
    if value is None or str(value).strip() == "":
        return default
    key = str(value).strip().lower()
    if key in _FREQ_MAP:
        return _FREQ_MAP[key]
    raise ValueError("frequency must be one of: M (Monthly), Q (Quarterly), H (Half-Yearly), Y (Yearly).")


def _normalize_month_code(value: Any) -> Optional[str]:
    if value is None or str(value).strip() == "":
        return None
    upper = str(value).strip().upper()[:3]
    if upper in _MONTH_CODES:
        return upper
    raise ValueError("month_code must be one of: JAN, FEB, MAR, APR, MAY, JUN, JUL, AUG, SEP, OCT, NOV, DEC.")


def _normalize_pm_result(value: Any) -> Optional[str]:
    if value is None or str(value).strip() == "":
        return None
    key = str(value).strip().upper().replace(" ", "_").replace("-", "_")
    if key in {"OK", "PASS", "✓", "YES", "Y"}:
        return "OK"
    if key in {"NOT_OK", "NOTOK", "NG", "FAIL", "FAILED", "X", "✕", "NO", "N"}:
        return "NOT_OK"
    raise ValueError("Result must be one of: OK, NOT_OK.")


# ---------------------------------------------------------------------------
# Child Section Input Schema (PMCheckItems — 52+ Area-wise Rows)
# ---------------------------------------------------------------------------


class PMCheckItemIn(BaseModel):
    s_no: str = Field(
        ...,
        min_length=1,
        max_length=20,
        validation_alias=AliasChoices("s_no", "sNo", "sno", "no"),
    )
    area: str = Field(
        default="IMM",
        max_length=50,
        validation_alias=AliasChoices("area", "Area", "areaGroup"),
    )
    check_point: str = Field(
        ...,
        min_length=1,
        max_length=500,
        validation_alias=AliasChoices("check_point", "checkPoint", "checkpoint"),
    )
    procedure_text: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("procedure_text", "procedureText", "procedure"),
    )
    checking_method: Optional[str] = Field(
        default=None,
        max_length=200,
        validation_alias=AliasChoices("checking_method", "checkingMethod", "method"),
    )
    specification: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("specification", "Specification"),
    )
    frequency: PMFrequencyCode = Field(
        default="Q",
        validation_alias=AliasChoices("frequency", "freq", "Frequency"),
    )
    observation_before_pm: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("observation_before_pm", "observationBeforePm", "observation", "obs"),
    )
    judgement: Optional[PMResultType] = Field(
        default=None,
        validation_alias=AliasChoices("judgement", "judgment", "juge"),
    )
    action_taken_after_pm: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("action_taken_after_pm", "actionTakenAfterPm", "actionTaken", "action"),
    )
    decision: Optional[PMResultType] = Field(
        default=None,
        validation_alias=AliasChoices("decision", "Decision", "result"),
    )

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @field_validator("s_no", mode="before")
    @classmethod
    def validate_s_no(cls, value: Any) -> str:
        cleaned = _clean_text(value, max_length=20)
        if not cleaned:
            raise ValueError("s_no is required.")
        return cleaned

    @field_validator("area", mode="before")
    @classmethod
    def validate_area(cls, value: Any) -> str:
        cleaned = _clean_text(value, max_length=50)
        if not cleaned:
            return "IMM"
        area_map = {
            "img1": "IMM",
            "img2": "IMM",
            "img": "IMM",
            "imm": "IMM",
            "matl": "MAT RECEIVER",
            "mat receiver": "MAT RECEIVER",
            "mat'l receiver": "MAT RECEIVER",
            "matlreceiver": "MAT RECEIVER",
            "mtc": "MTC",
            "robot": "ROBOT",
            "robot arm": "ROBOT",
            "hrtc": "HRTC",
        }
        return area_map.get(cleaned.lower(), cleaned)

    @field_validator("check_point", mode="before")
    @classmethod
    def validate_check_point(cls, value: Any) -> str:
        cleaned = _clean_text(value, max_length=500)
        if not cleaned:
            raise ValueError("check_point is required.")
        return cleaned

    @field_validator("procedure_text", "specification", "observation_before_pm", "action_taken_after_pm", mode="before")
    @classmethod
    def validate_long_texts(cls, value: Any) -> Optional[str]:
        return _clean_text(value)

    @field_validator("checking_method", mode="before")
    @classmethod
    def validate_method(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=200)

    @field_validator("frequency", mode="before")
    @classmethod
    def validate_frequency(cls, value: Any) -> str:
        return _normalize_pm_frequency(value, default="Q")

    @field_validator("judgement", "decision", mode="before")
    @classmethod
    def validate_result(cls, value: Any) -> Optional[str]:
        return _normalize_pm_result(value)


# ---------------------------------------------------------------------------
# Parent Input Schemas (Create, Schedule Update, 3-Stage Workflow Actions)
# ---------------------------------------------------------------------------


class PMCreate(BaseModel):
    """Create / schedule a STD/MNT/F06 PM CheckSheet (Admin & Maintenance Engineer ONLY)."""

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
        default="STD/MNT/F06",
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
    model: Optional[str] = Field(
        default=None,
        max_length=200,
        validation_alias=AliasChoices("model", "Model"),
    )
    date_of_insp: Optional[date] = Field(
        default=None,
        validation_alias=AliasChoices("date_of_insp", "dateOfInsp", "scheduled_date", "scheduledDate", "inspectionDate", "date"),
    )
    start_date: Optional[date] = Field(
        default=None,
        validation_alias=AliasChoices("start_date", "startDate", "from_date", "fromDate"),
    )
    end_date: Optional[date] = Field(
        default=None,
        validation_alias=AliasChoices("end_date", "endDate", "to_date", "toDate"),
    )
    inspected_by: Optional[str] = Field(
        default=None,
        max_length=150,
        validation_alias=AliasChoices("inspected_by", "inspectedBy"),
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
    frequency: PMFrequencyCode = Field(
        default="Q",
        validation_alias=AliasChoices("frequency", "Frequency", "pmFrequency"),
    )
    month_code: Optional[PMMonthCode] = Field(
        default=None,
        validation_alias=AliasChoices("month_code", "monthCode", "selectedMonth"),
    )
    other_abnormalities: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("other_abnormalities", "otherAbnormalities"),
    )

    # Nozzle Centering Readings (CP 22)
    nozzle_top: Optional[str] = Field(default=None, max_length=50, validation_alias=AliasChoices("nozzle_top", "nozzleTop"))
    nozzle_bottom: Optional[str] = Field(default=None, max_length=50, validation_alias=AliasChoices("nozzle_bottom", "nozzleBottom"))
    nozzle_opr: Optional[str] = Field(default=None, max_length=50, validation_alias=AliasChoices("nozzle_opr", "nozzleOpr"))
    nozzle_nopr: Optional[str] = Field(default=None, max_length=50, validation_alias=AliasChoices("nozzle_nopr", "nozzleNopr"))

    # M/C Leveling Readings (CP 31)
    level_rear: Optional[str] = Field(default=None, max_length=50, validation_alias=AliasChoices("level_rear", "levelRear"))
    level_front: Optional[str] = Field(default=None, max_length=50, validation_alias=AliasChoices("level_front", "levelFront"))
    level_left: Optional[str] = Field(default=None, max_length=50, validation_alias=AliasChoices("level_left", "levelLeft"))
    level_right: Optional[str] = Field(default=None, max_length=50, validation_alias=AliasChoices("level_right", "levelRight"))

    # Voltage / Earthing Readings
    volt_rs: Optional[str] = Field(default=None, max_length=100, validation_alias=AliasChoices("volt_rs", "voltRs", "rs", "RS"))
    volt_st: Optional[str] = Field(default=None, max_length=100, validation_alias=AliasChoices("volt_st", "voltSt", "st", "ST"))
    volt_rt: Optional[str] = Field(default=None, max_length=100, validation_alias=AliasChoices("volt_rt", "voltRt", "rt", "RT"))
    volt_re: Optional[str] = Field(default=None, max_length=100, validation_alias=AliasChoices("volt_re", "voltRe", "re", "RE"))
    volt_se: Optional[str] = Field(default=None, max_length=100, validation_alias=AliasChoices("volt_se", "voltSe", "se", "SE"))
    volt_te: Optional[str] = Field(default=None, max_length=100, validation_alias=AliasChoices("volt_te", "voltTe", "te", "TE"))
    volt_ne: Optional[str] = Field(default=None, max_length=100, validation_alias=AliasChoices("volt_ne", "voltNe", "ne", "NE", "n_e", "nE"))

    # Core MTC Readings
    core_mtc_h1: Optional[str] = Field(default=None, max_length=100, validation_alias=AliasChoices("core_mtc_h1", "coreMtcH1", "coreH1"))
    core_mtc_h2: Optional[str] = Field(default=None, max_length=100, validation_alias=AliasChoices("core_mtc_h2", "coreMtcH2", "coreH2"))
    core_mtc_h3: Optional[str] = Field(default=None, max_length=100, validation_alias=AliasChoices("core_mtc_h3", "coreMtcH3", "coreH3"))
    core_mtc_avg: Optional[str] = Field(default=None, max_length=100, validation_alias=AliasChoices("core_mtc_avg", "coreMtcAvg", "coreAvg"))

    # Cavity MTC Readings
    cavity_mtc_h1: Optional[str] = Field(default=None, max_length=100, validation_alias=AliasChoices("cavity_mtc_h1", "cavityMtcH1", "cavityH1"))
    cavity_mtc_h2: Optional[str] = Field(default=None, max_length=100, validation_alias=AliasChoices("cavity_mtc_h2", "cavityMtcH2", "cavityH2"))
    cavity_mtc_h3: Optional[str] = Field(default=None, max_length=100, validation_alias=AliasChoices("cavity_mtc_h3", "cavityMtcH3", "cavityH3"))
    cavity_mtc_avg: Optional[str] = Field(default=None, max_length=100, validation_alias=AliasChoices("cavity_mtc_avg", "cavityMtcAvg", "cavityAvg"))

    checked_by: Optional[str] = Field(default=None, max_length=150, validation_alias=AliasChoices("checked_by", "checkedBy"))
    verified_by: Optional[str] = Field(default=None, max_length=150, validation_alias=AliasChoices("verified_by", "verifiedBy"))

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
    area: Optional[str] = Field(
        default=None,
        max_length=50,
        validation_alias=AliasChoices("area", "Area"),
    )
    items: list[PMCheckItemIn] = Field(
        default_factory=list,
        validation_alias=AliasChoices("items", "check_items", "checkItems", "checklistItems"),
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
        return _clean_text(value, max_length=50) or "STD/MNT/F06"

    @field_validator("rev_no", mode="before")
    @classmethod
    def validate_rev_no(cls, value: Any) -> str:
        return _clean_text(value, max_length=20) or "00"

    @field_validator("rev_date", "date_of_insp", "start_date", "end_date", mode="before")
    @classmethod
    def validate_dates(cls, value: Any) -> Optional[date]:
        return _parse_optional_date(value)

    @model_validator(mode="after")
    def validate_schedule_dates(self) -> "PMCreate":
        if self.start_date is not None and self.end_date is not None:
            if self.end_date < self.start_date:
                raise ValueError("end_date must be greater than or equal to start_date.")
        elif self.start_date is None and self.end_date is not None:
            if self.date_of_insp is None:
                raise ValueError("start_date (or date_of_insp) is required when end_date is provided.")
            if self.end_date < self.date_of_insp:
                raise ValueError("end_date must be greater than or equal to start_date.")
            self.start_date = self.date_of_insp
        elif self.start_date is not None and self.end_date is None:
            if self.date_of_insp is None:
                self.date_of_insp = self.start_date
        elif self.date_of_insp is None:
            raise ValueError("Either date_of_insp or start_date/end_date is required.")
        return self

    @field_validator("frequency", mode="before")
    @classmethod
    def validate_frequency(cls, value: Any) -> str:
        return _normalize_pm_frequency(value, default="Q")

    @field_validator("month_code", mode="before")
    @classmethod
    def validate_month_code(cls, value: Any) -> Optional[str]:
        return _normalize_month_code(value)

    @field_validator("model", mode="before")
    @classmethod
    def validate_model(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=200)

    @field_validator("inspected_by", "checked_by", "verified_by", mode="before")
    @classmethod
    def validate_names(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=150)

    @field_validator("start_time", "end_time", mode="before")
    @classmethod
    def validate_times(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=20)

    @field_validator(
        "nozzle_top", "nozzle_bottom", "nozzle_opr", "nozzle_nopr",
        "level_rear", "level_front", "level_left", "level_right",
        mode="before",
    )
    @classmethod
    def validate_readings(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=50)

    @field_validator(
        "volt_rs", "volt_st", "volt_rt", "volt_re", "volt_se", "volt_te", "volt_ne",
        "core_mtc_h1", "core_mtc_h2", "core_mtc_h3", "core_mtc_avg",
        "cavity_mtc_h1", "cavity_mtc_h2", "cavity_mtc_h3", "cavity_mtc_avg",
        mode="before",
    )
    @classmethod
    def validate_measurements(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=100)

    @field_validator("other_abnormalities", mode="before")
    @classmethod
    def validate_other_abn(cls, value: Any) -> Optional[str]:
        return _clean_text(value)

    @field_validator("area", mode="before")
    @classmethod
    def validate_area(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=50)


class PMScheduleUpdate(BaseModel):
    """Update PM CheckSheet schedule/header metadata (Admin & Maintenance Engineer ONLY)."""

    machine_id: Optional[int] = Field(default=None, ge=1, validation_alias=AliasChoices("machine_id", "machineId", "MachineId"))
    sub_machine_id: Optional[int] = Field(default=None, ge=1, validation_alias=AliasChoices("sub_machine_id", "subMachineId", "SubMachineId"))
    doc_no: Optional[str] = Field(default=None, max_length=50, validation_alias=AliasChoices("doc_no", "docNo"))
    rev_no: Optional[str] = Field(default=None, max_length=20, validation_alias=AliasChoices("rev_no", "revNo"))
    rev_date: Optional[date] = Field(default=None, validation_alias=AliasChoices("rev_date", "revDate"))
    model: Optional[str] = Field(default=None, max_length=200, validation_alias=AliasChoices("model", "Model"))
    date_of_insp: Optional[date] = Field(default=None, validation_alias=AliasChoices("date_of_insp", "dateOfInsp", "scheduled_date", "scheduledDate"))
    inspected_by: Optional[str] = Field(default=None, max_length=150, validation_alias=AliasChoices("inspected_by", "inspectedBy"))
    start_time: Optional[str] = Field(default=None, max_length=20, validation_alias=AliasChoices("start_time", "startTime"))
    end_time: Optional[str] = Field(default=None, max_length=20, validation_alias=AliasChoices("end_time", "endTime"))
    frequency: Optional[PMFrequencyCode] = Field(default=None, validation_alias=AliasChoices("frequency", "Frequency", "pmFrequency"))
    month_code: Optional[PMMonthCode] = Field(default=None, validation_alias=AliasChoices("month_code", "monthCode", "selectedMonth"))

    # Voltage / Earthing Readings
    volt_rs: Optional[str] = Field(default=None, max_length=100, validation_alias=AliasChoices("volt_rs", "voltRs", "rs", "RS"))
    volt_st: Optional[str] = Field(default=None, max_length=100, validation_alias=AliasChoices("volt_st", "voltSt", "st", "ST"))
    volt_rt: Optional[str] = Field(default=None, max_length=100, validation_alias=AliasChoices("volt_rt", "voltRt", "rt", "RT"))
    volt_re: Optional[str] = Field(default=None, max_length=100, validation_alias=AliasChoices("volt_re", "voltRe", "re", "RE"))
    volt_se: Optional[str] = Field(default=None, max_length=100, validation_alias=AliasChoices("volt_se", "voltSe", "se", "SE"))
    volt_te: Optional[str] = Field(default=None, max_length=100, validation_alias=AliasChoices("volt_te", "voltTe", "te", "TE"))
    volt_ne: Optional[str] = Field(default=None, max_length=100, validation_alias=AliasChoices("volt_ne", "voltNe", "ne", "NE", "n_e", "nE"))

    # Core MTC Readings
    core_mtc_h1: Optional[str] = Field(default=None, max_length=100, validation_alias=AliasChoices("core_mtc_h1", "coreMtcH1", "coreH1"))
    core_mtc_h2: Optional[str] = Field(default=None, max_length=100, validation_alias=AliasChoices("core_mtc_h2", "coreMtcH2", "coreH2"))
    core_mtc_h3: Optional[str] = Field(default=None, max_length=100, validation_alias=AliasChoices("core_mtc_h3", "coreMtcH3", "coreH3"))
    core_mtc_avg: Optional[str] = Field(default=None, max_length=100, validation_alias=AliasChoices("core_mtc_avg", "coreMtcAvg", "coreAvg"))

    # Cavity MTC Readings
    cavity_mtc_h1: Optional[str] = Field(default=None, max_length=100, validation_alias=AliasChoices("cavity_mtc_h1", "cavityMtcH1", "cavityH1"))
    cavity_mtc_h2: Optional[str] = Field(default=None, max_length=100, validation_alias=AliasChoices("cavity_mtc_h2", "cavityMtcH2", "cavityH2"))
    cavity_mtc_h3: Optional[str] = Field(default=None, max_length=100, validation_alias=AliasChoices("cavity_mtc_h3", "cavityMtcH3", "cavityH3"))
    cavity_mtc_avg: Optional[str] = Field(default=None, max_length=100, validation_alias=AliasChoices("cavity_mtc_avg", "cavityMtcAvg", "cavityAvg"))

    assigned_technician_id: Optional[int] = Field(default=None, ge=1, validation_alias=AliasChoices("assigned_technician_id", "assignedTechnicianId", "technicianId"))
    assigned_engineer_id: Optional[int] = Field(default=None, ge=1, validation_alias=AliasChoices("assigned_engineer_id", "assignedEngineerId", "engineerId"))

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @field_validator("machine_id", "sub_machine_id", "assigned_technician_id", "assigned_engineer_id", mode="before")
    @classmethod
    def validate_ids(cls, value: Any) -> Optional[int]:
        return _parse_optional_int_id(value)

    @field_validator("rev_date", "date_of_insp", mode="before")
    @classmethod
    def validate_dates(cls, value: Any) -> Optional[date]:
        return _parse_optional_date(value)

    @field_validator("frequency", mode="before")
    @classmethod
    def validate_frequency(cls, value: Any) -> Optional[str]:
        if value is None or str(value).strip() == "":
            return None
        return _normalize_pm_frequency(value)

    @field_validator("month_code", mode="before")
    @classmethod
    def validate_month_code(cls, value: Any) -> Optional[str]:
        return _normalize_month_code(value)

    @field_validator("doc_no", mode="before")
    @classmethod
    def validate_doc_no(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=50)

    @field_validator("rev_no", "start_time", "end_time", mode="before")
    @classmethod
    def validate_short(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=20)

    @field_validator("model", mode="before")
    @classmethod
    def validate_model(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=200)

    @field_validator("inspected_by", mode="before")
    @classmethod
    def validate_name(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=150)

    @field_validator(
        "volt_rs", "volt_st", "volt_rt", "volt_re", "volt_se", "volt_te", "volt_ne",
        "core_mtc_h1", "core_mtc_h2", "core_mtc_h3", "core_mtc_avg",
        "cavity_mtc_h1", "cavity_mtc_h2", "cavity_mtc_h3", "cavity_mtc_avg",
        mode="before",
    )
    @classmethod
    def validate_measurements(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=100)


class PMSparePartUsedIn(BaseModel):
    PartId: int = Field(
        ...,
        ge=1,
        validation_alias=AliasChoices("PartId", "part_id", "partId", "spare_part_id", "sparePartId"),
    )
    quantity_used: int = Field(
        ...,
        ge=1,
        validation_alias=AliasChoices("quantity_used", "quantityUsed", "quantity", "qty"),
    )

    model_config = ConfigDict(populate_by_name=True, extra="ignore")


class PMSparePartUsedOut(BaseModel):
    PartId: int
    part_id: int
    part_name: str
    part_code: Optional[str] = None
    quantity_used: int
    uom: Optional[str] = None


class PMFillSubmitRequest(BaseModel):
    """Stage 1 — Technician fills PM items, nozzle centering (CP 22), leveling (CP 31), timing & submits."""

    inspected_by: Optional[str] = Field(default=None, max_length=150, validation_alias=AliasChoices("inspected_by", "inspectedBy"))
    start_time: Optional[str] = Field(default=None, max_length=20, validation_alias=AliasChoices("start_time", "startTime"))
    end_time: Optional[str] = Field(default=None, max_length=20, validation_alias=AliasChoices("end_time", "endTime"))
    month_code: Optional[PMMonthCode] = Field(default=None, validation_alias=AliasChoices("month_code", "monthCode", "selectedMonth"))
    other_abnormalities: Optional[str] = Field(default=None, validation_alias=AliasChoices("other_abnormalities", "otherAbnormalities"))

    nozzle_top: Optional[str] = Field(default=None, max_length=50, validation_alias=AliasChoices("nozzle_top", "nozzleTop"))
    nozzle_bottom: Optional[str] = Field(default=None, max_length=50, validation_alias=AliasChoices("nozzle_bottom", "nozzleBottom"))
    nozzle_opr: Optional[str] = Field(default=None, max_length=50, validation_alias=AliasChoices("nozzle_opr", "nozzleOpr"))
    nozzle_nopr: Optional[str] = Field(default=None, max_length=50, validation_alias=AliasChoices("nozzle_nopr", "nozzleNopr"))

    level_rear: Optional[str] = Field(default=None, max_length=50, validation_alias=AliasChoices("level_rear", "levelRear"))
    level_front: Optional[str] = Field(default=None, max_length=50, validation_alias=AliasChoices("level_front", "levelFront"))
    level_left: Optional[str] = Field(default=None, max_length=50, validation_alias=AliasChoices("level_left", "levelLeft"))
    level_right: Optional[str] = Field(default=None, max_length=50, validation_alias=AliasChoices("level_right", "levelRight"))

    # Voltage / Earthing Readings
    volt_rs: Optional[str] = Field(default=None, max_length=100, validation_alias=AliasChoices("volt_rs", "voltRs", "rs", "RS"))
    volt_st: Optional[str] = Field(default=None, max_length=100, validation_alias=AliasChoices("volt_st", "voltSt", "st", "ST"))
    volt_rt: Optional[str] = Field(default=None, max_length=100, validation_alias=AliasChoices("volt_rt", "voltRt", "rt", "RT"))
    volt_re: Optional[str] = Field(default=None, max_length=100, validation_alias=AliasChoices("volt_re", "voltRe", "re", "RE"))
    volt_se: Optional[str] = Field(default=None, max_length=100, validation_alias=AliasChoices("volt_se", "voltSe", "se", "SE"))
    volt_te: Optional[str] = Field(default=None, max_length=100, validation_alias=AliasChoices("volt_te", "voltTe", "te", "TE"))
    volt_ne: Optional[str] = Field(default=None, max_length=100, validation_alias=AliasChoices("volt_ne", "voltNe", "ne", "NE", "n_e", "nE"))

    # Core MTC Readings
    core_mtc_h1: Optional[str] = Field(default=None, max_length=100, validation_alias=AliasChoices("core_mtc_h1", "coreMtcH1", "coreH1"))
    core_mtc_h2: Optional[str] = Field(default=None, max_length=100, validation_alias=AliasChoices("core_mtc_h2", "coreMtcH2", "coreH2"))
    core_mtc_h3: Optional[str] = Field(default=None, max_length=100, validation_alias=AliasChoices("core_mtc_h3", "coreMtcH3", "coreH3"))
    core_mtc_avg: Optional[str] = Field(default=None, max_length=100, validation_alias=AliasChoices("core_mtc_avg", "coreMtcAvg", "coreAvg"))

    # Cavity MTC Readings
    cavity_mtc_h1: Optional[str] = Field(default=None, max_length=100, validation_alias=AliasChoices("cavity_mtc_h1", "cavityMtcH1", "cavityH1"))
    cavity_mtc_h2: Optional[str] = Field(default=None, max_length=100, validation_alias=AliasChoices("cavity_mtc_h2", "cavityMtcH2", "cavityH2"))
    cavity_mtc_h3: Optional[str] = Field(default=None, max_length=100, validation_alias=AliasChoices("cavity_mtc_h3", "cavityMtcH3", "cavityH3"))
    cavity_mtc_avg: Optional[str] = Field(default=None, max_length=100, validation_alias=AliasChoices("cavity_mtc_avg", "cavityMtcAvg", "cavityAvg"))

    checked_by: Optional[str] = Field(default=None, max_length=150, validation_alias=AliasChoices("checked_by", "checkedBy"))
    items: Optional[list[PMCheckItemIn]] = Field(
        default=None,
        validation_alias=AliasChoices("items", "check_items", "checkItems", "checklistItems"),
    )
    spare_parts_used: Optional[list[PMSparePartUsedIn]] = Field(
        default=None,
        validation_alias=AliasChoices("spare_parts_used", "sparePartsUsed"),
    )
    technician_remarks: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("technician_remarks", "technicianRemarks", "remarks", "notes"),
    )

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @field_validator("month_code", mode="before")
    @classmethod
    def validate_month_code(cls, value: Any) -> Optional[str]:
        return _normalize_month_code(value)

    @field_validator("inspected_by", "checked_by", mode="before")
    @classmethod
    def validate_names(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=150)

    @field_validator("start_time", "end_time", mode="before")
    @classmethod
    def validate_times(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=20)

    @field_validator(
        "nozzle_top", "nozzle_bottom", "nozzle_opr", "nozzle_nopr",
        "level_rear", "level_front", "level_left", "level_right",
        mode="before",
    )
    @classmethod
    def validate_readings(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=50)

    @field_validator(
        "volt_rs", "volt_st", "volt_rt", "volt_re", "volt_se", "volt_te", "volt_ne",
        "core_mtc_h1", "core_mtc_h2", "core_mtc_h3", "core_mtc_avg",
        "cavity_mtc_h1", "cavity_mtc_h2", "cavity_mtc_h3", "cavity_mtc_avg",
        mode="before",
    )
    @classmethod
    def validate_measurements(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=100)

    @field_validator("other_abnormalities", "technician_remarks", mode="before")
    @classmethod
    def validate_texts(cls, value: Any) -> Optional[str]:
        return _clean_text(value)


class PMEngineerReviewRequest(BaseModel):
    """Stage 2 — Maintenance Engineer reviews Technician-submitted PM sheet and submits to Admin."""

    verified_by: Optional[str] = Field(
        default=None,
        max_length=150,
        validation_alias=AliasChoices("verified_by", "verifiedBy"),
    )
    engineer_remarks: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("engineer_remarks", "engineerRemarks", "reviewRemarks", "remarks"),
    )

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @field_validator("verified_by", mode="before")
    @classmethod
    def validate_verified_by(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=150)

    @field_validator("engineer_remarks", mode="before")
    @classmethod
    def validate_remarks(cls, value: Any) -> Optional[str]:
        return _clean_text(value)


class PMAdminApproveRequest(BaseModel):
    """Stage 3 — Admin approves & closes reviewed PM CheckSheet."""

    verified_by: Optional[str] = Field(
        default=None,
        max_length=150,
        validation_alias=AliasChoices("verified_by", "verifiedBy"),
    )
    admin_remarks: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("admin_remarks", "adminRemarks", "approvalRemarks", "remarks"),
    )

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @field_validator("verified_by", mode="before")
    @classmethod
    def validate_verified_by(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=150)

    @field_validator("admin_remarks", mode="before")
    @classmethod
    def validate_remarks(cls, value: Any) -> Optional[str]:
        return _clean_text(value)


class PMRejectRequest(BaseModel):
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


class PMUserRef(BaseModel):
    user_id: int
    employee_code: str
    full_name: str
    department: Optional[str] = None


class PMCheckItemOut(BaseModel):
    pm_item_id: int
    pm_id: int
    s_no: str
    area: str
    check_point: str
    procedure_text: Optional[str] = None
    checking_method: Optional[str] = None
    specification: Optional[str] = None
    frequency: str
    observation_before_pm: Optional[str] = None
    judgement: Optional[PMResultType] = None
    action_taken_after_pm: Optional[str] = None
    decision: Optional[PMResultType] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class PMOut(BaseModel):
    pm_id: int
    pm_code: str
    doc_no: str
    rev_no: str
    rev_date: Optional[date] = None

    machine_id: int
    machine_name: str
    main_machine: str
    sub_machine_id: Optional[int] = None
    sub_machine_name: Optional[str] = None
    sub_category: Optional[str] = None

    model: Optional[str] = None
    date_of_insp: date
    inspected_by: Optional[str] = None
    start_time: Optional[str] = None
    end_time: Optional[str] = None
    frequency: str
    month_code: Optional[str] = None
    other_abnormalities: Optional[str] = None

    # Nozzle Centering Readings (CP 22)
    nozzle_top: Optional[str] = None
    nozzle_bottom: Optional[str] = None
    nozzle_opr: Optional[str] = None
    nozzle_nopr: Optional[str] = None

    # M/C Leveling Readings (CP 31)
    level_rear: Optional[str] = None
    level_front: Optional[str] = None
    level_left: Optional[str] = None
    level_right: Optional[str] = None

    # Voltage / Earthing Readings
    volt_rs: Optional[str] = None
    volt_st: Optional[str] = None
    volt_rt: Optional[str] = None
    volt_re: Optional[str] = None
    volt_se: Optional[str] = None
    volt_te: Optional[str] = None
    volt_ne: Optional[str] = None

    # Core MTC Readings
    core_mtc_h1: Optional[str] = None
    core_mtc_h2: Optional[str] = None
    core_mtc_h3: Optional[str] = None
    core_mtc_avg: Optional[str] = None

    # Cavity MTC Readings
    cavity_mtc_h1: Optional[str] = None
    cavity_mtc_h2: Optional[str] = None
    cavity_mtc_h3: Optional[str] = None
    cavity_mtc_avg: Optional[str] = None

    checked_by: Optional[str] = None
    verified_by: Optional[str] = None

    status: PMStatusType
    status_display: str

    created_by_user_id: int
    created_by_user: Optional[PMUserRef] = None
    assigned_technician_id: Optional[int] = None
    assigned_technician_user: Optional[PMUserRef] = None
    assigned_engineer_id: Optional[int] = None
    assigned_engineer_user: Optional[PMUserRef] = None

    # Stage 1: Technician
    submitted_by_user_id: Optional[int] = None
    submitted_by_user: Optional[PMUserRef] = None
    submitted_at: Optional[datetime] = None
    technician_remarks: Optional[str] = None

    # Stage 2: Maintenance Engineer
    reviewed_by_user_id: Optional[int] = None
    reviewed_by_user: Optional[PMUserRef] = None
    reviewed_at: Optional[datetime] = None
    engineer_remarks: Optional[str] = None

    # Stage 3: Admin
    approved_by_user_id: Optional[int] = None
    approved_by_user: Optional[PMUserRef] = None
    approved_at: Optional[datetime] = None
    closed_by_user_id: Optional[int] = None
    closed_by_user: Optional[PMUserRef] = None
    closed_at: Optional[datetime] = None
    admin_remarks: Optional[str] = None
    rejection_reason: Optional[str] = None

    # Normalized Child Table (PMCheckItems)
    items: list[PMCheckItemOut] = Field(default_factory=list)
    spare_parts_used: list[PMSparePartUsedOut] = Field(default_factory=list)

    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class PMListResponse(BaseModel):
    success: bool = True
    total: int
    page: int
    page_size: int
    total_pages: int
    items: list[PMOut] = Field(default_factory=list)


class PMSingleResponse(BaseModel):
    success: bool = True
    pm: PMOut


class PMMutationResponse(BaseModel):
    success: bool = True
    message: str
    pm: PMOut
    created_count: int = 1
    scheduled_dates: list[date] = Field(default_factory=list)
    items: list[PMOut] = Field(default_factory=list)


class PMDeleteResponse(BaseModel):
    success: bool = True
    message: str
    deleted_pm_id: int
    deleted_pm_code: str


class PMCheckPointTemplateOut(BaseModel):
    s_no: str
    area: str
    check_point: str
    procedure_text: Optional[str] = None
    checking_method: Optional[str] = None
    specification: Optional[str] = None
    frequency: PMFrequencyCode


class PMCheckPointTemplateListResponse(BaseModel):
    success: bool = True
    doc_no: str = "STD/MNT/F06"
    rev_no: str = "00"
    area: Optional[str] = None
    frequency: Optional[str] = None
    sub_machine_id: Optional[int] = None
    total: int
    checkpoints: list[PMCheckPointTemplateOut] = Field(default_factory=list)


# ===========================================================================
# Daily / Weekly / Monthly PM Check Sheets (STD/MNT/F04 -> dbo.DailyPMCheckSheets)
# ===========================================================================

DailyPMFrequencyType = Literal["Daily", "Weekly", "Monthly"]
_MONTH_YEAR_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def _normalize_daily_pm_frequency(value: Any) -> str:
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
    parsed = _parse_optional_date(text_val)
    if parsed is not None:
        return parsed.strftime("%Y-%m")
    raise ValueError(f"Invalid month_year '{value}'. Expected YYYY-MM (e.g. '2026-11').")


class DailyPMCheckPointOut(BaseModel):
    s_no: int
    check_point: str
    where_to_check_spec: str
    how_to_check: str
    reaction_plan: str
    frequency: DailyPMFrequencyType


class DailyPMCheckPointListResponse(BaseModel):
    success: bool = True
    doc_no: str = "STD/MNT/F04"
    total: int
    checkpoints: list[DailyPMCheckPointOut] = Field(default_factory=list)


class DailyPMCreate(BaseModel):
    """Create a STD/MNT/F04 Daily/Weekly/Monthly PM CheckSheet (Admin & Maintenance Engineer ONLY)."""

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
    month_year: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("month_year", "monthYear", "scheduled_date", "scheduledDate", "date"),
    )
    start_date: Optional[date] = Field(
        default=None,
        validation_alias=AliasChoices("start_date", "startDate", "from_date", "fromDate"),
    )
    end_date: Optional[date] = Field(
        default=None,
        validation_alias=AliasChoices("end_date", "endDate", "to_date", "toDate"),
    )
    frequency: DailyPMFrequencyType = Field(
        default="Daily",
        validation_alias=AliasChoices("frequency", "Frequency"),
    )
    entries_data: Optional[Any] = Field(
        default=None,
        validation_alias=AliasChoices("entries_data", "entriesData", "daily_entries", "dailyEntries", "marks"),
    )
    observations_data: Optional[Any] = Field(
        default=None,
        validation_alias=AliasChoices("observations_data", "observationsData", "observations"),
    )
    revisions: Optional[Any] = Field(
        default=None,
        validation_alias=AliasChoices("revisions", "revision_history", "revisionHistory"),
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

    @field_validator("rev_date", "start_date", "end_date", mode="before")
    @classmethod
    def validate_dates(cls, value: Any) -> Optional[date]:
        return _parse_optional_date(value)

    @field_validator("month_year", mode="before")
    @classmethod
    def validate_month_year(cls, value: Any) -> Optional[str]:
        if value is None or str(value).strip() == "":
            return None
        return _normalize_month_year(value)

    @model_validator(mode="after")
    def validate_schedule_dates(self) -> "DailyPMCreate":
        if self.start_date is not None and self.end_date is not None:
            if self.end_date < self.start_date:
                raise ValueError("end_date must be greater than or equal to start_date.")
        elif self.start_date is None and self.end_date is not None:
            raise ValueError("start_date is required when end_date is provided.")
        elif self.start_date is not None and self.end_date is None:
            if self.month_year is None:
                self.month_year = self.start_date.strftime("%Y-%m")
        elif self.month_year is None:
            raise ValueError("Either month_year or start_date/end_date is required.")
        return self

    @field_validator("frequency", mode="before")
    @classmethod
    def validate_frequency(cls, value: Any) -> str:
        return _normalize_daily_pm_frequency(value)

    @field_validator("prepared_by", "approved_by", mode="before")
    @classmethod
    def validate_names(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=150)


class DailyPMScheduleUpdate(BaseModel):
    """Update Daily/Weekly/Monthly PM CheckSheet schedule/header (Admin & Maintenance Engineer ONLY)."""

    machine_id: Optional[int] = Field(default=None, ge=1, validation_alias=AliasChoices("machine_id", "machineId", "MachineId"))
    sub_machine_id: Optional[int] = Field(default=None, ge=1, validation_alias=AliasChoices("sub_machine_id", "subMachineId", "SubMachineId"))
    doc_no: Optional[str] = Field(default=None, max_length=50, validation_alias=AliasChoices("doc_no", "docNo"))
    rev_no: Optional[str] = Field(default=None, max_length=20, validation_alias=AliasChoices("rev_no", "revNo"))
    rev_date: Optional[date] = Field(default=None, validation_alias=AliasChoices("rev_date", "revDate"))
    month_year: Optional[str] = Field(default=None, validation_alias=AliasChoices("month_year", "monthYear"))
    frequency: Optional[DailyPMFrequencyType] = Field(default=None, validation_alias=AliasChoices("frequency", "Frequency"))
    prepared_by: Optional[str] = Field(default=None, max_length=150, validation_alias=AliasChoices("prepared_by", "preparedBy"))
    approved_by: Optional[str] = Field(default=None, max_length=150, validation_alias=AliasChoices("approved_by", "approvedBy"))
    assigned_technician_id: Optional[int] = Field(default=None, ge=1, validation_alias=AliasChoices("assigned_technician_id", "assignedTechnicianId", "technicianId"))
    assigned_engineer_id: Optional[int] = Field(default=None, ge=1, validation_alias=AliasChoices("assigned_engineer_id", "assignedEngineerId", "engineerId"))

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @field_validator("machine_id", "sub_machine_id", "assigned_technician_id", "assigned_engineer_id", mode="before")
    @classmethod
    def validate_ids(cls, value: Any) -> Optional[int]:
        return _parse_optional_int_id(value)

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
        return _normalize_daily_pm_frequency(value)

    @field_validator("doc_no", mode="before")
    @classmethod
    def validate_doc_no(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=50)

    @field_validator("rev_no", mode="before")
    @classmethod
    def validate_rev_no(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=20)

    @field_validator("prepared_by", "approved_by", mode="before")
    @classmethod
    def validate_names(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=150)


class DailyPMFillSubmitRequest(BaseModel):
    """Stage 1 — Technician fills Days 1..31 entries_data & observations_data and saves or submits."""

    entries_data: Optional[Any] = Field(
        default=None,
        validation_alias=AliasChoices("entries_data", "entriesData", "daily_entries", "dailyEntries", "marks"),
    )
    observations_data: Optional[Any] = Field(
        default=None,
        validation_alias=AliasChoices("observations_data", "observationsData", "observations"),
    )
    revisions: Optional[Any] = Field(
        default=None,
        validation_alias=AliasChoices("revisions", "revision_history", "revisionHistory"),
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
    spare_parts_used: Optional[list[PMSparePartUsedIn]] = Field(
        default=None,
        validation_alias=AliasChoices("spare_parts_used", "sparePartsUsed"),
    )
    technician_remarks: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("technician_remarks", "technicianRemarks", "remarks", "notes"),
    )

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @field_validator("rev_no", mode="before")
    @classmethod
    def validate_rev_no(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=20)

    @field_validator("rev_date", mode="before")
    @classmethod
    def validate_rev_date(cls, value: Any) -> Optional[date]:
        return _parse_optional_date(value)

    @field_validator("prepared_by", "approved_by", mode="before")
    @classmethod
    def validate_names(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=150)

    @field_validator("technician_remarks", mode="before")
    @classmethod
    def validate_remarks(cls, value: Any) -> Optional[str]:
        return _clean_text(value)


class DailyPMEngineerReviewRequest(BaseModel):
    """Stage 2 — Maintenance Engineer reviews Technician-submitted Daily/Weekly/Monthly PM sheet."""

    engineer_remarks: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("engineer_remarks", "engineerRemarks", "reviewRemarks", "remarks"),
    )
    observations_data: Optional[Any] = Field(
        default=None,
        validation_alias=AliasChoices("observations_data", "observationsData", "observations"),
    )
    verified_by_initials: Optional[dict[str, Any]] = Field(
        default=None,
        validation_alias=AliasChoices("verified_by_initials", "verifiedByInitials", "verifiedBy"),
    )
    active_day: Optional[int] = Field(
        default=None,
        ge=1,
        le=31,
        validation_alias=AliasChoices("active_day", "activeDay", "day_key", "dayKey"),
    )

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @field_validator("engineer_remarks", mode="before")
    @classmethod
    def validate_remarks(cls, value: Any) -> Optional[str]:
        return _clean_text(value)


class DailyPMRejectRequest(PMRejectRequest):
    """Maintenance Engineer (Stage 2) or Admin (Stage 3) rejection request for Daily/Weekly/Monthly PM."""

    observations_data: Optional[Any] = Field(
        default=None,
        validation_alias=AliasChoices("observations_data", "observationsData", "observations"),
    )
    revisions: Optional[Any] = Field(
        default=None,
        validation_alias=AliasChoices("revisions", "revision_history", "revisionHistory"),
    )
    active_day: Optional[int] = Field(
        default=None,
        ge=1,
        le=31,
        validation_alias=AliasChoices("active_day", "activeDay", "day_key", "dayKey"),
    )


class DailyPMAdminApproveRequest(BaseModel):
    """Stage 3 — Admin approves & closes reviewed Daily/Weekly/Monthly PM sheet."""

    approved_by: Optional[str] = Field(
        default=None,
        max_length=150,
        validation_alias=AliasChoices("approved_by", "approvedBy"),
    )
    admin_remarks: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("admin_remarks", "adminRemarks", "approvalRemarks", "remarks"),
    )
    observations_data: Optional[Any] = Field(
        default=None,
        validation_alias=AliasChoices("observations_data", "observationsData", "observations"),
    )
    revisions: Optional[Any] = Field(
        default=None,
        validation_alias=AliasChoices("revisions", "revision_history", "revisionHistory"),
    )
    active_day: Optional[int] = Field(
        default=None,
        ge=1,
        le=31,
        validation_alias=AliasChoices("active_day", "activeDay", "day_key", "dayKey"),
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


class DailyPMOut(BaseModel):
    daily_pm_id: int
    pm_code: str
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
    scheduled_date: Optional[date] = None
    frequency: str
    entries_data: Optional[Any] = None
    observations_data: Optional[Any] = None
    revisions: Optional[Any] = None
    prepared_by: Optional[str] = None
    approved_by: Optional[str] = None

    status: PMStatusType
    status_display: str

    created_by_user_id: int
    created_by_user: Optional[PMUserRef] = None
    assigned_technician_id: Optional[int] = None
    assigned_technician_user: Optional[PMUserRef] = None
    assigned_engineer_id: Optional[int] = None
    assigned_engineer_user: Optional[PMUserRef] = None

    # Stage 1: Technician
    submitted_by_user_id: Optional[int] = None
    submitted_by_user: Optional[PMUserRef] = None
    submitted_at: Optional[datetime] = None
    technician_remarks: Optional[str] = None

    # Stage 2: Maintenance Engineer
    reviewed_by_user_id: Optional[int] = None
    reviewed_by_user: Optional[PMUserRef] = None
    reviewed_at: Optional[datetime] = None
    engineer_remarks: Optional[str] = None

    # Stage 3: Admin
    approved_by_user_id: Optional[int] = None
    approved_by_user: Optional[PMUserRef] = None
    approved_at: Optional[datetime] = None
    closed_by_user_id: Optional[int] = None
    closed_by_user: Optional[PMUserRef] = None
    closed_at: Optional[datetime] = None
    admin_remarks: Optional[str] = None
    rejection_reason: Optional[str] = None
    spare_parts_used: list[PMSparePartUsedOut] = Field(default_factory=list)

    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class DailyPMListResponse(BaseModel):
    success: bool = True
    total: int
    page: int
    page_size: int
    total_pages: int
    items: list[DailyPMOut] = Field(default_factory=list)


class DailyPMSingleResponse(BaseModel):
    success: bool = True
    daily_pm: DailyPMOut


class DailyPMMutationResponse(BaseModel):
    success: bool = True
    message: str
    daily_pm: DailyPMOut
    created_count: int = 1
    scheduled_dates: list[date] = Field(default_factory=list)
    items: list[DailyPMOut] = Field(default_factory=list)


class DailyPMDeleteResponse(BaseModel):
    success: bool = True
    message: str
    deleted_daily_pm_id: int
    deleted_pm_code: str


# ===========================================================================
# Auxiliary PM Check Sheets (MTC / HOPPER_DRYER / VACUUM_LOADER)
# Tables: dbo.AuxiliaryPMCheckSheets, dbo.AuxiliaryPMCheckPoints, dbo.AuxiliaryPMObservations
# ===========================================================================

AuxiliaryPMType = Literal["MTC", "HOPPER_DRYER", "VACUUM_LOADER"]

_AUXILIARY_TYPE_MAP = {
    "mtc": "MTC",
    "mould temperature controller": "MTC",
    "mold temperature controller": "MTC",
    "hopper_dryer": "HOPPER_DRYER",
    "hopper dryer": "HOPPER_DRYER",
    "hopper-dryer": "HOPPER_DRYER",
    "hopperdryer": "HOPPER_DRYER",
    "hot air dryer": "HOPPER_DRYER",
    "hopper air dryer": "HOPPER_DRYER",
    "vacuum_loader": "VACUUM_LOADER",
    "vacuum loader": "VACUUM_LOADER",
    "vacuum-loader": "VACUUM_LOADER",
    "vacuumloader": "VACUUM_LOADER",
    "twin_loader": "VACUUM_LOADER",
    "twin loader": "VACUUM_LOADER",
    "twin-loader": "VACUUM_LOADER",
    "twinloader": "VACUUM_LOADER",
}


def _normalize_auxiliary_type(value: Any) -> str:
    cleaned = str(value or "").strip()
    if not cleaned:
        raise ValueError("auxiliary_type is required (MTC, HOPPER_DRYER, or VACUUM_LOADER).")
    key = cleaned.lower()
    if key in _AUXILIARY_TYPE_MAP:
        return _AUXILIARY_TYPE_MAP[key]
    upper = cleaned.upper()
    if upper in {"MTC", "HOPPER_DRYER", "VACUUM_LOADER"}:
        return upper
    raise ValueError("auxiliary_type must be one of: MTC, HOPPER_DRYER, VACUUM_LOADER.")


def _normalize_auxiliary_checkpoint_frequency(value: Any) -> str:
    if value is None or str(value).strip() == "":
        return "Daily"
    key = str(value).strip().lower()
    mapping = {
        "d": "Daily",
        "daily": "Daily",
        "w": "Weekly",
        "weekly": "Weekly",
        "m": "Monthly",
        "monthly": "Monthly",
    }
    if key in mapping:
        return mapping[key]
    raise ValueError("frequency must be one of: Daily (D), Weekly (W), Monthly (M).")


class AuxiliaryPMCheckPointTemplateOut(BaseModel):
    s_no: int
    check_point: str
    frequency: DailyPMFrequencyType
    where_to_check: Optional[str] = None
    how_to_check: Optional[str] = None
    reaction_plan: Optional[str] = None


class AuxiliaryPMCheckPointTemplateListResponse(BaseModel):
    success: bool = True
    auxiliary_type: AuxiliaryPMType
    equipment_name: str
    doc_no: str
    rev_no: str
    rev_date: Optional[date] = None
    total: int
    checkpoints: list[AuxiliaryPMCheckPointTemplateOut] = Field(default_factory=list)


class AuxiliaryPMCheckPointIn(BaseModel):
    checkpoint_id: Optional[int] = Field(
        default=None,
        validation_alias=AliasChoices("checkpoint_id", "checkpointId"),
    )
    s_no: int = Field(
        ...,
        ge=1,
        validation_alias=AliasChoices("s_no", "sNo", "sno", "no"),
    )
    check_point: Optional[str] = Field(
        default=None,
        max_length=500,
        validation_alias=AliasChoices("check_point", "checkPoint", "checkpoint"),
    )
    frequency: Optional[DailyPMFrequencyType] = Field(
        default=None,
        validation_alias=AliasChoices("frequency", "freq", "Frequency"),
    )
    where_to_check: Optional[str] = Field(
        default=None,
        max_length=500,
        validation_alias=AliasChoices("where_to_check", "whereToCheck", "where_to_check_spec", "specification"),
    )
    how_to_check: Optional[str] = Field(
        default=None,
        max_length=300,
        validation_alias=AliasChoices("how_to_check", "howToCheck"),
    )
    reaction_plan: Optional[str] = Field(
        default=None,
        max_length=500,
        validation_alias=AliasChoices("reaction_plan", "reactionPlan"),
    )
    days_data: Optional[Any] = Field(
        default=None,
        validation_alias=AliasChoices("days_data", "daysData", "days"),
    )

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @field_validator("frequency", mode="before")
    @classmethod
    def validate_frequency(cls, value: Any) -> Optional[str]:
        if value is None or str(value).strip() == "":
            return None
        return _normalize_auxiliary_checkpoint_frequency(value)

    @field_validator("check_point", "where_to_check", "reaction_plan", mode="before")
    @classmethod
    def validate_long_texts(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=500)

    @field_validator("how_to_check", mode="before")
    @classmethod
    def validate_how(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=300)


class AuxiliaryPMObservationIn(BaseModel):
    row_no: int = Field(
        ...,
        ge=1,
        le=20,
        validation_alias=AliasChoices("row_no", "rowNo", "row", "s_no", "sNo"),
    )
    obs_date: Optional[date] = Field(
        default=None,
        validation_alias=AliasChoices("obs_date", "obsDate", "date", "entry_date"),
    )
    cp_no: Optional[str] = Field(
        default=None,
        max_length=50,
        validation_alias=AliasChoices("cp_no", "cpNo"),
    )
    observation_and_actions: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices(
            "observation_and_actions",
            "observationAndActions",
            "observation_and_action",
            "observationAndAction",
            "observation",
            "obs",
            "action",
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
        return _clean_text(value, max_length=50)

    @field_validator("observation_and_actions", mode="before")
    @classmethod
    def validate_obs_text(cls, value: Any) -> Optional[str]:
        return _clean_text(value)


class AuxiliaryPMCreate(BaseModel):
    """Create an Auxiliary PM CheckSheet (MTC / HOPPER_DRYER / VACUUM_LOADER — Admin & Maintenance Engineer ONLY)."""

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
    auxiliary_type: AuxiliaryPMType = Field(
        ...,
        validation_alias=AliasChoices("auxiliary_type", "auxiliaryType", "aux_type", "auxType", "type"),
    )
    equipment_name: Optional[str] = Field(
        default=None,
        max_length=150,
        validation_alias=AliasChoices("equipment_name", "equipmentName"),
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
        validation_alias=AliasChoices("month_year", "monthYear", "scheduled_date", "scheduledDate", "date"),
    )
    start_date: Optional[date] = Field(
        default=None,
        validation_alias=AliasChoices("start_date", "startDate", "from_date", "fromDate"),
    )
    end_date: Optional[date] = Field(
        default=None,
        validation_alias=AliasChoices("end_date", "endDate", "to_date", "toDate"),
    )
    frequency: DailyPMFrequencyType = Field(
        default="Daily",
        validation_alias=AliasChoices("frequency", "Frequency"),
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
    performed_by_initials: Optional[Any] = Field(
        default=None,
        validation_alias=AliasChoices("performed_by_initials", "performedByInitials", "performedBy"),
    )
    verified_by_initials: Optional[Any] = Field(
        default=None,
        validation_alias=AliasChoices("verified_by_initials", "verifiedByInitials", "verifiedBy"),
    )
    revisions_data: Optional[Any] = Field(
        default=None,
        validation_alias=AliasChoices("revisions_data", "revisionsData", "revisions", "revision_history", "revisionHistory"),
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
    checkpoints: Optional[list[AuxiliaryPMCheckPointIn]] = Field(
        default=None,
        validation_alias=AliasChoices("checkpoints", "check_points", "checkPoints"),
    )
    observations: Optional[Any] = Field(
        default=None,
        validation_alias=AliasChoices("observations", "observations_data", "observationsData"),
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

    @field_validator("auxiliary_type", mode="before")
    @classmethod
    def validate_aux_type(cls, value: Any) -> str:
        return _normalize_auxiliary_type(value)

    @field_validator("equipment_name", "prepared_by", "approved_by", mode="before")
    @classmethod
    def validate_names(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=150)

    @field_validator("doc_no", mode="before")
    @classmethod
    def validate_doc_no(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=50)

    @field_validator("rev_no", mode="before")
    @classmethod
    def validate_rev_no(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=20)

    @field_validator("rev_date", "start_date", "end_date", mode="before")
    @classmethod
    def validate_dates(cls, value: Any) -> Optional[date]:
        return _parse_optional_date(value)

    @field_validator("month_year", mode="before")
    @classmethod
    def validate_month_year(cls, value: Any) -> Optional[str]:
        if value is None or str(value).strip() == "":
            return None
        return _normalize_month_year(value)

    @field_validator("frequency", mode="before")
    @classmethod
    def validate_frequency(cls, value: Any) -> str:
        return _normalize_daily_pm_frequency(value)

    @model_validator(mode="after")
    def validate_schedule_dates(self) -> "AuxiliaryPMCreate":
        if self.start_date is not None and self.end_date is not None:
            if self.end_date < self.start_date:
                raise ValueError("end_date must be greater than or equal to start_date.")
        elif self.start_date is None and self.end_date is not None:
            raise ValueError("start_date is required when end_date is provided.")
        elif self.start_date is not None and self.end_date is None:
            if self.month_year is None:
                self.month_year = self.start_date.strftime("%Y-%m")
        elif self.month_year is None:
            raise ValueError("Either month_year or start_date/end_date is required.")
        return self


class AuxiliaryPMScheduleUpdate(BaseModel):
    """Update Auxiliary PM CheckSheet schedule/header (Admin & Maintenance Engineer ONLY)."""

    machine_id: Optional[int] = Field(default=None, ge=1, validation_alias=AliasChoices("machine_id", "machineId", "MachineId"))
    sub_machine_id: Optional[int] = Field(default=None, ge=1, validation_alias=AliasChoices("sub_machine_id", "subMachineId", "SubMachineId"))
    equipment_name: Optional[str] = Field(default=None, max_length=150, validation_alias=AliasChoices("equipment_name", "equipmentName"))
    doc_no: Optional[str] = Field(default=None, max_length=50, validation_alias=AliasChoices("doc_no", "docNo"))
    rev_no: Optional[str] = Field(default=None, max_length=20, validation_alias=AliasChoices("rev_no", "revNo"))
    rev_date: Optional[date] = Field(default=None, validation_alias=AliasChoices("rev_date", "revDate"))
    month_year: Optional[str] = Field(default=None, validation_alias=AliasChoices("month_year", "monthYear"))
    frequency: Optional[DailyPMFrequencyType] = Field(default=None, validation_alias=AliasChoices("frequency", "Frequency"))
    prepared_by: Optional[str] = Field(default=None, max_length=150, validation_alias=AliasChoices("prepared_by", "preparedBy"))
    approved_by: Optional[str] = Field(default=None, max_length=150, validation_alias=AliasChoices("approved_by", "approvedBy"))
    revisions_data: Optional[Any] = Field(
        default=None,
        validation_alias=AliasChoices("revisions_data", "revisionsData", "revisions", "revision_history", "revisionHistory"),
    )
    assigned_technician_id: Optional[int] = Field(default=None, ge=1, validation_alias=AliasChoices("assigned_technician_id", "assignedTechnicianId", "technicianId"))
    assigned_engineer_id: Optional[int] = Field(default=None, ge=1, validation_alias=AliasChoices("assigned_engineer_id", "assignedEngineerId", "engineerId"))

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @field_validator("machine_id", "sub_machine_id", "assigned_technician_id", "assigned_engineer_id", mode="before")
    @classmethod
    def validate_ids(cls, value: Any) -> Optional[int]:
        return _parse_optional_int_id(value)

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
        return _normalize_daily_pm_frequency(value)

    @field_validator("doc_no", mode="before")
    @classmethod
    def validate_doc_no(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=50)

    @field_validator("rev_no", mode="before")
    @classmethod
    def validate_rev_no(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=20)

    @field_validator("equipment_name", "prepared_by", "approved_by", mode="before")
    @classmethod
    def validate_names(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=150)


class AuxiliaryPMFillSubmitRequest(BaseModel):
    """Stage 1 — Technician fills checkpoint days_data, observations (rows 1..10), initials, revisions and saves or submits."""

    checkpoints: Optional[list[AuxiliaryPMCheckPointIn]] = Field(
        default=None,
        validation_alias=AliasChoices("checkpoints", "check_points", "checkPoints"),
    )
    marks: Optional[dict[str, Any]] = Field(
        default=None,
        validation_alias=AliasChoices("marks", "entries_data", "entriesData"),
    )
    observations: Optional[Any] = Field(
        default=None,
        validation_alias=AliasChoices("observations", "observations_data", "observationsData"),
    )
    performed_by_initials: Optional[Any] = Field(
        default=None,
        validation_alias=AliasChoices("performed_by_initials", "performedByInitials", "performedBy"),
    )
    verified_by_initials: Optional[Any] = Field(
        default=None,
        validation_alias=AliasChoices("verified_by_initials", "verifiedByInitials", "verifiedBy"),
    )
    revisions_data: Optional[Any] = Field(
        default=None,
        validation_alias=AliasChoices("revisions_data", "revisionsData", "revisions", "revision_history", "revisionHistory"),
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
    spare_parts_used: Optional[list[PMSparePartUsedIn]] = Field(
        default=None,
        validation_alias=AliasChoices("spare_parts_used", "sparePartsUsed"),
    )
    technician_remarks: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("technician_remarks", "technicianRemarks", "remarks", "notes"),
    )

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @field_validator("rev_no", mode="before")
    @classmethod
    def validate_rev_no(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=20)

    @field_validator("rev_date", mode="before")
    @classmethod
    def validate_rev_date(cls, value: Any) -> Optional[date]:
        return _parse_optional_date(value)

    @field_validator("prepared_by", "approved_by", mode="before")
    @classmethod
    def validate_names(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=150)

    @field_validator("technician_remarks", mode="before")
    @classmethod
    def validate_remarks(cls, value: Any) -> Optional[str]:
        return _clean_text(value)


class AuxiliaryPMEngineerReviewRequest(BaseModel):
    """Stage 2 — Maintenance Engineer reviews Technician-submitted Auxiliary PM sheet."""

    engineer_remarks: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("engineer_remarks", "engineerRemarks", "reviewRemarks", "remarks"),
    )
    observations: Optional[Any] = Field(
        default=None,
        validation_alias=AliasChoices("observations", "observations_data", "observationsData"),
    )
    verified_by_initials: Optional[Any] = Field(
        default=None,
        validation_alias=AliasChoices("verified_by_initials", "verifiedByInitials", "verifiedBy"),
    )
    active_day: Optional[int] = Field(
        default=None,
        ge=1,
        le=31,
        validation_alias=AliasChoices("active_day", "activeDay", "day_key", "dayKey"),
    )

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @field_validator("engineer_remarks", mode="before")
    @classmethod
    def validate_remarks(cls, value: Any) -> Optional[str]:
        return _clean_text(value)


class AuxiliaryPMRejectRequest(PMRejectRequest):
    """Maintenance Engineer (Stage 2) or Admin (Stage 3) rejection request for Auxiliary PM."""

    observations: Optional[Any] = Field(
        default=None,
        validation_alias=AliasChoices("observations", "observations_data", "observationsData"),
    )
    revisions_data: Optional[Any] = Field(
        default=None,
        validation_alias=AliasChoices("revisions_data", "revisionsData", "revisions", "revision_history", "revisionHistory"),
    )
    active_day: Optional[int] = Field(
        default=None,
        ge=1,
        le=31,
        validation_alias=AliasChoices("active_day", "activeDay", "day_key", "dayKey"),
    )


class AuxiliaryPMAdminApproveRequest(BaseModel):
    """Stage 3 — Admin approves & closes reviewed Auxiliary PM sheet."""

    approved_by: Optional[str] = Field(
        default=None,
        max_length=150,
        validation_alias=AliasChoices("approved_by", "approvedBy"),
    )
    admin_remarks: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("admin_remarks", "adminRemarks", "approvalRemarks", "remarks"),
    )
    observations: Optional[Any] = Field(
        default=None,
        validation_alias=AliasChoices("observations", "observations_data", "observationsData"),
    )
    revisions_data: Optional[Any] = Field(
        default=None,
        validation_alias=AliasChoices("revisions_data", "revisionsData", "revisions", "revision_history", "revisionHistory"),
    )
    active_day: Optional[int] = Field(
        default=None,
        ge=1,
        le=31,
        validation_alias=AliasChoices("active_day", "activeDay", "day_key", "dayKey"),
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


class AuxiliaryPMCheckPointOut(BaseModel):
    checkpoint_id: int
    aux_pm_id: int
    s_no: int
    check_point: str
    frequency: str
    where_to_check: Optional[str] = None
    how_to_check: Optional[str] = None
    reaction_plan: Optional[str] = None
    days_data: Optional[Any] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class AuxiliaryPMObservationOut(BaseModel):
    obs_id: int
    aux_pm_id: int
    row_no: int
    obs_date: Optional[date] = None
    cp_no: Optional[str] = None
    observation_and_actions: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class AuxiliaryPMOut(BaseModel):
    aux_pm_id: int
    aux_pm_code: str
    auxiliary_type: AuxiliaryPMType
    equipment_name: str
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
    scheduled_date: Optional[date] = None
    frequency: str

    prepared_by: Optional[str] = None
    approved_by: Optional[str] = None
    performed_by_initials: Optional[Any] = None
    verified_by_initials: Optional[Any] = None
    revisions_data: Optional[Any] = None

    status: PMStatusType
    status_display: str

    created_by_user_id: int
    created_by_user: Optional[PMUserRef] = None
    assigned_technician_id: Optional[int] = None
    assigned_technician_user: Optional[PMUserRef] = None
    assigned_engineer_id: Optional[int] = None
    assigned_engineer_user: Optional[PMUserRef] = None

    # Stage 1: Technician
    submitted_by_user_id: Optional[int] = None
    submitted_by_user: Optional[PMUserRef] = None
    submitted_at: Optional[datetime] = None
    technician_remarks: Optional[str] = None

    # Stage 2: Maintenance Engineer
    reviewed_by_user_id: Optional[int] = None
    reviewed_by_user: Optional[PMUserRef] = None
    reviewed_at: Optional[datetime] = None
    engineer_remarks: Optional[str] = None

    # Stage 3: Admin
    approved_by_user_id: Optional[int] = None
    approved_by_user: Optional[PMUserRef] = None
    approved_at: Optional[datetime] = None
    closed_by_user_id: Optional[int] = None
    closed_by_user: Optional[PMUserRef] = None
    closed_at: Optional[datetime] = None
    admin_remarks: Optional[str] = None
    rejection_reason: Optional[str] = None

    # Child Tables
    checkpoints: list[AuxiliaryPMCheckPointOut] = Field(default_factory=list)
    observations: list[AuxiliaryPMObservationOut] = Field(default_factory=list)
    spare_parts_used: list[PMSparePartUsedOut] = Field(default_factory=list)

    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class AuxiliaryPMListResponse(BaseModel):
    success: bool = True
    total: int
    page: int
    page_size: int
    total_pages: int
    items: list[AuxiliaryPMOut] = Field(default_factory=list)


class AuxiliaryPMSingleResponse(BaseModel):
    success: bool = True
    auxiliary_pm: AuxiliaryPMOut


class AuxiliaryPMMutationResponse(BaseModel):
    success: bool = True
    message: str
    auxiliary_pm: AuxiliaryPMOut
    created_count: int = 1
    scheduled_dates: list[date] = Field(default_factory=list)
    items: list[AuxiliaryPMOut] = Field(default_factory=list)


class AuxiliaryPMDeleteResponse(BaseModel):
    success: bool = True
    message: str
    deleted_aux_pm_id: int
    deleted_aux_pm_code: str
