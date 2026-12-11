from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.core.database import get_db
from app.core.security import (
    create_access_token,
    get_current_user,
    get_role_permissions,
    verify_password,
)
from app.models.user import Role, User
from app.schemas.auth import (
    AuthMeResponse,
    AuthUserProfile,
    LoginRequest,
    LoginResponse,
    LogoutResponse,
    RoleSummary,
)

router = APIRouter(prefix="/api/auth", tags=["Authentication"])


def _build_auth_user_and_role(user: User) -> tuple[AuthUserProfile, RoleSummary]:
    role = user.role
    user_profile = AuthUserProfile(
        userId=user.user_id,
        employeeCode=user.employee_code,
        fullName=user.full_name,
        email=user.email,
        phoneNumber=user.phone_number,
        department=user.department,
        plant=user.plant,
        roleId=user.role_id,
        roleName=role.role_name,
        status=user.status,
        lastLoginAt=user.last_login_at,
        createdAt=user.created_at,
        updatedAt=user.updated_at,
    )
    role_summary = RoleSummary(
        roleId=role.role_id,
        roleName=role.role_name,
        description=role.description,
        isDefault=bool(role.is_default),
        isProtected=bool(role.is_protected),
    )
    return user_profile, role_summary


@router.post("/login", response_model=LoginResponse, status_code=status.HTTP_200_OK)
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> LoginResponse:
    user = (
        db.query(User)
        .options(joinedload(User.role))
        .join(Role, User.role_id == Role.role_id)
        .filter(User.employee_code == payload.employee_code)
        .first()
    )

    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid employee code or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if user.status != "Active":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is inactive. Please contact your administrator.",
        )

    db.query(User).filter(User.user_id == user.user_id).update(
        {User.last_login_at: func.sysdatetime()},
        synchronize_session=False,
    )
    db.commit()
    db.refresh(user)

    user_profile, role_summary = _build_auth_user_and_role(user)
    permissions = get_role_permissions(db, user.role_id)

    token_payload = {
        "sub": str(user.user_id),
        "employee_code": user.employee_code,
        "role_id": user.role_id,
        "role_name": role_summary.roleName,
        "token_version": user.token_version,
    }
    access_token = create_access_token(token_payload)

    return LoginResponse(
        success=True,
        message="Login successful.",
        token=access_token,
        access_token=access_token,
        token_type="bearer",
        user=user_profile,
        role=role_summary,
        permissions=permissions,
    )


@router.get("/me", response_model=AuthMeResponse, status_code=status.HTTP_200_OK)
def get_me(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AuthMeResponse:
    user_profile, role_summary = _build_auth_user_and_role(current_user)
    permissions = get_role_permissions(db, current_user.role_id)
    return AuthMeResponse(
        success=True,
        user=user_profile,
        role=role_summary,
        permissions=permissions,
    )


@router.post("/logout", response_model=LogoutResponse, status_code=status.HTTP_200_OK)
def logout(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> LogoutResponse:
    db.query(User).filter(User.user_id == current_user.user_id).update(
        {
            User.token_version: User.token_version + 1,
            User.updated_at: func.sysdatetime(),
        },
        synchronize_session=False,
    )
    db.commit()

    return LogoutResponse(
        success=True,
        message="Logged out successfully.",
    )
