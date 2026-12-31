from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    SmallInteger,
    Unicode,
    UnicodeText,
    func,
    text,
)
from sqlalchemy.orm import relationship

from app.core.database import Base


class MouldPMSchedule(Base):
    """Isolated Moulds PM schedule table (dbo.moulds_pm_schedules)."""

    __tablename__ = "moulds_pm_schedules"
    __table_args__ = (
        CheckConstraint(
            "frequency IN ('Daily', 'Quarterly', 'Yearly')",
            name="CHK_moulds_pm_schedules_frequency",
        ),
        CheckConstraint(
            "status IN ('OPEN', 'DRAFT', 'PENDING_ENGINEER_REVIEW', "
            "'PENDING_ADMIN_APPROVAL', 'REJECTED_BY_ENGINEER', "
            "'REJECTED_BY_ADMIN', 'CLOSED')",
            name="CHK_moulds_pm_schedules_status",
        ),
        {"schema": "dbo"},
    )

    schedule_id = Column(Integer, primary_key=True, autoincrement=True)
    pm_code = Column(Unicode(30), nullable=False, unique=True)
    mould_id = Column(
        Integer,
        ForeignKey("dbo.moulds.mould_id", ondelete="NO ACTION"),
        nullable=False,
    )
    frequency = Column(Unicode(20), nullable=False)
    scheduled_date = Column(Date, nullable=False)
    status = Column(Unicode(30), nullable=False, server_default=text("N'OPEN'"))
    created_by = Column(
        Integer,
        ForeignKey("dbo.users.user_id", ondelete="NO ACTION"),
        nullable=True,
    )
    is_active = Column(Boolean, nullable=False, server_default=text("1"))
    created_at = Column(DateTime, nullable=False, server_default=func.sysdatetime())
    updated_at = Column(DateTime, nullable=False, server_default=func.sysdatetime())

    mould = relationship("Mould", foreign_keys=[mould_id])
    creator = relationship("User", foreign_keys=[created_by])
    inspections = relationship(
        "MouldPMInspection",
        back_populates="schedule",
        order_by="MouldPMInspection.inspection_id.desc()",
    )


class MouldPMChecksheetTemplate(Base):
    """Isolated Moulds PM checkpoint templates (dbo.moulds_pm_checksheet_templates)."""

    __tablename__ = "moulds_pm_checksheet_templates"
    __table_args__ = (
        CheckConstraint(
            "frequency IN ('Daily', 'Quarterly', 'Yearly')",
            name="CHK_moulds_pm_templates_frequency",
        ),
        {"schema": "dbo"},
    )

    template_id = Column(Integer, primary_key=True, autoincrement=True)
    frequency = Column(Unicode(20), nullable=False)
    sr_no = Column(Integer, nullable=True)
    area = Column(Unicode(150), nullable=True)
    check_point = Column(Unicode(500), nullable=False)
    procedure_text = Column(Unicode(500), nullable=True)
    checking_method = Column(Unicode(250), nullable=True)
    specification = Column(Unicode(500), nullable=True)
    reaction_plan = Column(Unicode(500), nullable=True)
    input_type = Column(Unicode(20), nullable=False, server_default=text("N'OK_NG'"))
    is_active = Column(Boolean, nullable=False, server_default=text("1"))


