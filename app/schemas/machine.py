from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import re
from typing import Any, Optional

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator

_EMPTY_SERIAL_TOKENS = {"n/a", "na", "nil", "none", "-", "--", "—"}

_DATE_FORMATS = (
    "%Y-%m-%d",
    "%d.%m.%Y",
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
    if isinstance(value, float) and value.is_integer():
        text = str(int(value))
    else:
        text = str(value)
    cleaned = re.sub(r"\s+", " ", text.replace("\r", " ").replace("\n", " ")).strip()
    if not cleaned:
        return None
    if max_length is not None and len(cleaned) > max_length:
        cleaned = cleaned[:max_length]
    return cleaned


def clean_serial_no(value: Any) -> Optional[str]:
    cleaned = clean_optional_str(value, max_length=100)
    if cleaned is None:
        return None
    if cleaned.lower() in _EMPTY_SERIAL_TOKENS:
        return None
    return cleaned


def parse_optional_int(value: Any) -> Optional[int]:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError("Invalid integer value.")
    if isinstance(value, int):
        return value
    if isinstance(value, float):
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
        yr = int(value)
        if yr == 0:
            return None
        if 1900 <= yr <= 2100:
            return yr
        raise ValueError(f"Year of manufacture must be between 1900 and 2100 (got {yr}).")
    cleaned = clean_optional_str(value)
    if cleaned is None:
        return None
    cleaned = cleaned.rstrip("*").strip()
    if cleaned == "0":
        return None
    if re.fullmatch(r"\d{4}", cleaned):
        yr = int(cleaned)
        if 1900 <= yr <= 2100:
            return yr
        raise ValueError(f"Year of manufacture must be between 1900 and 2100 (got {yr}).")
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
        return value.quantize(Decimal("0.01"))
    if isinstance(value, (int, float)):
        return Decimal(str(value)).quantize(Decimal("0.01"))
    cleaned = clean_optional_str(value)
    if cleaned is None:
        return None
    stripped = re.sub(r"(?i)(inr|rs\.?|cr\.?|₹|,|\s)", "", cleaned)
    if not stripped:
        return None
    try:
        dec = Decimal(stripped)
        if dec < 0:
            raise ValueError("ApproxCostInr cannot be negative.")
        return dec.quantize(Decimal("0.01"))
    except InvalidOperation:
        raise ValueError(f"Invalid numeric cost value: '{cleaned}'.")


class MachineCreate(BaseModel):
    MainMachine: Optional[str] = Field(
        default=None,
        max_length=150,
        validation_alias=AliasChoices("MainMachine", "main_machine", "mainMachine", "equipmentType"),
    )
    Sno: Optional[int] = Field(
        default=None,
        validation_alias=AliasChoices("Sno", "sno"),
    )
    MachineName: str = Field(
        ...,
        min_length=1,
        max_length=200,
        validation_alias=AliasChoices("MachineName", "machine_name", "machineName", "name"),
    )
    Category: Optional[str] = Field(
        default=None,
        max_length=100,
        validation_alias=AliasChoices("Category", "category"),
    )
    MachineSrNo: Optional[str] = Field(
        default=None,
        max_length=100,
        validation_alias=AliasChoices("MachineSrNo", "machine_sr_no", "machineSrNo"),
    )
    Model: Optional[str] = Field(
        default=None,
        max_length=100,
        validation_alias=AliasChoices("Model", "model"),
    )
    Make: Optional[str] = Field(
        default=None,
        max_length=100,
        validation_alias=AliasChoices("Make", "make"),
    )
    Type: Optional[str] = Field(
        default=None,
        max_length=100,
        validation_alias=AliasChoices("Type", "type"),
    )
    SerialNo: Optional[str] = Field(
        default=None,
        max_length=100,
        validation_alias=AliasChoices("SerialNo", "serial_no", "serialNo"),
    )
    YearOfManu: Optional[int] = Field(
        default=None,
        validation_alias=AliasChoices("YearOfManu", "year_of_manu", "yearOfManu", "yearOfManufacture"),
    )
    InstalLDate: Optional[date] = Field(
        default=None,
        validation_alias=AliasChoices("InstalLDate", "install_date", "installDate", "installationDate", "instalLDate"),
    )
    MaxConnect: Optional[str] = Field(
        default=None,
        max_length=100,
        validation_alias=AliasChoices("MaxConnect", "max_connect", "maxConnect", "maxLoad"),
    )
    ApproxCostInr: Optional[Decimal] = Field(
        default=None,
        validation_alias=AliasChoices("ApproxCostInr", "approx_cost_inr", "approxCostInr", "approxCost"),
    )

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @field_validator("MachineName", mode="before")
    @classmethod
    def validate_machine_name(cls, value: Any) -> str:
        cleaned = clean_optional_str(value, max_length=200)
        if not cleaned:
            raise ValueError("MachineName is required.")
        return cleaned

    @field_validator("MainMachine", mode="before")
    @classmethod
    def validate_main_machine(cls, value: Any) -> Optional[str]:
        return clean_optional_str(value, max_length=150)

    @field_validator("Category", "MachineSrNo", "Model", "Make", "Type", "MaxConnect", mode="before")
    @classmethod
    def validate_optional_strings(cls, value: Any) -> Optional[str]:
        return clean_optional_str(value, max_length=100)

    @field_validator("SerialNo", mode="before")
    @classmethod
    def validate_serial_no(cls, value: Any) -> Optional[str]:
        return clean_serial_no(value)

    @field_validator("Sno", mode="before")
    @classmethod
    def validate_sno(cls, value: Any) -> Optional[int]:
        return parse_optional_int(value)

    @field_validator("YearOfManu", mode="before")
    @classmethod
    def validate_year(cls, value: Any) -> Optional[int]:
        return parse_optional_year(value)

    @field_validator("InstalLDate", mode="before")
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
        max_length=150,
        validation_alias=AliasChoices("MainMachine", "main_machine", "mainMachine", "equipmentType"),
    )
    Sno: Optional[int] = Field(
        default=None,
        validation_alias=AliasChoices("Sno", "sno"),
    )
    MachineName: Optional[str] = Field(
        default=None,
        max_length=200,
        validation_alias=AliasChoices("MachineName", "machine_name", "machineName", "name"),
    )
    Category: Optional[str] = Field(
        default=None,
        max_length=100,
        validation_alias=AliasChoices("Category", "category"),
    )
    MachineSrNo: Optional[str] = Field(
        default=None,
        max_length=100,
        validation_alias=AliasChoices("MachineSrNo", "machine_sr_no", "machineSrNo"),
    )
    Model: Optional[str] = Field(
        default=None,
        max_length=100,
        validation_alias=AliasChoices("Model", "model"),
    )
    Make: Optional[str] = Field(
        default=None,
        max_length=100,
        validation_alias=AliasChoices("Make", "make"),
    )
    Type: Optional[str] = Field(
        default=None,
        max_length=100,
        validation_alias=AliasChoices("Type", "type"),
    )
    SerialNo: Optional[str] = Field(
        default=None,
        max_length=100,
        validation_alias=AliasChoices("SerialNo", "serial_no", "serialNo"),
    )
    YearOfManu: Optional[int] = Field(
        default=None,
        validation_alias=AliasChoices("YearOfManu", "year_of_manu", "yearOfManu", "yearOfManufacture"),
    )
    InstalLDate: Optional[date] = Field(
        default=None,
        validation_alias=AliasChoices("InstalLDate", "install_date", "installDate", "installationDate", "instalLDate"),
    )
    MaxConnect: Optional[str] = Field(
        default=None,
        max_length=100,
        validation_alias=AliasChoices("MaxConnect", "max_connect", "maxConnect", "maxLoad"),
    )
    ApproxCostInr: Optional[Decimal] = Field(
        default=None,
        validation_alias=AliasChoices("ApproxCostInr", "approx_cost_inr", "approxCostInr", "approxCost"),
    )

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @field_validator("MachineName", mode="before")
    @classmethod
    def validate_machine_name(cls, value: Any) -> Optional[str]:
        if value is None:
            return None
        cleaned = clean_optional_str(value, max_length=200)
        if not cleaned:
            raise ValueError("MachineName cannot be blank.")
        return cleaned

    @field_validator("MainMachine", mode="before")
    @classmethod
    def validate_main_machine(cls, value: Any) -> Optional[str]:
        return clean_optional_str(value, max_length=150)

    @field_validator("Category", "MachineSrNo", "Model", "Make", "Type", "MaxConnect", mode="before")
    @classmethod
    def validate_optional_strings(cls, value: Any) -> Optional[str]:
        return clean_optional_str(value, max_length=100)

    @field_validator("SerialNo", mode="before")
    @classmethod
    def validate_serial_no(cls, value: Any) -> Optional[str]:
        return clean_serial_no(value)

    @field_validator("Sno", mode="before")
    @classmethod
    def validate_sno(cls, value: Any) -> Optional[int]:
        return parse_optional_int(value)

    @field_validator("YearOfManu", mode="before")
    @classmethod
    def validate_year(cls, value: Any) -> Optional[int]:
        return parse_optional_year(value)

    @field_validator("InstalLDate", mode="before")
    @classmethod
    def validate_install_date(cls, value: Any) -> Optional[date]:
        return parse_optional_date(value)

    @field_validator("ApproxCostInr", mode="before")
    @classmethod
    def validate_approx_cost(cls, value: Any) -> Optional[Decimal]:
        return parse_optional_decimal(value)


