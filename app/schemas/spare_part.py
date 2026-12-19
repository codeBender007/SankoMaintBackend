from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator, model_validator

SparePartStatus = Literal[
    "In Stock",
    "Critical",
    "Low Stock",
    "Out of Stock",
    "Active",
    "Inactive",
]

_STATUS_CANONICAL_MAP: dict[str, SparePartStatus] = {
    "in stock": "In Stock",
    "critical": "Critical",
    "low stock": "Low Stock",
    "out of stock": "Out of Stock",
    "active": "Active",
    "inactive": "Inactive",
}


def compute_spare_part_status(available_stock: int, min_stock: int) -> SparePartStatus:
    """Strictly derive stock status from AvailableStock and MinStock."""
    if available_stock <= 0:
        return "Out of Stock"
    if available_stock <= min_stock:
        return "Critical"
    return "In Stock"


def normalize_spare_part_status(value: Any) -> Optional[SparePartStatus]:
    if value is None:
        return None
    cleaned = str(value).strip()
    if not cleaned:
        return None
    mapped = _STATUS_CANONICAL_MAP.get(cleaned.lower())
    if mapped is None:
        raise ValueError(
            "Status must be one of: 'In Stock', 'Critical', 'Low Stock', 'Out of Stock', 'Active', 'Inactive'."
        )
    return mapped


def _parse_non_negative_int(value: Any, field_label: str) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{field_label} must be a non-negative integer.")
    if isinstance(value, int):
        parsed = value
    elif isinstance(value, float):
        if not value.is_integer():
            raise ValueError(f"{field_label} must be a whole integer.")
        parsed = int(value)
    else:
        text_val = str(value).strip() if value is not None else ""
        if not text_val:
            raise ValueError(f"{field_label} is required.")
        try:
            parsed = int(text_val)
        except ValueError as exc:
            raise ValueError(f"{field_label} must be a valid integer.") from exc

    if parsed < 0:
        raise ValueError(f"{field_label} must be greater than or equal to 0.")
    return parsed


def _clean_part_name(value: Any) -> str:
    if value is None:
        raise ValueError("PartName is required.")
    cleaned = str(value).strip()
    if not cleaned:
        raise ValueError("PartName cannot be empty.")
    if len(cleaned) > 250:
        raise ValueError("PartName cannot exceed 250 characters.")
    return cleaned


class SparePartCreate(BaseModel):
    PartName: str = Field(
        ...,
        min_length=1,
        max_length=250,
        validation_alias=AliasChoices("PartName", "part_name", "partName"),
    )
    AvailableStock: int = Field(
        default=0,
        ge=0,
        validation_alias=AliasChoices(
            "AvailableStock", "available_stock", "availableStock"
        ),
    )
    MinStock: int = Field(
        default=0,
        ge=0,
        validation_alias=AliasChoices(
            "MinStock", "min_stock", "minStock", "minStockLevel", "minThreshold"
        ),
    )
    MaxStock: int = Field(
        default=0,
        ge=0,
        validation_alias=AliasChoices(
            "MaxStock", "max_stock", "maxStock", "maxStockLevel"
        ),
    )
    Status: Optional[SparePartStatus] = Field(
        default=None,
        validation_alias=AliasChoices("Status", "status"),
    )

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @field_validator("PartName", mode="before")
    @classmethod
    def validate_part_name(cls, value: Any) -> str:
        return _clean_part_name(value)

    @field_validator("AvailableStock", mode="before")
    @classmethod
    def validate_available_stock(cls, value: Any) -> int:
        if value is None or (isinstance(value, str) and value.strip() == ""):
            return 0
        return _parse_non_negative_int(value, "AvailableStock")

    @field_validator("MinStock", mode="before")
    @classmethod
    def validate_min_stock(cls, value: Any) -> int:
        if value is None or (isinstance(value, str) and value.strip() == ""):
            return 0
        return _parse_non_negative_int(value, "MinStock")

    @field_validator("MaxStock", mode="before")
    @classmethod
    def validate_max_stock(cls, value: Any) -> int:
        if value is None or (isinstance(value, str) and value.strip() == ""):
            return 0
        return _parse_non_negative_int(value, "MaxStock")

    @field_validator("Status", mode="before")
    @classmethod
    def validate_status(cls, value: Any) -> Optional[SparePartStatus]:
        return normalize_spare_part_status(value)

    @model_validator(mode="after")
    def validate_stock_bounds(self) -> "SparePartCreate":
        if self.MaxStock < self.MinStock:
            raise ValueError("MaxStock must be greater than or equal to MinStock.")
        return self


