from datetime import datetime
from typing import Literal, Optional

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator

from app.schemas.auth import RoleSummary

UserStatus = Literal["Active", "Inactive"]


def _normalize_optional_str(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned if cleaned else None


def _validate_optional_email(value: Optional[str]) -> Optional[str]:
    cleaned = _normalize_optional_str(value)
    if cleaned is None:
        return None
    if " " in cleaned or "@" not in cleaned:
        raise ValueError("Invalid email address format.")
    local_part, _, domain_part = cleaned.partition("@")
    if not local_part or "." not in domain_part:
        raise ValueError("Invalid email address format.")
    return cleaned


class UserCreate(BaseModel):
    employee_code: str = Field(
        ...,
        min_length=1,
        max_length=30,
        validation_alias=AliasChoices("employee_code", "employeeCode"),
    )
    full_name: str = Field(
        ...,
        min_length=1,
        max_length=100,
        validation_alias=AliasChoices("full_name", "fullName"),
    )
    email: Optional[str] = Field(default=None, max_length=120)
    phone_number: Optional[str] = Field(
        default=None,
        max_length=25,
        validation_alias=AliasChoices("phone_number", "phoneNumber"),
    )
    password: str = Field(..., min_length=1, max_length=255)
    department: Optional[str] = Field(default=None, max_length=80)
    plant: Optional[str] = Field(default=None, max_length=80)
    role_id: int = Field(
        ...,
        gt=0,
        validation_alias=AliasChoices("role_id", "roleId"),
    )
    status: UserStatus = "Active"

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @field_validator("employee_code")
    @classmethod
    def validate_employee_code(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Employee code is required.")
        return cleaned

    @field_validator("full_name")
    @classmethod
    def validate_full_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Full name is required.")
        return cleaned

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: Optional[str]) -> Optional[str]:
        return _validate_optional_email(value)

    @field_validator("phone_number", "department", "plant")
    @classmethod
    def normalize_optional_fields(cls, value: Optional[str]) -> Optional[str]:
        return _normalize_optional_str(value)


class UserUpdate(BaseModel):
    full_name: Optional[str] = Field(
        default=None,
        max_length=100,
        validation_alias=AliasChoices("full_name", "fullName"),
    )
    email: Optional[str] = Field(default=None, max_length=120)
    phone_number: Optional[str] = Field(
        default=None,
        max_length=25,
        validation_alias=AliasChoices("phone_number", "phoneNumber"),
    )
    department: Optional[str] = Field(default=None, max_length=80)
    plant: Optional[str] = Field(default=None, max_length=80)
    role_id: Optional[int] = Field(
        default=None,
        gt=0,
        validation_alias=AliasChoices("role_id", "roleId"),
    )
    status: Optional[UserStatus] = None
    password: Optional[str] = Field(default=None, max_length=255)

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @field_validator("full_name")
    @classmethod
    def validate_full_name(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Full name cannot be blank.")
        return cleaned

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: Optional[str]) -> Optional[str]:
        return _validate_optional_email(value)

    @field_validator("phone_number", "department", "plant")
    @classmethod
    def normalize_optional_fields(cls, value: Optional[str]) -> Optional[str]:
        return _normalize_optional_str(value)

    @field_validator("password")
    @classmethod
    def normalize_password(cls, value: Optional[str]) -> Optional[str]:
        if value is None or value == "":
            return None
        return value


class UserStatusUpdate(BaseModel):
    status: UserStatus


class UserOut(BaseModel):
    userId: int
    employeeCode: str
    fullName: str
    email: Optional[str] = None
    phoneNumber: Optional[str] = None
    department: Optional[str] = None
    plant: Optional[str] = None
    roleId: int
    roleName: str
    status: str
    lastLoginAt: Optional[datetime] = None
    createdAt: Optional[datetime] = None
    updatedAt: Optional[datetime] = None


class UserListResponse(BaseModel):
    success: bool = True
    total: int
    users: list[UserOut]


class UserSingleResponse(BaseModel):
    success: bool = True
    user: UserOut


class UserMutationResponse(BaseModel):
    success: bool = True
    message: str
    user: UserOut


class UserDeleteResponse(BaseModel):
    success: bool = True
    message: str
    deletedUserId: int


class UserRoleListResponse(BaseModel):
    success: bool = True
    roles: list[RoleSummary]
