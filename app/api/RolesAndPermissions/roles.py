from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.core.database import get_db
from app.core.security import require_permission
from app.models.user import Permission, Role, RolePermission, User
from app.schemas.role import (
    PermissionCatalogResponse,
    PermissionFlatItem,
    PermissionItem,
    PermissionModule,
    RoleCreate,
    RoleDeleteResponse,
    RoleDetailOut,
    RoleListResponse,
    RoleMutationResponse,
    RoleSingleResponse,
    RoleUpdate,
)

router = APIRouter(prefix="/api", tags=["Roles & Permissions"])

_require_manage_roles = require_permission("admin.manage_roles")
_ESSENTIAL_ADMIN_PERMISSIONS = (
    "dashboard.view",
    "admin.manage_users",
    "admin.manage_roles",
)


def _get_role_or_404(db: Session, role_id: int) -> Role:
    role = (
        db.query(Role)
        .options(joinedload(Role.role_permissions))
        .filter(Role.role_id == role_id)
        .first()
    )
    if role is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Role with ID {role_id} not found.",
        )
    return role


def _serialize_role(role: Role, user_count: int) -> RoleDetailOut:
    permission_keys = sorted(rp.permission_key for rp in role.role_permissions)
    return RoleDetailOut(
        roleId=role.role_id,
        roleName=role.role_name,
        description=role.description,
        isDefault=bool(role.is_default),
        isProtected=bool(role.is_protected),
        userCount=user_count,
        permissions=permission_keys,
        createdAt=role.created_at,
        updatedAt=role.updated_at,
    )


def _validate_permission_keys(db: Session, permission_keys: list[str]) -> None:
    if not permission_keys:
        return

    existing_rows = (
        db.query(Permission.permission_key)
        .filter(Permission.permission_key.in_(permission_keys))
        .all()
    )
    existing_set = {row[0] for row in existing_rows}
    invalid_keys = [key for key in permission_keys if key not in existing_set]
    if invalid_keys:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid permission key(s): {', '.join(invalid_keys)}.",
        )


def _build_permission_catalog(db: Session) -> PermissionCatalogResponse:
    rows = (
        db.query(Permission)
        .order_by(Permission.display_order.asc(), Permission.permission_key.asc())
        .all()
    )

    modules_map: dict[str, PermissionModule] = {}
    flat_items: list[PermissionFlatItem] = []

    for perm in rows:
        if perm.module_id not in modules_map:
            modules_map[perm.module_id] = PermissionModule(
                id=perm.module_id,
                name=perm.module_name,
                permissions=[],
            )
        modules_map[perm.module_id].permissions.append(
            PermissionItem(
                key=perm.permission_key,
                label=perm.label,
                displayOrder=perm.display_order,
            )
        )
        flat_items.append(
            PermissionFlatItem(
                permissionKey=perm.permission_key,
                moduleId=perm.module_id,
                moduleName=perm.module_name,
                label=perm.label,
                displayOrder=perm.display_order,
            )
        )

    return PermissionCatalogResponse(
        success=True,
        totalPermissions=len(flat_items),
        modules=list(modules_map.values()),
        permissions=flat_items,
    )


@router.get(
    "/roles/permissions",
    response_model=PermissionCatalogResponse,
    status_code=status.HTTP_200_OK,
)
@router.get(
    "/permissions",
    response_model=PermissionCatalogResponse,
    status_code=status.HTTP_200_OK,
)
def get_permissions(
    db: Session = Depends(get_db),
    _: User = Depends(_require_manage_roles),
) -> PermissionCatalogResponse:
    return _build_permission_catalog(db)


@router.get(
    "/roles",
    response_model=RoleListResponse,
    status_code=status.HTTP_200_OK,
)
@router.get(
    "/roles/",
    response_model=RoleListResponse,
    status_code=status.HTTP_200_OK,
    include_in_schema=False,
)
def get_roles(
    db: Session = Depends(get_db),
    _: User = Depends(_require_manage_roles),
) -> RoleListResponse:
    roles = (
        db.query(Role)
        .options(joinedload(Role.role_permissions))
        .order_by(Role.role_id.asc())
        .all()
    )

    count_rows = (
        db.query(User.role_id, func.count(User.user_id))
        .group_by(User.role_id)
        .all()
    )
    user_counts = {role_id: int(count) for role_id, count in count_rows}

    serialized = [_serialize_role(role, user_counts.get(role.role_id, 0)) for role in roles]
    return RoleListResponse(
        success=True,
        total=len(serialized),
        roles=serialized,
    )


@router.get(
    "/roles/{role_id}",
    response_model=RoleSingleResponse,
    status_code=status.HTTP_200_OK,
)
def get_role(
    role_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(_require_manage_roles),
) -> RoleSingleResponse:
    role = _get_role_or_404(db, role_id)
    user_count = int(
        db.query(func.count(User.user_id)).filter(User.role_id == role_id).scalar() or 0
    )
    return RoleSingleResponse(
        success=True,
        role=_serialize_role(role, user_count),
    )