class SparePartUpdate(BaseModel):
    PartName: Optional[str] = Field(
        default=None,
        min_length=1,
        max_length=250,
        validation_alias=AliasChoices("PartName", "part_name", "partName"),
    )
    AvailableStock: Optional[int] = Field(
        default=None,
        ge=0,
        validation_alias=AliasChoices(
            "AvailableStock", "available_stock", "availableStock"
        ),
    )
    MinStock: Optional[int] = Field(
        default=None,
        ge=0,
        validation_alias=AliasChoices(
            "MinStock", "min_stock", "minStock", "minStockLevel", "minThreshold"
        ),
    )
    MaxStock: Optional[int] = Field(
        default=None,
        ge=0,
        validation_alias=AliasChoices(
            "MaxStock", "max_stock", "maxStock", "maxStockLevel"
        ),
    )
    Status: Optional[SparePartStatus] = Field(
        default=None,
        validation_alias=AliasChoices("Status", "status"),
    )

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @field_validator("PartName", mode="before")
    @classmethod
    def validate_part_name(cls, value: Any) -> Optional[str]:
        if value is None:
            return None
        return _clean_part_name(value)

    @field_validator("AvailableStock", mode="before")
    @classmethod
    def validate_available_stock(cls, value: Any) -> Optional[int]:
        if value is None:
            return None
        return _parse_non_negative_int(value, "AvailableStock")

    @field_validator("MinStock", mode="before")
    @classmethod
    def validate_min_stock(cls, value: Any) -> Optional[int]:
        if value is None:
            return None
        return _parse_non_negative_int(value, "MinStock")

    @field_validator("MaxStock", mode="before")
    @classmethod
    def validate_max_stock(cls, value: Any) -> Optional[int]:
        if value is None:
            return None
        return _parse_non_negative_int(value, "MaxStock")

    @field_validator("Status", mode="before")
    @classmethod
    def validate_status(cls, value: Any) -> Optional[SparePartStatus]:
        return normalize_spare_part_status(value)

    @model_validator(mode="after")
    def validate_partial_stock_bounds(self) -> "SparePartUpdate":
        if (
            self.MinStock is not None
            and self.MaxStock is not None
            and self.MaxStock < self.MinStock
        ):
            raise ValueError("MaxStock must be greater than or equal to MinStock.")
        return self


class SparePartOut(BaseModel):
    # Canonical DB column names
    PartId: int
    PartName: str
    AvailableStock: int
    MinStock: int
    MaxStock: int
    Status: str
    CreatedAt: Optional[datetime] = None
    UpdatedAt: Optional[datetime] = None

    # Frontend camelCase compatibility keys
    partId: int
    partName: str
    availableStock: int
    minStockLevel: int
    maxStockLevel: int
    status: str


class SparePartListResponse(BaseModel):
    success: bool = True
    total: int
    page: int
    page_size: int
    total_pages: int
    items: list[SparePartOut] = Field(default_factory=list)


class SparePartSingleResponse(BaseModel):
    success: bool = True
    spare_part: SparePartOut


class SparePartMutationResponse(BaseModel):
    success: bool = True
    message: str
    spare_part: SparePartOut


class SparePartDeleteResponse(BaseModel):
    success: bool = True
    message: str
    deletedPartId: int


SparePartTransactionType = Literal["ADD", "DEDUCT", "ADJUSTMENT", "RETURN"]

_TXN_TYPE_CANONICAL_MAP: dict[str, SparePartTransactionType] = {
    "add": "ADD",
    "stock in": "ADD",
    "stock_in": "ADD",
    "in": "ADD",
    "deduct": "DEDUCT",
    "stock out": "DEDUCT",
    "stock_out": "DEDUCT",
    "out": "DEDUCT",
    "adjustment": "ADJUSTMENT",
    "adjust": "ADJUSTMENT",
    "return": "RETURN",
}


