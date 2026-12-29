from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Unicode,
    UnicodeText,
    func,
    text,
)
from sqlalchemy.orm import relationship

from app.core.database import Base


class MachineBreakdown(Base):
    __tablename__ = "MachineBreakdowns"
    __table_args__ = {"schema": "dbo"}

    breakdown_id = Column(Integer, primary_key=True, autoincrement=True)
    breakdown_code = Column(Unicode(30), nullable=False, unique=True)

    # Linked Machine & optional Auxiliary Sub-Machine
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
    machine_name_no = Column(Unicode(450), nullable=True)

    # Stage 1: Raise Breakdown (Production Engineer)
    breakdown_date = Column(Date, nullable=False)
    raised_at = Column(DateTime, nullable=False, server_default=func.sysdatetime())
    problem_description = Column(UnicodeText, nullable=False)
    priority = Column(Unicode(20), nullable=False, server_default=text("N'Medium'"))
    complain_by = Column(Unicode(150), nullable=False)
    raised_by_user_id = Column(
        Integer,
        ForeignKey("dbo.users.user_id", ondelete="NO ACTION"),
        nullable=False,
        index=True,
    )
    attended_by = Column(Unicode(150), nullable=True)
    assigned_engineer_id = Column(
        Integer,
        ForeignKey("dbo.users.user_id", ondelete="NO ACTION"),
        nullable=True,
    )

    # Stage 2: Resolve / Repair Update (Maintenance Engineer)
    corrective_action = Column(UnicodeText, nullable=True)
    root_cause = Column(UnicodeText, nullable=True)
    preventiveAction = Column("preventiveAction", UnicodeText, nullable=True)
    maintenance_remarks = Column(UnicodeText, nullable=True)
    handover_at = Column(DateTime, nullable=True)
    machineStartTime = Column("machineStartTime", DateTime, nullable=True)
    resolved_at = Column(DateTime, nullable=True)
    resolved_by_user_id = Column(
        Integer,
        ForeignKey("dbo.users.user_id", ondelete="NO ACTION"),
        nullable=True,
    )
    maintenance_incharge_sig = Column(Unicode(150), nullable=True)

    # Downtime & 30-Minute Rule
    downtime_minutes = Column(Integer, nullable=True)
    category = Column(Unicode(20), nullable=False, server_default=text("N'Minor'"))
    requires_rca = Column(Boolean, nullable=False, server_default=text("0"))

    # Stage 3: Production Sign-Off & Closure
    production_incharge_sig = Column(Unicode(150), nullable=True)
    actual_repair_completion_time = Column(DateTime, nullable=True)
    closed_by_user_id = Column(
        Integer,
        ForeignKey("dbo.users.user_id", ondelete="NO ACTION"),
        nullable=True,
    )
    closed_at = Column(DateTime, nullable=True)
    admin_remarks = Column(UnicodeText, nullable=True)

    # Workflow Status & Audit Timestamps
    status = Column(
        Unicode(40),
        nullable=False,
        server_default=text("N'Pending Engineer Update'"),
    )
    created_at = Column(DateTime, nullable=False, server_default=func.sysdatetime())
    updated_at = Column(DateTime, nullable=False, server_default=func.sysdatetime())

    # Relationships
    machine = relationship("MachineList", foreign_keys=[machine_id])
    sub_machine = relationship("SubMachineList", foreign_keys=[sub_machine_id])
    raised_by_user = relationship("User", foreign_keys=[raised_by_user_id])
    assigned_engineer_user = relationship("User", foreign_keys=[assigned_engineer_id])
    resolved_by_user = relationship("User", foreign_keys=[resolved_by_user_id])
    closed_by_user = relationship("User", foreign_keys=[closed_by_user_id])
    spare_parts_used = relationship(
        "BreakdownSparePartUsed",
        back_populates="breakdown",
        cascade="all, delete-orphan",
        order_by="BreakdownSparePartUsed.usage_id",
    )