class MouldPMInspection(Base):
    """Isolated Moulds PM inspection / checksheet execution table (dbo.moulds_pm_inspections)."""

    __tablename__ = "moulds_pm_inspections"
    __table_args__ = (
        CheckConstraint(
            "frequency IN ('Daily', 'Quarterly', 'Yearly')",
            name="CHK_moulds_pm_inspections_frequency",
        ),
        CheckConstraint(
            "status IN ('OPEN', 'DRAFT', 'PENDING_ENGINEER_REVIEW', "
            "'PENDING_ADMIN_APPROVAL', 'REJECTED_BY_ENGINEER', "
            "'REJECTED_BY_ADMIN', 'CLOSED')",
            name="CHK_moulds_pm_inspections_status",
        ),
        {"schema": "dbo"},
    )

    inspection_id = Column(Integer, primary_key=True, autoincrement=True)
    schedule_id = Column(
        Integer,
        ForeignKey("dbo.moulds_pm_schedules.schedule_id", ondelete="NO ACTION"),
        nullable=False,
    )
    mould_id = Column(
        Integer,
        ForeignKey("dbo.moulds.mould_id", ondelete="NO ACTION"),
        nullable=False,
    )
    frequency = Column(Unicode(20), nullable=False)
    period_key = Column(Unicode(20), nullable=True)
    status = Column(Unicode(30), nullable=False, server_default=text("N'DRAFT'"))
    inspection_date = Column(Date, nullable=True)
    start_time = Column(Unicode(20), nullable=True)
    end_time = Column(Unicode(20), nullable=True)
    observations = Column(UnicodeText, nullable=True)
    rejection_remarks = Column(UnicodeText, nullable=True)

    performed_by = Column(
        Integer,
        ForeignKey("dbo.users.user_id", ondelete="NO ACTION"),
        nullable=True,
    )
    verified_by = Column(
        Integer,
        ForeignKey("dbo.users.user_id", ondelete="NO ACTION"),
        nullable=True,
    )
    approved_by = Column(
        Integer,
        ForeignKey("dbo.users.user_id", ondelete="NO ACTION"),
        nullable=True,
    )
    submitted_at = Column(DateTime, nullable=True)
    verified_at = Column(DateTime, nullable=True)
    approved_at = Column(DateTime, nullable=True)
    is_active = Column(Boolean, nullable=False, server_default=text("1"))
    created_at = Column(DateTime, nullable=False, server_default=func.sysdatetime())
    updated_at = Column(DateTime, nullable=False, server_default=func.sysdatetime())

    schedule = relationship("MouldPMSchedule", back_populates="inspections")
    mould = relationship("Mould", foreign_keys=[mould_id])
    performer = relationship("User", foreign_keys=[performed_by])
    verifier = relationship("User", foreign_keys=[verified_by])
    approver = relationship("User", foreign_keys=[approved_by])

    responses = relationship(
        "MouldPMResponse",
        back_populates="inspection",
        cascade="all, delete-orphan",
        order_by="MouldPMResponse.response_id",
    )
    spare_parts = relationship(
        "MouldPMSparePart",
        back_populates="inspection",
        cascade="all, delete-orphan",
        order_by="MouldPMSparePart.pm_spare_id",
    )


class MouldPMResponse(Base):
    """Per-checkpoint (and optional day_number 1..31) responses (dbo.moulds_pm_responses)."""

    __tablename__ = "moulds_pm_responses"
    __table_args__ = (
        CheckConstraint(
            "day_number IS NULL OR (day_number >= 1 AND day_number <= 31)",
            name="CHK_moulds_pm_responses_day",
        ),
        {"schema": "dbo"},
    )

    response_id = Column(Integer, primary_key=True, autoincrement=True)
    inspection_id = Column(
        Integer,
        ForeignKey("dbo.moulds_pm_inspections.inspection_id", ondelete="CASCADE"),
        nullable=False,
    )
    template_id = Column(
        Integer,
        ForeignKey(
            "dbo.moulds_pm_checksheet_templates.template_id",
            ondelete="NO ACTION",
        ),
        nullable=True,
    )
    day_number = Column(SmallInteger, nullable=True)
    observation = Column(Unicode(500), nullable=True)
    judge = Column(Unicode(20), nullable=True)
    action_taken = Column(Unicode(500), nullable=True)
    decision = Column(Unicode(20), nullable=True)

    inspection = relationship("MouldPMInspection", back_populates="responses")
    template = relationship("MouldPMChecksheetTemplate", foreign_keys=[template_id])


class MouldPMSparePart(Base):
    """Mould spare parts consumed during a PM inspection (dbo.moulds_pm_spare_parts)."""

    __tablename__ = "moulds_pm_spare_parts"
    __table_args__ = (
        CheckConstraint(
            "quantity_used > 0",
            name="CHK_moulds_pm_spare_parts_qty",
        ),
        CheckConstraint(
            "day_number IS NULL OR (day_number >= 1 AND day_number <= 31)",
            name="CHK_moulds_pm_spare_parts_day",
        ),
        {"schema": "dbo"},
    )

    pm_spare_id = Column(Integer, primary_key=True, autoincrement=True)
    inspection_id = Column(
        Integer,
        ForeignKey("dbo.moulds_pm_inspections.inspection_id", ondelete="CASCADE"),
        nullable=False,
    )
    part_id = Column(
        Integer,
        ForeignKey("dbo.moulds_spare_parts.PartId", ondelete="NO ACTION"),
        nullable=False,
    )
    quantity_used = Column(Numeric(10, 2), nullable=False)
    day_number = Column(SmallInteger, nullable=True)

    inspection = relationship("MouldPMInspection", back_populates="spare_parts")
    spare_part = relationship("MouldSparePart", foreign_keys=[part_id])