def normalize_transaction_type(value: Any) -> Optional[SparePartTransactionType]:
    if value is None:
        return None
    cleaned = str(value).strip()
    if not cleaned:
        return None
    mapped = _TXN_TYPE_CANONICAL_MAP.get(cleaned.lower())
    if mapped is None:
        raise ValueError(
            "transaction_type must be one of: 'ADD', 'DEDUCT', 'ADJUSTMENT', 'RETURN' (or 'Stock In' / 'Stock Out')."
        )
    return mapped


class BreakdownSparePartUsedIn(BaseModel):
    PartId: Optional[int] = Field(
        default=None,
        ge=1,
        validation_alias=AliasChoices("PartId", "part_id", "partId", "partCode", "part_code"),
    )
    quantity_used: Optional[int] = Field(
        default=None,
        ge=1,
        validation_alias=AliasChoices("quantity_used", "quantityUsed", "quantity", "qty"),
    )

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @field_validator("PartId", mode="before")
    @classmethod
    def validate_part_id(cls, value: Any) -> Optional[int]:
        if value is None or (isinstance(value, str) and value.strip() == ""):
            return None
        if isinstance(value, bool):
            raise ValueError("PartId must be a valid positive integer.")
        if isinstance(value, int):
            if value < 1:
                raise ValueError("PartId must be greater than or equal to 1.")
            return value
        text_val = str(value).strip()
        try:
            parsed = int(text_val)
        except ValueError as exc:
            raise ValueError(f"PartId must be a valid integer, got '{value}'.") from exc
        if parsed < 1:
            raise ValueError("PartId must be greater than or equal to 1.")
        return parsed

    @field_validator("quantity_used", mode="before")
    @classmethod
    def validate_quantity_used(cls, value: Any) -> Optional[int]:
        if value is None or (isinstance(value, str) and value.strip() == ""):
            return None
        if isinstance(value, bool):
            raise ValueError("quantity_used must be a positive integer.")
        if isinstance(value, int):
            parsed = value
        elif isinstance(value, float):
            if not value.is_integer():
                raise ValueError("quantity_used must be a whole integer.")
            parsed = int(value)
        else:
            try:
                parsed = int(str(value).strip())
            except ValueError as exc:
                raise ValueError("quantity_used must be a valid integer.") from exc
        if parsed < 1:
            raise ValueError("quantity_used must be greater than 0.")
        return parsed

    @model_validator(mode="after")
    def validate_row_completeness(self) -> "BreakdownSparePartUsedIn":
        # Allow completely empty UI placeholder rows (ignored by endpoint)
        if self.PartId is None and self.quantity_used is None:
            return self
        if self.PartId is None:
            raise ValueError("PartId is required when quantity_used is provided.")
        if self.quantity_used is None:
            raise ValueError("quantity_used is required when PartId is provided.")
        return self


class BreakdownSparePartUsedOut(BaseModel):
    usage_id: int
    breakdown_id: int
    PartId: int
    partId: int
    partCode: str
    PartName: str
    partName: str
    quantity_used: int
    quantityUsed: int
    used_by_user_id: Optional[int] = None
    created_at: Optional[datetime] = None


class SparePartTransactionOut(BaseModel):
    # Canonical DB column names
    transaction_id: int
    transaction_code: str
    PartId: int
    part_name: str
    transaction_type: SparePartTransactionType
    quantity: int
    previous_stock: int
    updated_stock: int
    machine_id: Optional[int] = None
    machine_name: Optional[str] = None
    breakdown_id: Optional[int] = None
    issued_to_reference: Optional[str] = None
    purpose: Optional[str] = None
    transaction_date: datetime
    updated_by_user_id: Optional[int] = None
    updated_by_name: Optional[str] = None
    created_at: Optional[datetime] = None

    # Frontend Inventory Transaction History display keys
    transactionId: str
    partId: int
    partName: str
    transactionType: str
    previousStock: int
    updatedStock: int
    machine: str
    party: str
    transactionDate: str
    updatedBy: str


class SparePartTransactionListResponse(BaseModel):
    success: bool = True
    total: int
    page: int
    page_size: int
    total_pages: int
    items: list[SparePartTransactionOut] = Field(default_factory=list)
