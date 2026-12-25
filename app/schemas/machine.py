from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import math
import re
from typing import Any, Optional

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator

_NULL_SENTINELS = {
    "nan",
    "null",
    "none",
    "#n/a",
    "#na",
    "#value!",
    "#ref!",
    "#name?",
    "#div/0!",
    "#num!",
}
_EMPTY_STR_TOKENS = _NULL_SENTINELS | {"n/a", "na", "nil", "-", "--", "—"}
_EMPTY_SERIAL_TOKENS = _EMPTY_STR_TOKENS | {
    "0",
    "not available",
    "not mentioned",
    "not applicable",
}

_DATE_FORMATS = (
    "%Y-%m-%d",
    "%Y-%m-%d %H:%M:%S",
    "%d.%m.%Y",
    "%d.%m.%Y %H:%M:%S",
    "%d-%m-%Y",
    "%d/%m/%Y",
    "%Y/%m/%d",
    "%d.%m.%y",
    "%d-%m-%y",
    "%d/%m/%y",
    "%d %b %Y",
    "%d-%b-%Y",
    "%d %B %Y",
    "%b %d, %Y",
)


def clean_optional_str(value: Any, max_length: Optional[int] = None) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return None
        text = str(int(value)) if value.is_integer() else str(value)
    elif isinstance(value, Decimal):
        if value.is_nan() or value.is_infinite():
            return None
        text = str(int(value)) if value == value.to_integral_value() else str(value)
    else:
        text = str(value)
    cleaned = re.sub(r"\s+", " ", text.replace("\r", " ").replace("\n", " ")).strip()
    if not cleaned or cleaned.lower() in _NULL_SENTINELS:
        return None
    if max_length is not None and len(cleaned) > max_length:
        cleaned = cleaned[:max_length]
    return cleaned


def clean_nullable_field(value: Any, max_length: Optional[int] = 200) -> Optional[str]:
    """Sanitize nullable text columns so blanks, NaN, NULL, and placeholder dashes become None."""
    cleaned = clean_optional_str(value, max_length=max_length)
    if cleaned is None:
        return None
    if cleaned.lower() in _EMPTY_STR_TOKENS:
        return None
    return cleaned


def clean_machine_sr_no(value: Any, max_length: int = 200) -> Optional[str]:
    cleaned = clean_optional_str(value, max_length=max_length)
    if cleaned is None:
        return None
    if cleaned.lower() in _EMPTY_STR_TOKENS:
        return None
    if re.fullmatch(r"\d+\.0+", cleaned):
        cleaned = str(int(float(cleaned)))
    return cleaned


def clean_serial_no(value: Any, max_length: int = 200) -> Optional[str]:
    cleaned = clean_optional_str(value, max_length=max_length)
    if cleaned is None:
        return None
    if cleaned.lower() in _EMPTY_SERIAL_TOKENS:
        return None
    if re.fullmatch(r"\d+\.0+", cleaned):
        cleaned = str(int(float(cleaned)))
    return cleaned


def parse_optional_int(value: Any) -> Optional[int]:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError("Invalid integer value.")
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return None
        if value.is_integer():
            return int(value)
        raise ValueError(f"Invalid integer value: {value}")
    cleaned = clean_optional_str(value)
    if cleaned is None:
        return None
    try:
        numeric = float(cleaned)
        if numeric.is_integer():
            return int(numeric)
    except ValueError:
        pass
    raise ValueError(f"Invalid integer value: {cleaned}")


