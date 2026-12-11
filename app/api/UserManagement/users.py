from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.core.database import get_db
from app.core.security import get_password_hash, require_permission
from app.models.user import Role, User
from app.schemas.auth import RoleSummary
from app.schemas.user import (
    UserCreate,
    UserDeleteResponse,
    UserListResponse,
    UserMutationResponse,
    UserOut,
    UserRoleListResponse,
    UserSingleResponse,
    UserStatusUpdate,
    UserUpdate,
)

router = APIRouter(prefix="/api/users", tags=["User Management"])

_PROTECTED_ADMIN_CODE = "adm001"
_require_manage_users = require_permission("admin.manage_users")


def _serialize_user(user: User) -> UserOut:
    return UserOut(
        userId=user.user_id,
        employeeCode=user.employee_code,
        fullName=user.full_name,
        email=user.email,
        phoneNumber=user.phone_number,
        department=user.department,
        plant=user.plant,
        roleId=user.role_id,
        roleName=user.role.role_name if user.role else "",
        status=user.status,
        lastLoginAt=user.last_login_at,
        createdAt=user.created_at,
        updatedAt=user.updated_at,
    )


def _is_protected_admin(user: User) -> bool:
    return (user.employee_code or "").strip().lower() == _PROTECTED_ADMIN_CODE


def _get_user_or_404(db: Session, user_id: int) -> User:
    user = (
        db.query(User)
        .options(joinedload(User.role))
        .filter(User.user_id == user_id)
        .first()
    )
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"User with ID {user_id} not found.",
        )
    return user


@router.get("/roles", response_model=UserRoleListResponse, status_code=status.HTTP_200_OK)
def list_user_roles(
    db: Session = Depends(get_db),
    _: User = Depends(_require_manage_users),
) -> UserRoleListResponse:
    roles = db.query(Role).order_by(Role.role_id.asc()).all()
    return UserRoleListResponse(
        success=True,
        roles=[
            RoleSummary(
                roleId=r.role_id,
                roleName=r.role_name,
                description=r.description,
                isDefault=bool(r.is_default),
                isProtected=bool(r.is_protected),
            )
            for r in roles
        ],
    )


@router.get("", response_model=UserListResponse, status_code=status.HTTP_200_OK)
@router.get("/", response_model=UserListResponse, status_code=status.HTTP_200_OK, include_in_schema=False)
def get_users(
    search: Optional[str] = Query(default=None),
    role: Optional[str] = Query(default=None),
    role_id: Optional[int] = Query(default=None),
    roleId: Optional[int] = Query(default=None),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    department: Optional[str] = Query(default=None),
    plant: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(_require_manage_users),
) -> UserListResponse:
    query = (
        db.query(User)
        .options(joinedload(User.role))
        .join(Role, User.role_id == Role.role_id)
    )

    if search and search.strip():
        pattern = f"%{search.strip()}%"
        query = query.filter(
            or_(
                User.employee_code.ilike(pattern),
                User.full_name.ilike(pattern),
                User.email.ilike(pattern),
                User.phone_number.ilike(pattern),
            )
        )

    effective_role_id = role_id if role_id is not None else roleId
    if effective_role_id is not None:
        query = query.filter(User.role_id == effective_role_id)
    elif role and role.strip() and role.strip().lower() != "all roles":
        query = query.filter(Role.role_name == role.strip())

    if status_filter and status_filter.strip() and status_filter.strip().lower() != "all status":
        query = query.filter(User.status == status_filter.strip())

    if department and department.strip():
        query = query.filter(User.department == department.strip())

    if plant and plant.strip():
        query = query.filter(User.plant == plant.strip())

    users = query.order_by(User.user_id.asc()).all()
    serialized = [_serialize_user(u) for u in users]
    return UserListResponse(
        success=True,
        total=len(serialized),
        users=serialized,
    )


@router.post("", response_model=UserMutationResponse, status_code=status.HTTP_201_CREATED)
@router.post("/", response_model=UserMutationResponse, status_code=status.HTTP_201_CREATED, include_in_schema=False)
def create_user(
    payload: UserCreate,
    db: Session = Depends(get_db),
    _: User = Depends(_require_manage_users),
) -> UserMutationResponse:
    role = db.query(Role).filter(Role.role_id == payload.role_id).first()
    if role is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Role with ID {payload.role_id} does not exist.",
        )

    existing_code = (
        db.query(User.user_id)
        .filter(func.lower(User.employee_code) == payload.employee_code.lower())
        .first()
    )
    if existing_code is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Employee code '{payload.employee_code}' already exists.",
        )

    if payload.email is not None:
        existing_email = (
            db.query(User.user_id)
            .filter(func.lower(User.email) == payload.email.lower())
            .first()
        )
        if existing_email is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Email '{payload.email}' is already registered.",
            )

    new_user = User(
        employee_code=payload.employee_code,
        full_name=payload.full_name,
        email=payload.email,
        phone_number=payload.phone_number,
        password_hash=get_password_hash(payload.password),
        department=payload.department,
        plant=payload.plant,
        role_id=payload.role_id,
        status=payload.status,
        token_version=0,
    )

    db.add(new_user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A user with the same employee code or email already exists.",
        )

    created = _get_user_or_404(db, new_user.user_id)
    return UserMutationResponse(
        success=True,
        message="User created successfully.",
        user=_serialize_user(created),
    )


