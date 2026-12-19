from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator, model_validator

SparePartStatus = Literal[
    "In Stock",
    "Low Stock",
    "Out of Stock",
    "Active",
    "Inactive",
]

_STATUS_CANONICAL_MAP: dict[str, SparePartStatus] = {
    "in stock": "In Stock",
    "low stock": "Low Stock",
    "critical": "Low Stock",
    "critical stock": "Low Stock",
    "reorder required": "Low Stock",
    "out of stock": "Out of Stock",
    "active": "Active",
    "inactive": "Inactive",
}


def compute_spare_part_status(available_stock: int, min_stock: int) -> SparePartStatus:
    """Derive DB stock status from AvailableStock and MinStock."""
    if available_stock <= 0:
        return "Out of Stock"
    if available_stock <= min_stock:
        return "Low Stock"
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
            "Status must be one of: 'In Stock', 'Low Stock', 'Out of Stock', 'Active', 'Inactive'."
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
