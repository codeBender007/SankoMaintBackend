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


class MachineQRCode(Base):
    """Machine QR code registry mapped to dbo.MachineQRCodes."""

    __tablename__ = "MachineQRCodes"
    __table_args__ = {"schema": "dbo"}

    qr_id = Column(Integer, primary_key=True, autoincrement=True)
    qr_token = Column(Unicode(64), nullable=False, unique=True, index=True)
    machine_id = Column(
        Integer,
        ForeignKey("dbo.MachineList.MachineId", ondelete="NO ACTION"),
        nullable=False,
        index=True,
    )
    sub_machine_id = Column(
        Integer,
        ForeignKey("dbo.SubMachineList.SubMachineId", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    qr_label = Column(Unicode(200), nullable=True)
    is_active = Column(Boolean, nullable=False, server_default=text("1"))
    created_by_user_id = Column(Integer, nullable=True)
    created_at = Column(DateTime, nullable=False, server_default=func.sysdatetime())
    updated_at = Column(DateTime, nullable=False, server_default=func.sysdatetime())

    machine = relationship("MachineList", foreign_keys=[machine_id])
    sub_machine = relationship("SubMachineList", foreign_keys=[sub_machine_id])
