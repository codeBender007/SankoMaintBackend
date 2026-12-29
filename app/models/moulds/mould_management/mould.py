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

from app.core.database import Base


class Mould(Base):
    __tablename__ = "moulds"
    __table_args__ = {"schema": "dbo"}

    mould_id = Column(Integer, primary_key=True, autoincrement=True)
    part_no = Column(Unicode(100), nullable=False, index=True)
    mould_name = Column(Unicode(255), nullable=False)
    pm_cycle_target = Column(Unicode(150), nullable=True)
    plastic_raw_material = Column(Unicode(150), nullable=True)
    is_active = Column(Boolean, nullable=False, server_default=text("1"))
    created_by = Column(Integer, ForeignKey("dbo.users.user_id"), nullable=True)
    updated_by = Column(Integer, ForeignKey("dbo.users.user_id"), nullable=True)
    created_at = Column(DateTime, nullable=False, server_default=func.sysdatetime())
    updated_at = Column(
        DateTime,
        nullable=False,
        server_default=func.sysdatetime(),
        onupdate=func.sysdatetime(),
    )