@router.get("/{user_id}", response_model=UserSingleResponse, status_code=status.HTTP_200_OK)
def get_user(
    user_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(_require_manage_users),
) -> UserSingleResponse:
    user = _get_user_or_404(db, user_id)
    return UserSingleResponse(
        success=True,
        user=_serialize_user(user),
    )


def _apply_user_update(
    user_id: int,
    payload: UserUpdate,
    db: Session,
    current_user: User,
) -> UserMutationResponse:
    user = _get_user_or_404(db, user_id)
    fields_set = payload.model_fields_set

    should_invalidate_tokens = False

    if "status" in fields_set and payload.status is not None:
        if payload.status == "Inactive":
            if user.user_id == current_user.user_id:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="You cannot deactivate your own account.",
                )
            if _is_protected_admin(user):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Cannot deactivate the protected system administrator account.",
                )
            if user.status != "Inactive":
                should_invalidate_tokens = True
        user.status = payload.status

    if "role_id" in fields_set and payload.role_id is not None:
        role = db.query(Role).filter(Role.role_id == payload.role_id).first()
        if role is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Role with ID {payload.role_id} does not exist.",
            )
        if payload.role_id != user.role_id:
            user.role_id = payload.role_id
            should_invalidate_tokens = True

    if "email" in fields_set:
        if payload.email is not None:
            existing_email = (
                db.query(User.user_id)
                .filter(
                    func.lower(User.email) == payload.email.lower(),
                    User.user_id != user.user_id,
                )
                .first()
            )
            if existing_email is not None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Email '{payload.email}' is already registered.",
                )
        user.email = payload.email

    if "full_name" in fields_set and payload.full_name is not None:
        user.full_name = payload.full_name

    if "phone_number" in fields_set:
        user.phone_number = payload.phone_number

    if "department" in fields_set:
        user.department = payload.department

    if "plant" in fields_set:
        user.plant = payload.plant

    if "password" in fields_set and payload.password is not None:
        user.password_hash = get_password_hash(payload.password)
        should_invalidate_tokens = True

    user.updated_at = func.sysdatetime()
    if should_invalidate_tokens:
        user.token_version = User.token_version + 1

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Update conflicts with an existing unique email or constraint.",
        )

    db.expire(user)
    updated = _get_user_or_404(db, user_id)
    return UserMutationResponse(
        success=True,
        message="User updated successfully.",
        user=_serialize_user(updated),
    )


@router.put("/{user_id}", response_model=UserMutationResponse, status_code=status.HTTP_200_OK)
def update_user_put(
    user_id: int,
    payload: UserUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_manage_users),
) -> UserMutationResponse:
    return _apply_user_update(user_id, payload, db, current_user)


@router.patch("/{user_id}", response_model=UserMutationResponse, status_code=status.HTTP_200_OK)
def update_user_patch(
    user_id: int,
    payload: UserUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_manage_users),
) -> UserMutationResponse:
    return _apply_user_update(user_id, payload, db, current_user)


@router.patch("/{user_id}/status", response_model=UserMutationResponse, status_code=status.HTTP_200_OK)
def update_user_status(
    user_id: int,
    payload: UserStatusUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_manage_users),
) -> UserMutationResponse:
    user = _get_user_or_404(db, user_id)

    if payload.status == "Inactive":
        if user.user_id == current_user.user_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="You cannot deactivate your own account.",
            )
        if _is_protected_admin(user):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot deactivate the protected system administrator account.",
            )

    update_values = {
        User.status: payload.status,
        User.updated_at: func.sysdatetime(),
    }
    if payload.status == "Inactive" and user.status != "Inactive":
        update_values[User.token_version] = User.token_version + 1

    db.query(User).filter(User.user_id == user_id).update(
        update_values,
        synchronize_session=False,
    )
    db.commit()

    db.expire_all()
    updated = _get_user_or_404(db, user_id)
    return UserMutationResponse(
        success=True,
        message=(
            "User account activated successfully."
            if payload.status == "Active"
            else "User account deactivated successfully."
        ),
        user=_serialize_user(updated),
    )


@router.delete("/{user_id}", response_model=UserDeleteResponse, status_code=status.HTTP_200_OK)
def delete_user(
    user_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_manage_users),
) -> UserDeleteResponse:
    user = _get_user_or_404(db, user_id)

    if user.user_id == current_user.user_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You cannot delete your own account.",
        )

    if _is_protected_admin(user):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot delete the protected system administrator account.",
        )

    db.delete(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot delete this user because it is referenced by other records. Consider deactivating the account instead.",
        )

    return UserDeleteResponse(
        success=True,
        message=f"User '{user.employee_code}' deleted successfully.",
        deletedUserId=user_id,
    )
