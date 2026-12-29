from sqlalchemy import (
    Boolean,
    CheckConstraint,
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


class MouldBreakdown(Base):
    __tablename__ = "moulds_breakdowns"
    __table_args__ = (
        CheckConstraint(
            "priority IN ('Critical', 'High', 'Medium', 'Low')",
            name="CHK_moulds_breakdowns_priority",
        ),
        CheckConstraint(
            "category IN ('Minor', 'Major')",
            name="CHK_moulds_breakdowns_category",
        ),
        CheckConstraint(
            "status IN ('Pending Engineer Update', 'Pending Prod Eng Sign-off', 'Resolved', 'Pending RCA', 'Pending Admin Approval', 'Closed')",
            name="CHK_moulds_breakdowns_status",
        ),
        CheckConstraint(
            "downtime_minutes IS NULL OR downtime_minutes >= 0",
            name="CHK_moulds_breakdowns_downtime",
        ),
        {"schema": "dbo"},
    )

    mould_breakdown_id = Column(Integer, primary_key=True, autoincrement=True)
    breakdown_code = Column(Unicode(30), nullable=False, unique=True)

    # Linked Mould & optional Press/Machine reference
    mould_id = Column(
        Integer,
        ForeignKey("dbo.moulds.mould_id", ondelete="NO ACTION"),
        nullable=False,
        index=True,
    )
    machine_id = Column(
        Integer,
        ForeignKey("dbo.MachineList.MachineId", ondelete="SET NULL"),
        nullable=True,
    )
    machine_name_no = Column(Unicode(450), nullable=True)

    # Stage 1: Report Breakdown
    breakdown_date = Column(Date, nullable=False)
    shift = Column(Unicode(30), nullable=True)
    raised_at = Column(DateTime, nullable=False, server_default=func.sysdatetime())
    problem_description = Column(UnicodeText, nullable=False)
    priority = Column(Unicode(20), nullable=False, server_default=text("N'Medium'"))
    complain_by = Column(Unicode(150), nullable=False)
    raised_by_user_id = Column(
        Integer,
        ForeignKey("dbo.users.user_id", ondelete="NO ACTION"),
        nullable=False,
    )
    attended_by = Column(Unicode(150), nullable=True)
    assigned_engineer_id = Column(
        Integer,
        ForeignKey("dbo.users.user_id", ondelete="NO ACTION"),
        nullable=True,
    )

    # Stage 2: Resolve / Repair Update
    corrective_action = Column(UnicodeText, nullable=True)
    root_cause = Column(UnicodeText, nullable=True)
    preventive_action = Column(UnicodeText, nullable=True)
    maintenance_remarks = Column(UnicodeText, nullable=True)
    handover_at = Column(DateTime, nullable=True)
    mould_start_time = Column(DateTime, nullable=True)
    resolved_at = Column(DateTime, nullable=True)
    resolved_by_user_id = Column(
        Integer,
        ForeignKey("dbo.users.user_id", ondelete="NO ACTION"),
        nullable=True,
    )
    maintenance_incharge_sig = Column(Unicode(150), nullable=True)

    # Downtime & 45-Minute Moulds Closure / RCA Rule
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

    # Workflow Status, Soft-Delete & Audit Columns
    status = Column(
        Unicode(40),
        nullable=False,
        server_default=text("N'Pending Engineer Update'"),
    )
    is_active = Column(Boolean, nullable=False, server_default=text("1"))
    created_by = Column(
        Integer,
        ForeignKey("dbo.users.user_id", ondelete="NO ACTION"),
        nullable=True,
    )
    updated_by = Column(
        Integer,
        ForeignKey("dbo.users.user_id", ondelete="NO ACTION"),
        nullable=True,
    )
    created_at = Column(DateTime, nullable=False, server_default=func.sysdatetime())
    updated_at = Column(
        DateTime,
        nullable=False,
        server_default=func.sysdatetime(),
        onupdate=func.sysdatetime(),
    )

    # Relationships
    mould = relationship("Mould", foreign_keys=[mould_id])
    raised_by_user = relationship("User", foreign_keys=[raised_by_user_id])
    assigned_engineer_user = relationship("User", foreign_keys=[assigned_engineer_id])
    resolved_by_user = relationship("User", foreign_keys=[resolved_by_user_id])
    closed_by_user = relationship("User", foreign_keys=[closed_by_user_id])
    spare_parts_used = relationship(
        "MouldBreakdownSparePart",
        back_populates="breakdown",
        cascade="all, delete-orphan",
        order_by="MouldBreakdownSparePart.usage_id",
    )


class MouldBreakdownSparePart(Base):
    __tablename__ = "moulds_breakdown_spare_parts"
    __table_args__ = (
        CheckConstraint("quantity_used > 0", name="CHK_moulds_breakdown_spare_parts_qty"),
        {"schema": "dbo"},
    )

    usage_id = Column(Integer, primary_key=True, autoincrement=True)
    mould_breakdown_id = Column(
        Integer,
        ForeignKey("dbo.moulds_breakdowns.mould_breakdown_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    PartId = Column(
        Integer,
        ForeignKey("dbo.moulds_spare_parts.PartId", ondelete="NO ACTION"),
        nullable=False,
        index=True,
    )
    quantity_used = Column(Integer, nullable=False)
    used_by_user_id = Column(
        Integer,
        ForeignKey("dbo.users.user_id", ondelete="NO ACTION"),
        nullable=True,
    )
    created_at = Column(DateTime, nullable=False, server_default=func.sysdatetime())

    breakdown = relationship("MouldBreakdown", back_populates="spare_parts_used")
    spare_part = relationship("MouldSparePart", foreign_keys=[PartId])
    used_by_user = relationship("User", foreign_keys=[used_by_user_id])