def parse_optional_year(value: Any) -> Optional[int]:
    if value is None or value == "":
        return None
    if isinstance(value, (datetime, date)):
        yr = value.year
        return yr if 1900 <= yr <= 2100 else None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
            return None
        yr = int(value)
        if yr == 0:
            return None
        if 1900 <= yr <= 2100:
            return yr
        raise ValueError(
            f"Year of manufacture must be between 1900 and 2100 (got {yr})."
        )
    cleaned = clean_optional_str(value)
    if cleaned is None:
        return None
    cleaned = cleaned.rstrip("*").strip()
    if cleaned == "0" or cleaned.lower() in _EMPTY_STR_TOKENS:
        return None
    if re.fullmatch(r"\d{4}", cleaned):
        yr = int(cleaned)
        if 1900 <= yr <= 2100:
            return yr
        raise ValueError(
            f"Year of manufacture must be between 1900 and 2100 (got {yr})."
        )
    range_match = re.fullmatch(r"(\d{4})\s*[-/]\s*\d{2,4}", cleaned)
    if range_match:
        yr = int(range_match.group(1))
        if 1900 <= yr <= 2100:
            return yr
    mmm_yy_match = re.fullmatch(r"[A-Za-z]{3,9}[-/ ](\d{2}|\d{4})", cleaned)
    if mmm_yy_match:
        raw_yr = mmm_yy_match.group(1)
        yr = int(raw_yr) if len(raw_yr) == 4 else 2000 + int(raw_yr)
        if 1900 <= yr <= 2100:
            return yr
    any_year = re.search(r"(?<!\d)(19\d{2}|20\d{2})(?!\d)", cleaned)
    if any_year:
        return int(any_year.group(1))
    raise ValueError(f"Invalid year of manufacture: '{cleaned}'.")


