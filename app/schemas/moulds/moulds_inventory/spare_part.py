from datetime import datetime
from typing import Any, Optional

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator


def _clean_optional_str(value: Any, max_len: Optional[int] = None) -> Optional[str]:
    if value is None:
        return None
    cleaned = str(value).strip()
    if not cleaned:
        return None
    return cleaned[:max_len] if max_len else cleaned


class MouldSparePartCreate(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    part_name: str = Field(
        ...,
        min_length=1,
        max_length=250,
        validation_alias=AliasChoices("part_name", "PartName", "partName"),
    )
    category: Optional[str] = Field(
        default=None,
        max_length=100,
        validation_alias=AliasChoices("category", "Category"),
    )
    uom: Optional[str] = Field(
        default="Nos",
        max_length=50,
        validation_alias=AliasChoices("uom", "UOM", "unit"),
    )
    available_stock: int = Field(
        default=0,
        ge=0,
        validation_alias=AliasChoices(
            "available_stock", "AvailableStock", "availableStock", "present_stock"
        ),
    )
    min_stock_level: int = Field(
        default=0,
        ge=0,
        validation_alias=AliasChoices(
            "min_stock_level", "MinStock", "minStockLevel", "min_stock"
        ),
    )
    max_stock_level: int = Field(
        default=0,
        ge=0,
        validation_alias=AliasChoices(
            "max_stock_level", "MaxStock", "maxStockLevel", "max_stock"
        ),
    )
    reorder_level: Optional[int] = Field(
        default=None,
        ge=0,
        validation_alias=AliasChoices("reorder_level", "ReorderLevel", "reorderLevel"),
    )
    lead_time: Optional[str] = Field(
        default=None,
        max_length=100,
        validation_alias=AliasChoices("lead_time", "LeadTime", "leadTime"),
    )
    storage_location: Optional[str] = Field(
        default=None,
        max_length=200,
        validation_alias=AliasChoices(
            "storage_location", "StorageLocation", "storageLocation"
        ),
    )
    remark: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("remark", "Remark", "remarks"),
    )

    @field_validator("part_name", mode="before")
    @classmethod
    def _validate_part_name(cls, value: Any) -> str:
        cleaned = _clean_optional_str(value, max_len=250)
        if not cleaned:
            raise ValueError("Part Name cannot be blank.")
        return cleaned

    @field_validator("category", "uom", "lead_time", "storage_location", "remark", mode="before")
    @classmethod
    def _validate_optional_strings(cls, value: Any) -> Optional[str]:
        return _clean_optional_str(value)


class MouldSparePartUpdate(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    part_name: Optional[str] = Field(
        default=None,
        min_length=1,
        max_length=250,
        validation_alias=AliasChoices("part_name", "PartName", "partName"),
    )
    category: Optional[str] = Field(
        default=None,
        max_length=100,
        validation_alias=AliasChoices("category", "Category"),
    )
    uom: Optional[str] = Field(
        default=None,
        max_length=50,
        validation_alias=AliasChoices("uom", "UOM", "unit"),
    )
    available_stock: Optional[int] = Field(
        default=None,
        ge=0,
        validation_alias=AliasChoices(
            "available_stock", "AvailableStock", "availableStock", "present_stock"
        ),
    )
    min_stock_level: Optional[int] = Field(
        default=None,
        ge=0,
        validation_alias=AliasChoices(
            "min_stock_level", "MinStock", "minStockLevel", "min_stock"
        ),
    )
    max_stock_level: Optional[int] = Field(
        default=None,
        ge=0,
        validation_alias=AliasChoices(
            "max_stock_level", "MaxStock", "maxStockLevel", "max_stock"
        ),
    )
    reorder_level: Optional[int] = Field(
        default=None,
        ge=0,
        validation_alias=AliasChoices("reorder_level", "ReorderLevel", "reorderLevel"),
    )
    lead_time: Optional[str] = Field(
        default=None,
        max_length=100,
        validation_alias=AliasChoices("lead_time", "LeadTime", "leadTime"),
    )
    storage_location: Optional[str] = Field(
        default=None,
        max_length=200,
        validation_alias=AliasChoices(
            "storage_location", "StorageLocation", "storageLocation"
        ),
    )
    remark: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("remark", "Remark", "remarks"),
    )

    @field_validator("part_name", mode="before")
    @classmethod
    def _validate_optional_part_name(cls, value: Any) -> Optional[str]:
        if value is None:
            return None
        cleaned = _clean_optional_str(value, max_len=250)
        if not cleaned:
            raise ValueError("Part Name cannot be blank.")
        return cleaned

    @field_validator("category", "uom", "lead_time", "storage_location", "remark", mode="before")
    @classmethod
    def _validate_optional_strings(cls, value: Any) -> Optional[str]:
        return _clean_optional_str(value)


class MouldSparePartStockAdjustIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    transaction_type: str = Field(
        ...,
        validation_alias=AliasChoices("transaction_type", "transactionType", "type"),
    )
    quantity: int = Field(..., gt=0)
    mould_id: Optional[int] = Field(
        default=None,
        ge=1,
        validation_alias=AliasChoices("mould_id", "mouldId"),
    )
    mould_name: Optional[str] = Field(
        default=None,
        max_length=300,
        validation_alias=AliasChoices("mould_name", "mouldName"),
    )
    mould_breakdown_id: Optional[int] = Field(
        default=None,
        ge=1,
        validation_alias=AliasChoices("mould_breakdown_id", "mouldBreakdownId"),
    )
    issued_to_reference: Optional[str] = Field(
        default=None,
        max_length=200,
        validation_alias=AliasChoices(
            "issued_to_reference", "issuedToReference", "reference"
        ),
    )
    purpose: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("purpose", "remarks"),
    )

    @field_validator("transaction_type", mode="before")
    @classmethod
    def _validate_txn_type(cls, value: Any) -> str:
        normalized = str(value or "").strip().upper()
        alias_map = {
            "IN": "ADD",
            "ADD": "ADD",
            "RETURN": "RETURN",
            "OUT": "DEDUCT",
            "DEDUCT": "DEDUCT",
            "ADJUST": "ADJUSTMENT",
            "ADJUSTMENT": "ADJUSTMENT",
        }
        if normalized not in alias_map:
            raise ValueError(
                "transaction_type must be one of: ADD, DEDUCT, ADJUSTMENT, RETURN, IN, OUT, ADJUST."
            )
        return alias_map[normalized]

    @field_validator("mould_name", "issued_to_reference", "purpose", mode="before")
    @classmethod
    def _clean_texts(cls, value: Any) -> Optional[str]:
        return _clean_optional_str(value)


class MouldSparePartOut(BaseModel):
    part_id: int
    part_code: str
    part_name: str
    category: Optional[str] = None
    uom: Optional[str] = None
    available_stock: int
    min_stock_level: int
    max_stock_level: int
    reorder_level: Optional[int] = None
    lead_time: Optional[str] = None
    storage_location: Optional[str] = None
    remark: Optional[str] = None
    status: str
    is_active: bool
    created_by: Optional[int] = None
    updated_by: Optional[int] = None
    created_at: datetime
    updated_at: datetime


class MouldSparePartSingleResponse(BaseModel):
    success: bool = True
    message: str
    data: MouldSparePartOut


class MouldSparePartListResponse(BaseModel):
    success: bool = True
    total: int
    page: int
    page_size: int
    items: list[MouldSparePartOut]


class MouldSparePartDeleteResponse(BaseModel):
    success: bool = True
    message: str
    part_id: int


class MouldStockTransactionOut(BaseModel):
    transaction_id: int
    transaction_code: str
    part_id: int
    part_name: str
    transaction_type: str
    quantity: int
    previous_stock: int
    updated_stock: int
    mould_id: Optional[int] = None
    mould_name: Optional[str] = None
    mould_breakdown_id: Optional[int] = None
    issued_to_reference: Optional[str] = None
    purpose: Optional[str] = None
    transaction_date: datetime
    updated_by_user_id: Optional[int] = None
    updated_by_name: Optional[str] = None
    created_at: datetime


class MouldStockTransactionSingleResponse(BaseModel):
    success: bool = True
    message: str
    data: MouldStockTransactionOut
    part: MouldSparePartOut


class MouldStockTransactionListResponse(BaseModel):
    success: bool = True
    total: int
    page: int
    page_size: int
    items: list[MouldStockTransactionOut]
