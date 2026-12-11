from datetime import datetime
from typing import Optional

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator


class LoginRequest(BaseModel):
    employee_code: str = Field(
        ...,
        min_length=1,
        validation_alias=AliasChoices("employee_code", "employeeCode"),
    )
    password: str = Field(..., min_length=1)

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @field_validator("employee_code")
    @classmethod
    def strip_employee_code(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Employee code is required.")
        return cleaned


class RoleSummary(BaseModel):
    roleId: int
    roleName: str
    description: Optional[str] = None
    isDefault: bool = False
    isProtected: bool = False


class AuthUserProfile(BaseModel):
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


class LoginResponse(BaseModel):
    success: bool = True
    message: str = "Login successful."
    token: str
    access_token: str
    token_type: str = "bearer"
    user: AuthUserProfile
    role: RoleSummary
    permissions: list[str] = Field(default_factory=list)


class AuthMeResponse(BaseModel):
    success: bool = True
    user: AuthUserProfile
    role: RoleSummary
    permissions: list[str] = Field(default_factory=list)


class LogoutResponse(BaseModel):
    success: bool = True
    message: str