def parse_optional_date(value: Any) -> Optional[date]:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    cleaned = clean_optional_str(value)
    if cleaned is None:
        return None
    cleaned = cleaned.rstrip("*").strip()
    if cleaned == "0" or cleaned.lower() in _EMPTY_STR_TOKENS:
        return None
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(cleaned, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Invalid installation date format: '{cleaned}'.")


def parse_optional_decimal(value: Any) -> Optional[Decimal]:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError("Invalid cost value.")
    if isinstance(value, Decimal):
        if value.is_nan() or value.is_infinite():
            return None
        return value.quantize(Decimal("0.01"))
    if isinstance(value, (int, float)):
        if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
            return None
        dec = Decimal(str(value))
        if dec < 0:
            raise ValueError("ApproxCostInr cannot be negative.")
        return dec.quantize(Decimal("0.01"))
    cleaned = clean_optional_str(value)
    if cleaned is None:
        return None
    stripped = re.sub(r"(?i)(inr|rs\.?|cr\.?|₹|,|\s)", "", cleaned)
    if not stripped or stripped.lower() in _EMPTY_STR_TOKENS:
        return None
    try:
        dec = Decimal(stripped)
        if dec < 0:
            raise ValueError("ApproxCostInr cannot be negative.")
        return dec.quantize(Decimal("0.01"))
    except InvalidOperation:
        raise ValueError(f"Invalid numeric cost value: '{cleaned}'.")


# ---------------------------------------------------------------------------
# Sub-Machine Schemas (dbo.SubMachineList)
# ---------------------------------------------------------------------------


class _SubMachineBaseInput(BaseModel):
    SubCategory: str = Field(
        ...,
        min_length=1,
        max_length=300,
        validation_alias=AliasChoices(
            "SubCategory", "sub_category", "subCategory", "auxiliaryType"
        ),
    )
    Sno: Optional[int] = Field(
        default=None,
        validation_alias=AliasChoices("Sno", "sno"),
    )
    MachineName: str = Field(
        ...,
        min_length=1,
        max_length=400,
        validation_alias=AliasChoices(
            "MachineName", "machine_name", "machineName", "name"
        ),
    )
    MachineSrNo: Optional[str] = Field(
        default=None,
        max_length=200,
        validation_alias=AliasChoices("MachineSrNo", "machine_sr_no", "machineSrNo"),
    )
    Model: Optional[str] = Field(
        default=None,
        max_length=200,
        validation_alias=AliasChoices("Model", "model"),
    )
    Make: Optional[str] = Field(
        default=None,
        max_length=200,
        validation_alias=AliasChoices("Make", "make"),
    )
    Type: Optional[str] = Field(
        default=None,
        max_length=200,
        validation_alias=AliasChoices("Type", "type"),
    )
    SerialNo: Optional[str] = Field(
        default=None,
        max_length=200,
        validation_alias=AliasChoices("SerialNo", "serial_no", "serialNo"),
    )
    YearOfManu: Optional[int] = Field(
        default=None,
        validation_alias=AliasChoices(
            "YearOfManu", "year_of_manu", "yearOfManu", "yearOfManufacture"
        ),
    )
    InstallDate: Optional[date] = Field(
        default=None,
        validation_alias=AliasChoices(
            "InstallDate",
            "InstalLDate",
            "install_date",
            "installDate",
            "installationDate",
            "instalLDate",
        ),
    )
    MaxConnect: Optional[str] = Field(
        default=None,
        max_length=200,
        validation_alias=AliasChoices(
            "MaxConnect", "max_connect", "maxConnect", "maxLoad"
        ),
    )
    ApproxCostInr: Optional[Decimal] = Field(
        default=None,
        validation_alias=AliasChoices(
            "ApproxCostInr", "approx_cost_inr", "approxCostInr", "approxCost"
        ),
    )

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @field_validator("SubCategory", mode="before")
    @classmethod
    def validate_sub_category(cls, value: Any) -> str:
        cleaned = clean_optional_str(value, max_length=300)
        if not cleaned:
            raise ValueError("SubCategory is required.")
        return cleaned

    @field_validator("MachineName", mode="before")
    @classmethod
    def validate_machine_name(cls, value: Any) -> str:
        cleaned = clean_optional_str(value, max_length=400)
        if not cleaned:
            raise ValueError("MachineName is required.")
        return cleaned

    @field_validator("MachineSrNo", mode="before")
    @classmethod
    def validate_machine_sr_no(cls, value: Any) -> Optional[str]:
        return clean_machine_sr_no(value, max_length=200)

    @field_validator("Model", "Make", "Type", "MaxConnect", mode="before")
    @classmethod
    def validate_optional_strings(cls, value: Any) -> Optional[str]:
        return clean_nullable_field(value, max_length=200)

    @field_validator("SerialNo", mode="before")
    @classmethod
    def validate_serial_no(cls, value: Any) -> Optional[str]:
        return clean_serial_no(value, max_length=200)

    @field_validator("Sno", mode="before")
    @classmethod
    def validate_sno(cls, value: Any) -> Optional[int]:
        return parse_optional_int(value)

    @field_validator("YearOfManu", mode="before")
    @classmethod
    def validate_year(cls, value: Any) -> Optional[int]:
        return parse_optional_year(value)

    @field_validator("InstallDate", mode="before")
    @classmethod
    def validate_install_date(cls, value: Any) -> Optional[date]:
        return parse_optional_date(value)

    @field_validator("ApproxCostInr", mode="before")
    @classmethod
    def validate_approx_cost(cls, value: Any) -> Optional[Decimal]:
        return parse_optional_decimal(value)


class SubMachineCreate(_SubMachineBaseInput):
    MachineId: int = Field(
        ...,
        ge=1,
        validation_alias=AliasChoices("MachineId", "machine_id", "machineId"),
    )


class SubMachineNestedCreate(_SubMachineBaseInput):
    """Payload for POST /api/machines/{machine_id}/sub-machines (MachineId from path)."""


class SubMachineUpdate(BaseModel):
    MachineId: Optional[int] = Field(
        default=None,
        ge=1,
        validation_alias=AliasChoices("MachineId", "machine_id", "machineId"),
    )
    SubCategory: Optional[str] = Field(
        default=None,
        max_length=300,
        validation_alias=AliasChoices(
            "SubCategory", "sub_category", "subCategory", "auxiliaryType"
        ),
    )
    Sno: Optional[int] = Field(
        default=None,
        validation_alias=AliasChoices("Sno", "sno"),
    )
    MachineName: Optional[str] = Field(
        default=None,
        max_length=400,
        validation_alias=AliasChoices(
            "MachineName", "machine_name", "machineName", "name"
        ),
    )
    MachineSrNo: Optional[str] = Field(
        default=None,
        max_length=200,
        validation_alias=AliasChoices("MachineSrNo", "machine_sr_no", "machineSrNo"),
    )
    Model: Optional[str] = Field(
        default=None,
        max_length=200,
        validation_alias=AliasChoices("Model", "model"),
    )
    Make: Optional[str] = Field(
        default=None,
        max_length=200,
        validation_alias=AliasChoices("Make", "make"),
    )
    Type: Optional[str] = Field(
        default=None,
        max_length=200,
        validation_alias=AliasChoices("Type", "type"),
    )
    SerialNo: Optional[str] = Field(
        default=None,
        max_length=200,
        validation_alias=AliasChoices("SerialNo", "serial_no", "serialNo"),
    )
    YearOfManu: Optional[int] = Field(
        default=None,
        validation_alias=AliasChoices(
            "YearOfManu", "year_of_manu", "yearOfManu", "yearOfManufacture"
        ),
    )
    InstallDate: Optional[date] = Field(
        default=None,
        validation_alias=AliasChoices(
            "InstallDate",
            "InstalLDate",
            "install_date",
            "installDate",
            "installationDate",
            "instalLDate",
        ),
    )
    MaxConnect: Optional[str] = Field(
        default=None,
        max_length=200,
        validation_alias=AliasChoices(
            "MaxConnect", "max_connect", "maxConnect", "maxLoad"
        ),
    )
    ApproxCostInr: Optional[Decimal] = Field(
        default=None,
        validation_alias=AliasChoices(
            "ApproxCostInr", "approx_cost_inr", "approxCostInr", "approxCost"
        ),
    )

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @field_validator("SubCategory", mode="before")
    @classmethod
    def validate_sub_category(cls, value: Any) -> Optional[str]:
        if value is None:
            return None
        cleaned = clean_optional_str(value, max_length=300)
        if not cleaned:
            raise ValueError("SubCategory cannot be blank.")
        return cleaned

    @field_validator("MachineName", mode="before")
    @classmethod
    def validate_machine_name(cls, value: Any) -> Optional[str]:
        if value is None:
            return None
        cleaned = clean_optional_str(value, max_length=400)
        if not cleaned:
            raise ValueError("MachineName cannot be blank.")
        return cleaned

    @field_validator("MachineSrNo", mode="before")
    @classmethod
    def validate_machine_sr_no(cls, value: Any) -> Optional[str]:
        return clean_machine_sr_no(value, max_length=200)

    @field_validator("Model", "Make", "Type", "MaxConnect", mode="before")
    @classmethod
    def validate_optional_strings(cls, value: Any) -> Optional[str]:
        return clean_nullable_field(value, max_length=200)

    @field_validator("SerialNo", mode="before")
    @classmethod
    def validate_serial_no(cls, value: Any) -> Optional[str]:
        return clean_serial_no(value, max_length=200)

    @field_validator("Sno", mode="before")
    @classmethod
    def validate_sno(cls, value: Any) -> Optional[int]:
        return parse_optional_int(value)

    @field_validator("YearOfManu", mode="before")
    @classmethod
    def validate_year(cls, value: Any) -> Optional[int]:
        return parse_optional_year(value)

    @field_validator("InstallDate", mode="before")
    @classmethod
    def validate_install_date(cls, value: Any) -> Optional[date]:
        return parse_optional_date(value)

    @field_validator("ApproxCostInr", mode="before")
    @classmethod
    def validate_approx_cost(cls, value: Any) -> Optional[Decimal]:
        return parse_optional_decimal(value)


class SubMachineOut(BaseModel):
    SubMachineId: int
    MachineId: Optional[int] = None
    SubCategory: str
    Sno: Optional[int] = None
    MachineName: str
    MachineSrNo: Optional[str] = None
    Model: Optional[str] = None
    Make: Optional[str] = None
    Type: Optional[str] = None
    SerialNo: Optional[str] = None
    YearOfManu: Optional[int] = None
    InstallDate: Optional[date] = None
    MaxConnect: Optional[str] = None
    ApproxCostInr: Optional[float] = None
    CreatedAt: Optional[datetime] = None
    UpdatedAt: Optional[datetime] = None


class SubMachineListResponse(BaseModel):
    success: bool = True
    total: int
    machine_id: Optional[int] = None
    sub_categories: list[str] = Field(default_factory=list)
    sub_machines: list[SubMachineOut] = Field(default_factory=list)


class SubMachineSingleResponse(BaseModel):
    success: bool = True
    sub_machine: SubMachineOut


class SubMachineMutationResponse(BaseModel):
    success: bool = True
    message: str
    sub_machine: SubMachineOut


class SubMachineDeleteResponse(BaseModel):
    success: bool = True
    message: str
    deletedSubMachineId: int


class SubMachineBulkDeleteRequest(BaseModel):
    sub_machine_ids: list[int] = Field(
        ...,
        min_length=1,
        validation_alias=AliasChoices("sub_machine_ids", "subMachineIds", "ids"),
    )

    model_config = ConfigDict(populate_by_name=True)


class SubMachineBulkDeleteResponse(BaseModel):
    success: bool = True
    message: str
    deleted_count: int
    deleted_ids: list[int] = Field(default_factory=list)
    not_found_ids: list[int] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Main Machine Schemas (dbo.MachineList)
# ---------------------------------------------------------------------------


class MachineCreate(BaseModel):
    MainMachine: str = Field(
        ...,
        min_length=1,
        max_length=300,
        validation_alias=AliasChoices(
            "MainMachine", "main_machine", "mainMachine", "equipmentType"
        ),
    )
    Sno: Optional[int] = Field(
        default=None,
        validation_alias=AliasChoices("Sno", "sno"),
    )
    MachineName: str = Field(
        ...,
        min_length=1,
        max_length=400,
        validation_alias=AliasChoices(
            "MachineName", "machine_name", "machineName", "name"
        ),
    )
    Category: Optional[str] = Field(
        default=None,
        max_length=200,
        validation_alias=AliasChoices("Category", "category"),
    )
    Model: Optional[str] = Field(
        default=None,
        max_length=200,
        validation_alias=AliasChoices("Model", "model"),
    )
    Make: Optional[str] = Field(
        default=None,
        max_length=200,
        validation_alias=AliasChoices("Make", "make"),
    )
    Type: Optional[str] = Field(
        default=None,
        max_length=200,
        validation_alias=AliasChoices("Type", "type"),
    )
    SerialNo: Optional[str] = Field(
        default=None,
        max_length=200,
        validation_alias=AliasChoices("SerialNo", "serial_no", "serialNo"),
    )
    YearOfManu: Optional[int] = Field(
        default=None,
        validation_alias=AliasChoices(
            "YearOfManu", "year_of_manu", "yearOfManu", "yearOfManufacture"
        ),
    )
    InstallDate: Optional[date] = Field(
        default=None,
        validation_alias=AliasChoices(
            "InstallDate",
            "InstalLDate",
            "install_date",
            "installDate",
            "installationDate",
            "instalLDate",
        ),
    )
    MaxConnect: Optional[str] = Field(
        default=None,
        max_length=200,
        validation_alias=AliasChoices(
            "MaxConnect", "max_connect", "maxConnect", "maxLoad"
        ),
    )
    ApproxCostInr: Optional[Decimal] = Field(
        default=None,
        validation_alias=AliasChoices(
            "ApproxCostInr", "approx_cost_inr", "approxCostInr", "approxCost"
        ),
    )

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @field_validator("MainMachine", mode="before")
    @classmethod
    def validate_main_machine(cls, value: Any) -> str:
        cleaned = clean_optional_str(value, max_length=300)
        if not cleaned:
            raise ValueError("MainMachine is required.")
        return cleaned

    @field_validator("MachineName", mode="before")
    @classmethod
    def validate_machine_name(cls, value: Any) -> str:
        cleaned = clean_optional_str(value, max_length=400)
        if not cleaned:
            raise ValueError("MachineName is required.")
        return cleaned

    @field_validator("Category", "Model", "Make", "Type", "MaxConnect", mode="before")
    @classmethod
    def validate_optional_strings(cls, value: Any) -> Optional[str]:
        return clean_nullable_field(value, max_length=200)

    @field_validator("SerialNo", mode="before")
    @classmethod
    def validate_serial_no(cls, value: Any) -> Optional[str]:
        return clean_serial_no(value, max_length=200)

    @field_validator("Sno", mode="before")
    @classmethod
    def validate_sno(cls, value: Any) -> Optional[int]:
        return parse_optional_int(value)

    @field_validator("YearOfManu", mode="before")
    @classmethod
    def validate_year(cls, value: Any) -> Optional[int]:
        return parse_optional_year(value)

    @field_validator("InstallDate", mode="before")
    @classmethod
    def validate_install_date(cls, value: Any) -> Optional[date]:
        return parse_optional_date(value)

    @field_validator("ApproxCostInr", mode="before")
    @classmethod
    def validate_approx_cost(cls, value: Any) -> Optional[Decimal]:
        return parse_optional_decimal(value)


class MachineUpdate(BaseModel):
    MainMachine: Optional[str] = Field(
        default=None,
        max_length=300,
        validation_alias=AliasChoices(
            "MainMachine", "main_machine", "mainMachine", "equipmentType"
        ),
    )
    Sno: Optional[int] = Field(
        default=None,
        validation_alias=AliasChoices("Sno", "sno"),
    )
    MachineName: Optional[str] = Field(
        default=None,
        max_length=400,
        validation_alias=AliasChoices(
            "MachineName", "machine_name", "machineName", "name"
        ),
    )
    Category: Optional[str] = Field(
        default=None,
        max_length=200,
        validation_alias=AliasChoices("Category", "category"),
    )
    Model: Optional[str] = Field(
        default=None,
        max_length=200,
        validation_alias=AliasChoices("Model", "model"),
    )
    Make: Optional[str] = Field(
        default=None,
        max_length=200,
        validation_alias=AliasChoices("Make", "make"),
    )
    Type: Optional[str] = Field(
        default=None,
        max_length=200,
        validation_alias=AliasChoices("Type", "type"),
    )
    SerialNo: Optional[str] = Field(
        default=None,
        max_length=200,
        validation_alias=AliasChoices("SerialNo", "serial_no", "serialNo"),
    )
    YearOfManu: Optional[int] = Field(
        default=None,
        validation_alias=AliasChoices(
            "YearOfManu", "year_of_manu", "yearOfManu", "yearOfManufacture"
        ),
    )
    InstallDate: Optional[date] = Field(
        default=None,
        validation_alias=AliasChoices(
            "InstallDate",
            "InstalLDate",
            "install_date",
            "installDate",
            "installationDate",
            "instalLDate",
        ),
    )
    MaxConnect: Optional[str] = Field(
        default=None,
        max_length=200,
        validation_alias=AliasChoices(
            "MaxConnect", "max_connect", "maxConnect", "maxLoad"
        ),
    )
    ApproxCostInr: Optional[Decimal] = Field(
        default=None,
        validation_alias=AliasChoices(
            "ApproxCostInr", "approx_cost_inr", "approxCostInr", "approxCost"
        ),
    )

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @field_validator("MainMachine", mode="before")
    @classmethod
    def validate_main_machine(cls, value: Any) -> Optional[str]:
        if value is None:
            return None
        cleaned = clean_optional_str(value, max_length=300)
        if not cleaned:
            raise ValueError("MainMachine cannot be blank.")
        return cleaned

    @field_validator("MachineName", mode="before")
    @classmethod
    def validate_machine_name(cls, value: Any) -> Optional[str]:
        if value is None:
            return None
        cleaned = clean_optional_str(value, max_length=400)
        if not cleaned:
            raise ValueError("MachineName cannot be blank.")
        return cleaned

    @field_validator("Category", "Model", "Make", "Type", "MaxConnect", mode="before")
    @classmethod
    def validate_optional_strings(cls, value: Any) -> Optional[str]:
        return clean_nullable_field(value, max_length=200)

    @field_validator("SerialNo", mode="before")
    @classmethod
    def validate_serial_no(cls, value: Any) -> Optional[str]:
        return clean_serial_no(value, max_length=200)

    @field_validator("Sno", mode="before")
    @classmethod
    def validate_sno(cls, value: Any) -> Optional[int]:
        return parse_optional_int(value)

    @field_validator("YearOfManu", mode="before")
    @classmethod
    def validate_year(cls, value: Any) -> Optional[int]:
        return parse_optional_year(value)

    @field_validator("InstallDate", mode="before")
    @classmethod
    def validate_install_date(cls, value: Any) -> Optional[date]:
        return parse_optional_date(value)

    @field_validator("ApproxCostInr", mode="before")
    @classmethod
    def validate_approx_cost(cls, value: Any) -> Optional[Decimal]:
        return parse_optional_decimal(value)


class MachineOut(BaseModel):
    MachineId: int
    MainMachine: str
    Sno: Optional[int] = None
    MachineName: str
    Category: Optional[str] = None
    MachineSrNo: Optional[str] = None
    Model: Optional[str] = None
    Make: Optional[str] = None
    Type: Optional[str] = None
    SerialNo: Optional[str] = None
    YearOfManu: Optional[int] = None
    InstallDate: Optional[date] = None
    MaxConnect: Optional[str] = None
    ApproxCostInr: Optional[float] = None
    CreatedAt: Optional[datetime] = None
    UpdatedAt: Optional[datetime] = None
    sub_machine_count: int = 0
    sub_machines: list[SubMachineOut] = Field(default_factory=list)


class MachineFilterOptions(BaseModel):
    main_machines: list[str] = Field(default_factory=list)
    categories: list[str] = Field(default_factory=list)
    makes: list[str] = Field(default_factory=list)
    sub_categories: list[str] = Field(default_factory=list)


class MainMachineFilterResponse(BaseModel):
    success: bool = True
    total: int
    main_machines: list[str] = Field(default_factory=list)


class MachinesByMainResponse(BaseModel):
    success: bool = True
    main_machine: Optional[str] = None
    total: int
    machines: list[MachineOut] = Field(default_factory=list)


class MachineListResponse(BaseModel):
    success: bool = True
    total: int
    page: int
    page_size: int
    total_pages: int
    machines: list[MachineOut]
    filters: MachineFilterOptions


class MachineSingleResponse(BaseModel):
    success: bool = True
    machine: MachineOut


class MachineMutationResponse(BaseModel):
    success: bool = True
    message: str
    machine: MachineOut


class MachineDeleteResponse(BaseModel):
    success: bool = True
    message: str
    deletedMachineId: int


class MachineBulkDeleteRequest(BaseModel):
    machine_ids: list[int] = Field(
        ...,
        min_length=1,
        validation_alias=AliasChoices("machine_ids", "machineIds", "ids"),
    )

    model_config = ConfigDict(populate_by_name=True)


class MachineBulkDeleteResponse(BaseModel):
    success: bool = True
    message: str
    deleted_count: int
    deleted_ids: list[int] = Field(default_factory=list)
    not_found_ids: list[int] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Excel Upload Schemas
# ---------------------------------------------------------------------------


class ExcelUploadRowIssue(BaseModel):
    row_number: int
    row_type: Optional[str] = None
    main_machine: Optional[str] = None
    sub_category: Optional[str] = None
    machine_name: Optional[str] = None
    machine_sr_no: Optional[str] = None
    serial_no: Optional[str] = None
    reason: str


class ExcelUploadResponse(BaseModel):
    success: bool = True
    message: str
    sheet_name: str
    total_rows_parsed: int
    inserted_count: int
    inserted_main_count: int
    inserted_sub_count: int
    updated_count: int = 0
    updated_main_count: int = 0
    updated_sub_count: int = 0
    skipped_count: int
    skipped_main_count: int = 0
    skipped_sub_count: int = 0
    detected_main_machines: list[str] = Field(default_factory=list)
    detected_sub_categories: list[str] = Field(default_factory=list)
    warnings: list[ExcelUploadRowIssue] = Field(default_factory=list)
    errors: list[ExcelUploadRowIssue] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Machine History Card (STD/MNT/F07) Read-Only Schemas
# ---------------------------------------------------------------------------


class MachineHistoryCardItem(BaseModel):
    s_no: int
    breakdown_id: int
    breakdown_code: str
    MachineId: int
    SubMachineId: Optional[int] = None
    MainMachine: Optional[str] = None
    MachineName: str
    MachineSerialNo: Optional[str] = None
    SubMachineName: Optional[str] = None
    SubCategory: Optional[str] = None
    machine_name_no: str
    format_no: str = "STD/MNT/F07"
    revision_no: str = "00"
    revision_date: Optional[date] = None
    history_date: Optional[date] = None
    history_date_formatted: Optional[str] = None
    problem: Optional[str] = None
    corrective_action: Optional[str] = None
    root_cause: Optional[str] = None
    preventive_action: Optional[str] = None
    spare_used: str = ""
    reported_by: Optional[str] = None
    attended_by: Optional[str] = None
    downtime_minutes: Optional[int] = None
    breakdown_category: Optional[str] = None
    breakdown_status: Optional[str] = None
    rca_id: Optional[int] = None
    rca_code: Optional[str] = None
    rca_status: Optional[str] = None
    raised_at: Optional[datetime] = None
    resolved_at: Optional[datetime] = None
    closed_at: Optional[datetime] = None


class MachineHistoryCardResponse(BaseModel):
    success: bool = True
    format_no: str = "STD/MNT/F07"
    revision_no: str = "00"
    revision_date: str = "2018-11-18"
    MachineId: int
    MainMachine: Optional[str] = None
    MachineName: str
    MachineSerialNo: Optional[str] = None
    machine_name_no: str
    total: int
    page: int
    page_size: int
    total_pages: int
    items: list[MachineHistoryCardItem] = Field(default_factory=list)
