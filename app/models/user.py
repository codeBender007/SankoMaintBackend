from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    Unicode,
    func,
    text,
)
from sqlalchemy.orm import relationship

from app.core.database import Base


class Role(Base):
    __tablename__ = "roles"
    __table_args__ = {"schema": "dbo"}

    role_id = Column(Integer, primary_key=True, autoincrement=True)
    role_name = Column(Unicode(50), nullable=False, unique=True)
    description = Column(Unicode(300), nullable=True)
    is_default = Column(Boolean, nullable=False, server_default=text("0"))
    is_protected = Column(Boolean, nullable=False, server_default=text("0"))
    created_at = Column(DateTime, nullable=False, server_default=func.sysdatetime())
    updated_at = Column(DateTime, nullable=False, server_default=func.sysdatetime())

    users = relationship("User", back_populates="role")
    role_permissions = relationship(
        "RolePermission",
        back_populates="role",
        cascade="all, delete-orphan",
    )


class Permission(Base):
    __tablename__ = "permissions"
    __table_args__ = {"schema": "dbo"}

    permission_key = Column(Unicode(80), primary_key=True)
    module_id = Column(Unicode(50), nullable=False)
    module_name = Column(Unicode(80), nullable=False)
    label = Column(Unicode(100), nullable=False)
    display_order = Column(Integer, nullable=False, server_default=text("0"))

    role_permissions = relationship("RolePermission", back_populates="permission")


class RolePermission(Base):
    __tablename__ = "role_permissions"
    __table_args__ = {"schema": "dbo"}

    role_permission_id = Column(Integer, primary_key=True, autoincrement=True)
    role_id = Column(
        Integer,
        ForeignKey("dbo.roles.role_id", ondelete="CASCADE"),
        nullable=False,
    )
    permission_key = Column(
        Unicode(80),
        ForeignKey("dbo.permissions.permission_key", ondelete="CASCADE"),
        nullable=False,
    )
    created_at = Column(DateTime, nullable=False, server_default=func.sysdatetime())

    role = relationship("Role", back_populates="role_permissions")
    permission = relationship("Permission", back_populates="role_permissions")


class User(Base):
    __tablename__ = "users"
    __table_args__ = {"schema": "dbo"}

    user_id = Column(Integer, primary_key=True, autoincrement=True)
    employee_code = Column(Unicode(30), nullable=False, unique=True)
    full_name = Column(Unicode(100), nullable=False)
    email = Column(Unicode(120), nullable=True)
    phone_number = Column(Unicode(25), nullable=True)
    password_hash = Column(Unicode(255), nullable=False)
    department = Column(Unicode(80), nullable=True)
    plant = Column(Unicode(80), nullable=True)
    role_id = Column(Integer, ForeignKey("dbo.roles.role_id"), nullable=False)
    status = Column(Unicode(20), nullable=False, server_default=text("N'Active'"))
    token_version = Column(Integer, nullable=False, server_default=text("0"))
    last_login_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, nullable=False, server_default=func.sysdatetime())
    updated_at = Column(DateTime, nullable=False, server_default=func.sysdatetime())

    role = relationship("Role", back_populates="users")
