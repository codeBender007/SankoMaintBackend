from datetime import datetime
from typing import Any, Optional

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator


def _parse_optional_int(value: Any) -> Optional[int]:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError("Invalid integer ID.")
    if isinstance(value, int):
        return value
    cleaned = str(value).strip()
    if not cleaned or cleaned.lower() in {"null", "none", "nan"}:
        return None
    try:
        return int(cleaned)
    except ValueError as exc:
        raise ValueError(f"Invalid integer ID: '{value}'.") from exc


def _clean_text(value: Any, max_length: Optional[int] = None) -> Optional[str]:
    if value is None:
        return None
    cleaned = str(value).strip()
    if not cleaned:
        return None
    if max_length is not None and len(cleaned) > max_length:
        cleaned = cleaned[:max_length]
    return cleaned


class MachineQRGenerateRequest(BaseModel):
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
    qr_label: Optional[str] = Field(
        default=None,
        max_length=200,
        validation_alias=AliasChoices("qr_label", "qrLabel"),
    )

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @field_validator("machine_id", mode="before")
    @classmethod
    def validate_machine_id(cls, value: Any) -> int:
        parsed = _parse_optional_int(value)
        if parsed is None or parsed < 1:
            raise ValueError("Valid machine_id is required.")
        return parsed

    @field_validator("sub_machine_id", mode="before")
    @classmethod
    def validate_sub_machine_id(cls, value: Any) -> Optional[int]:
        return _parse_optional_int(value)

    @field_validator("qr_label", mode="before")
    @classmethod
    def validate_qr_label(cls, value: Any) -> Optional[str]:
        return _clean_text(value, max_length=200)


class MachineQROut(BaseModel):
    qr_id: int
    qr_token: str
    machine_id: int
    category: str
    machine_name: str
    machine_sr_no: Optional[str] = None
    sub_machine_id: Optional[int] = None
    sub_machine_name: Optional[str] = None
    sub_category: Optional[str] = None
    qr_label: Optional[str] = None
    is_active: bool
    created_by_user_id: Optional[int] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class MachineQRGenerateResponse(BaseModel):
    success: bool = True
    created: bool
    message: str
    qr_id: int
    qr_token: str
    machine_id: int
    category: str
    machine_name: str
    machine_sr_no: Optional[str] = None
    sub_machine_id: Optional[int] = None
    qr_label: Optional[str] = None
    is_active: bool
    qr: MachineQROut


class MachineQRListResponse(BaseModel):
    success: bool = True
    total: int
    items: list[MachineQROut] = Field(default_factory=list)


class MachineQRMachineInfo(BaseModel):
    category: str
    machine_id: int
    machine_name: str
    machine_sr_no: Optional[str] = None


class MachineQRAuxiliaryInfo(BaseModel):
    sub_machine_id: int
    sub_category: str
    machine_name: str


class MachineQRCheckSheetItem(BaseModel):
    sheet_type: str
    id: int
    code: str
    frequency: str
    date_or_month: str
    status: str
    is_due_today: bool


class MachineQRAuxCheckSheetItem(BaseModel):
    aux_pm_id: int
    aux_pm_code: str
    auxiliary_type: str
    equipment_name: str
    sub_machine_id: Optional[int] = None
    frequency: str
    month_year: str
    status: str
    is_due_today: bool


class MachineQRScanResponse(BaseModel):
    success: bool = True
    qr: MachineQROut
    machine: MachineQRMachineInfo
    auxiliaries: list[MachineQRAuxiliaryInfo] = Field(default_factory=list)
    machine_checksheets: list[MachineQRCheckSheetItem] = Field(default_factory=list)
    auxiliary_checksheets: list[MachineQRAuxCheckSheetItem] = Field(default_factory=list)