@router.post(
    "/roles",
    response_model=RoleMutationResponse,
    status_code=status.HTTP_201_CREATED,
)
@router.post(
    "/roles/",
    response_model=RoleMutationResponse,
    status_code=status.HTTP_201_CREATED,
    include_in_schema=False,
)
def create_role(
    payload: RoleCreate,
    db: Session = Depends(get_db),
    _: User = Depends(_require_manage_roles),
) -> RoleMutationResponse:
    existing = (
        db.query(Role.role_id)
        .filter(func.lower(Role.role_name) == payload.role_name.lower())
        .first()
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Role '{payload.role_name}' already exists.",
        )

    _validate_permission_keys(db, payload.permission_keys)

    new_role = Role(
        role_name=payload.role_name,
        description=payload.description,
        is_default=payload.is_default,
        is_protected=False,
    )

    try:
        db.add(new_role)
        db.flush()

        if payload.permission_keys:
            db.add_all(
                [
                    RolePermission(role_id=new_role.role_id, permission_key=perm_key)
                    for perm_key in payload.permission_keys
                ]
            )

        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Role '{payload.role_name}' already exists or contains invalid permissions.",
        )

    db.expire_all()
    created = _get_role_or_404(db, new_role.role_id)
    return RoleMutationResponse(
        success=True,
        message=f"Role '{created.role_name}' created successfully.",
        role=_serialize_role(created, 0),
    )


@router.put(
    "/roles/{role_id}",
    response_model=RoleMutationResponse,
    status_code=status.HTTP_200_OK,
)
def update_role(
    role_id: int,
    payload: RoleUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(_require_manage_roles),
) -> RoleMutationResponse:
    role = _get_role_or_404(db, role_id)
    fields_set = payload.model_fields_set

    role_name_changed = False
    permissions_changed = False

    if "role_name" in fields_set and payload.role_name is not None:
        if payload.role_name != role.role_name:
            if role.is_protected:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Protected system roles cannot be renamed.",
                )
            if role.is_default:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Default system roles cannot be renamed.",
                )
            duplicate = (
                db.query(Role.role_id)
                .filter(
                    func.lower(Role.role_name) == payload.role_name.lower(),
                    Role.role_id != role.role_id,
                )
                .first()
            )
            if duplicate is not None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Role '{payload.role_name}' already exists.",
                )
            role.role_name = payload.role_name
            role_name_changed = True

    if "is_default" in fields_set and payload.is_default is not None:
        if bool(payload.is_default) != bool(role.is_default):
            if role.is_protected:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Cannot change the default flag on a protected system role.",
                )
            role.is_default = payload.is_default

    if "description" in fields_set:
        role.description = payload.description

    to_remove: set[str] = set()
    to_add: list[str] = []

    if "permission_keys" in fields_set and payload.permission_keys is not None:
        _validate_permission_keys(db, payload.permission_keys)
        target_keys = set(payload.permission_keys)

        if role.is_protected:
            existing_essential = {
                row[0]
                for row in db.query(Permission.permission_key)
                .filter(Permission.permission_key.in_(_ESSENTIAL_ADMIN_PERMISSIONS))
                .all()
            }
            missing_essential = sorted(existing_essential - target_keys)
            if missing_essential:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        "Protected Admin role must retain essential permissions: "
                        f"{', '.join(missing_essential)}."
                    ),
                )

        existing_keys = {rp.permission_key for rp in role.role_permissions}
        to_remove = existing_keys - target_keys
        to_add = [key for key in payload.permission_keys if key not in existing_keys]
        permissions_changed = bool(to_remove or to_add)

    try:
        role.updated_at = func.sysdatetime()

        if to_remove:
            db.query(RolePermission).filter(
                RolePermission.role_id == role.role_id,
                RolePermission.permission_key.in_(to_remove),
            ).delete(synchronize_session=False)

        if to_add:
            db.add_all(
                [
                    RolePermission(role_id=role.role_id, permission_key=perm_key)
                    for perm_key in to_add
                ]
            )

        if permissions_changed or role_name_changed:
            db.query(User).filter(User.role_id == role.role_id).update(
                {
                    User.token_version: User.token_version + 1,
                    User.updated_at: func.sysdatetime(),
                },
                synchronize_session=False,
            )

        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Role update conflicts with an existing role name or permission constraint.",
        )

    db.expire_all()
    updated = _get_role_or_404(db, role_id)
    user_count = int(
        db.query(func.count(User.user_id)).filter(User.role_id == role_id).scalar() or 0
    )
    return RoleMutationResponse(
        success=True,
        message=f"Role '{updated.role_name}' updated successfully.",
        role=_serialize_role(updated, user_count),
    )


@router.delete(
    "/roles/{role_id}",
    response_model=RoleDeleteResponse,
    status_code=status.HTTP_200_OK,
)
def delete_role(
    role_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(_require_manage_roles),
) -> RoleDeleteResponse:
    role = _get_role_or_404(db, role_id)

    if role.is_protected:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Protected system roles cannot be deleted.",
        )

    if role.is_default:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Default system roles cannot be deleted.",
        )

    user_count = int(
        db.query(func.count(User.user_id)).filter(User.role_id == role_id).scalar() or 0
    )
    if user_count > 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Cannot delete role '{role.role_name}' because {user_count} user(s) "
                "are currently assigned to it. Reassign those users first."
            ),
        )

    role_name = role.role_name
    try:
        db.delete(role)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot delete role '{role_name}' because it is still referenced by existing records.",
        )

    return RoleDeleteResponse(
        success=True,
        message=f"Role '{role_name}' deleted successfully.",
        deletedRoleId=role_id,
    )