class MachineOut(BaseModel):
    MachineId: int
    MainMachine: Optional[str] = None
    Sno: Optional[int] = None
    MachineName: str
    Category: Optional[str] = None
    MachineSrNo: Optional[str] = None
    Model: Optional[str] = None
    Make: Optional[str] = None
    Type: Optional[str] = None
    SerialNo: Optional[str] = None
    YearOfManu: Optional[int] = None
    InstalLDate: Optional[date] = None
    MaxConnect: Optional[str] = None
    ApproxCostInr: Optional[float] = None
    CreatedAt: Optional[datetime] = None
    UpdatedAt: Optional[datetime] = None


class MachineFilterOptions(BaseModel):
    main_machines: list[str] = Field(default_factory=list)
    categories: list[str] = Field(default_factory=list)
    makes: list[str] = Field(default_factory=list)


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


class ExcelUploadRowIssue(BaseModel):
    row_number: int
    main_machine: Optional[str] = None
    machine_name: Optional[str] = None
    serial_no: Optional[str] = None
    reason: str


class ExcelUploadResponse(BaseModel):
    success: bool = True
    message: str
    sheet_name: str
    total_rows_parsed: int
    inserted_count: int
    skipped_count: int
    detected_main_machines: list[str] = Field(default_factory=list)
    warnings: list[ExcelUploadRowIssue] = Field(default_factory=list)
    errors: list[ExcelUploadRowIssue] = Field(default_factory=list)
