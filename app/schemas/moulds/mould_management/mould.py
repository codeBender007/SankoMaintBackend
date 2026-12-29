from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


def _clean_optional_str(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned if cleaned else None


class MouldBase(BaseModel):
    part_no: str = Field(..., min_length=1, max_length=100)
    mould_name: str = Field(..., min_length=1, max_length=255)
    pm_cycle_target: Optional[str] = Field(default=None, max_length=150)
    plastic_raw_material: Optional[str] = Field(default=None, max_length=150)

    @field_validator("part_no", "mould_name")
    @classmethod
    def _validate_required_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field cannot be blank.")
        return cleaned

    @field_validator("pm_cycle_target", "plastic_raw_material")
    @classmethod
    def _validate_optional_text(cls, value: Optional[str]) -> Optional[str]:
        return _clean_optional_str(value)


class MouldCreate(MouldBase):
    pass


class MouldUpdate(BaseModel):
    part_no: Optional[str] = Field(default=None, min_length=1, max_length=100)
    mould_name: Optional[str] = Field(default=None, min_length=1, max_length=255)
    pm_cycle_target: Optional[str] = Field(default=None, max_length=150)
    plastic_raw_material: Optional[str] = Field(default=None, max_length=150)
    is_active: Optional[bool] = None

    @field_validator("part_no", "mould_name")
    @classmethod
    def _validate_optional_non_blank(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field cannot be blank.")
        return cleaned

    @field_validator("pm_cycle_target", "plastic_raw_material")
    @classmethod
    def _validate_optional_text(cls, value: Optional[str]) -> Optional[str]:
        return _clean_optional_str(value)


class MouldResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    mould_id: int
    part_no: str
    mould_name: str
    pm_cycle_target: Optional[str] = None
    plastic_raw_material: Optional[str] = None
    is_active: bool
    created_by: Optional[int] = None
    updated_by: Optional[int] = None
    created_at: datetime
    updated_at: datetime


class MouldSingleResponse(BaseModel):
    success: bool = True
    message: str
    data: MouldResponse


class MouldListResponse(BaseModel):
    success: bool = True
    total: int
    page: int
    page_size: int
    items: list[MouldResponse]


class MouldDeleteResponse(BaseModel):
    success: bool = True
    message: str
    mould_id: int


class MouldDeleteAllResponse(BaseModel):
    success: bool = True
    deleted_count: int
    message: str


class MouldUploadRowError(BaseModel):
    row: int
    part_no: Optional[str] = None
    reason: str


class MouldUploadResponse(BaseModel):
    success: bool = True
    message: str
    mode: str
    total_rows: int
    created_count: int
    updated_count: int
    skipped_count: int
    errors: list[MouldUploadRowError]
    items: list[MouldResponse]

