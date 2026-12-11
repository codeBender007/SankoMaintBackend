from datetime import datetime
from typing import Optional

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator


def _clean_permission_keys(keys: list[str]) -> list[str]:
    seen: set[str] = set()
    cleaned: list[str] = []
    for raw in keys:
        item = raw.strip()
        if not item:
            continue
        if item not in seen:
            seen.add(item)
            cleaned.append(item)
    return cleaned


class PermissionItem(BaseModel):
    key: str
    label: str
    displayOrder: int


class PermissionModule(BaseModel):
    id: str
    name: str
    permissions: list[PermissionItem]


class PermissionFlatItem(BaseModel):
    permissionKey: str
    moduleId: str
    moduleName: str
    label: str
    displayOrder: int


class PermissionCatalogResponse(BaseModel):
    success: bool = True
    totalPermissions: int
    modules: list[PermissionModule]
    permissions: list[PermissionFlatItem]


class RoleCreate(BaseModel):
    role_name: str = Field(
        ...,
        min_length=1,
        max_length=50,
        validation_alias=AliasChoices("role_name", "roleName", "name"),
    )
    description: Optional[str] = Field(default=None, max_length=300)
    is_default: bool = Field(
        default=False,
        validation_alias=AliasChoices("is_default", "isDefault"),
    )
    permission_keys: list[str] = Field(
        default_factory=list,
        validation_alias=AliasChoices("permission_keys", "permissionKeys", "permissions"),
    )

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @field_validator("role_name")
    @classmethod
    def validate_role_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Role name is required.")
        return cleaned

    @field_validator("description")
    @classmethod
    def normalize_description(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned if cleaned else None

    @field_validator("permission_keys")
    @classmethod
    def normalize_permissions(cls, value: list[str]) -> list[str]:
        return _clean_permission_keys(value)


class RoleUpdate(BaseModel):
    role_name: Optional[str] = Field(
        default=None,
        max_length=50,
        validation_alias=AliasChoices("role_name", "roleName", "name"),
    )
    description: Optional[str] = Field(default=None, max_length=300)
    is_default: Optional[bool] = Field(
        default=None,
        validation_alias=AliasChoices("is_default", "isDefault"),
    )
    permission_keys: Optional[list[str]] = Field(
        default=None,
        validation_alias=AliasChoices("permission_keys", "permissionKeys", "permissions"),
    )

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    @field_validator("role_name")
    @classmethod
    def validate_role_name(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Role name cannot be blank.")
        return cleaned

    @field_validator("description")
    @classmethod
    def normalize_description(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned if cleaned else None

    @field_validator("permission_keys")
    @classmethod
    def normalize_permissions(cls, value: Optional[list[str]]) -> Optional[list[str]]:
        if value is None:
            return None
        return _clean_permission_keys(value)


class RoleDetailOut(BaseModel):
    roleId: int
    roleName: str
    description: Optional[str] = None
    isDefault: bool = False
    isProtected: bool = False
    userCount: int = 0
    permissions: list[str] = Field(default_factory=list)
    createdAt: Optional[datetime] = None
    updatedAt: Optional[datetime] = None


class RoleListResponse(BaseModel):
    success: bool = True
    total: int
    roles: list[RoleDetailOut]


class RoleSingleResponse(BaseModel):
    success: bool = True
    role: RoleDetailOut


class RoleMutationResponse(BaseModel):
    success: bool = True
    message: str
    role: RoleDetailOut


class RoleDeleteResponse(BaseModel):
    success: bool = True
    message: str
    deletedRoleId: int
