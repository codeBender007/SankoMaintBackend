from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    SmallInteger,
    Unicode,
    UnicodeText,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import relationship

from app.core.database import Base


class InspectionCheckSheet(Base):
    """STD/MNT/F04 — Monthly Daily Check Sheet Header & 3-Stage Workflow."""

    __tablename__ = "InspectionCheckSheets"
    __table_args__ = (
        CheckConstraint(
            "frequency IN ('Daily', 'Weekly', 'Monthly')",
            name="CHK_InspectionCheckSheets_frequency",
        ),
        CheckConstraint(
            "status IN ('OPEN', 'DRAFT', 'IN_PROGRESS', 'PENDING_ENGINEER_REVIEW', 'PENDING_ADMIN_APPROVAL', 'REJECTED', 'CLOSED')",
            name="CHK_InspectionCheckSheets_status",
        ),
        {"schema": "dbo"},
    )

    inspection_id = Column(Integer, primary_key=True, autoincrement=True)
    inspection_code = Column(Unicode(30), nullable=False, unique=True)
    doc_no = Column(Unicode(50), nullable=False, server_default=text("N'STD/MNT/F04'"))
    rev_no = Column(Unicode(20), nullable=False, server_default=text("N'00'"))
    rev_date = Column(Date, nullable=True)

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
    month_year = Column(Unicode(7), nullable=False, index=True)
    frequency = Column(Unicode(20), nullable=False, server_default=text("N'Daily'"))

    prepared_by = Column(Unicode(150), nullable=True)
    approved_by = Column(Unicode(150), nullable=True)
    assigned_technician_id = Column(
        Integer,
        ForeignKey("dbo.users.user_id", ondelete="NO ACTION"),
        nullable=True,
    )
    assigned_engineer_id = Column(
        Integer,
        ForeignKey("dbo.users.user_id", ondelete="NO ACTION"),
        nullable=True,
    )

    # 3-Stage Workflow Status
    status = Column(
        Unicode(40),
        nullable=False,
        server_default=text("N'OPEN'"),
        index=True,
    )
    created_by_user_id = Column(
        Integer,
        ForeignKey("dbo.users.user_id", ondelete="NO ACTION"),
        nullable=False,
    )

    # Stage 1: Technician Fill & Submit
    submitted_by_user_id = Column(
        Integer,
        ForeignKey("dbo.users.user_id", ondelete="NO ACTION"),
        nullable=True,
    )
    submitted_at = Column(DateTime, nullable=True)
    technician_remarks = Column(UnicodeText, nullable=True)

    # Stage 2: Maintenance Engineer Review & Submit to Admin
    reviewed_by_user_id = Column(
        Integer,
        ForeignKey("dbo.users.user_id", ondelete="NO ACTION"),
        nullable=True,
    )
    reviewed_at = Column(DateTime, nullable=True)
    engineer_remarks = Column(UnicodeText, nullable=True)

    # Stage 3: Admin Final Approval & Closure
    approved_by_user_id = Column(
        Integer,
        ForeignKey("dbo.users.user_id", ondelete="NO ACTION"),
        nullable=True,
    )
    approved_at = Column(DateTime, nullable=True)
    closed_by_user_id = Column(
        Integer,
        ForeignKey("dbo.users.user_id", ondelete="NO ACTION"),
        nullable=True,
    )
    closed_at = Column(DateTime, nullable=True)
    admin_remarks = Column(UnicodeText, nullable=True)

    created_at = Column(DateTime, nullable=False, server_default=func.sysdatetime())
    updated_at = Column(DateTime, nullable=False, server_default=func.sysdatetime())

    # Relationships
    machine = relationship("MachineList", foreign_keys=[machine_id])
    sub_machine = relationship("SubMachineList", foreign_keys=[sub_machine_id])
    created_by_user = relationship("User", foreign_keys=[created_by_user_id])
    assigned_technician_user = relationship("User", foreign_keys=[assigned_technician_id])
    assigned_engineer_user = relationship("User", foreign_keys=[assigned_engineer_id])
    submitted_by_user = relationship("User", foreign_keys=[submitted_by_user_id])
    reviewed_by_user = relationship("User", foreign_keys=[reviewed_by_user_id])
    approved_by_user = relationship("User", foreign_keys=[approved_by_user_id])
    closed_by_user = relationship("User", foreign_keys=[closed_by_user_id])

    daily_entries = relationship(
        "InspectionDailyEntry",
        back_populates="checksheet",
        cascade="all, delete-orphan",
        order_by="(InspectionDailyEntry.checkpoint_id, InspectionDailyEntry.day_of_month)",
    )
    observations = relationship(
        "InspectionObservation",
        back_populates="checksheet",
        cascade="all, delete-orphan",
        order_by="InspectionObservation.obs_id",
    )


class InspectionCheckPoint(Base):
    """STD/MNT/F04 — Master Checkpoints Template (S.No 1..27+)."""

    __tablename__ = "InspectionCheckPoints"
    __table_args__ = (
        CheckConstraint(
            "frequency IN ('Daily', 'Weekly', 'Monthly')",
            name="CHK_InspectionCheckPoints_frequency",
        ),
        {"schema": "dbo"},
    )

    checkpoint_id = Column(Integer, primary_key=True, autoincrement=True)
    s_no = Column(Integer, nullable=False, unique=True)
    check_point = Column(Unicode(500), nullable=False)
    where_to_check_spec = Column(Unicode(500), nullable=True)
    how_to_check = Column(Unicode(300), nullable=True)
    reaction_plan = Column(Unicode(500), nullable=True)
    frequency = Column(Unicode(20), nullable=False, server_default=text("N'Daily'"))
    is_active = Column(Boolean, nullable=False, server_default=text("1"))
    created_at = Column(DateTime, nullable=False, server_default=func.sysdatetime())


class InspectionDailyEntry(Base):
    """STD/MNT/F04 — Days 1..31 Grid Cell Entries."""

    __tablename__ = "InspectionDailyEntries"
    __table_args__ = (
        UniqueConstraint(
            "inspection_id",
            "checkpoint_id",
            "day_of_month",
            name="UQ_IDE_sheet_cp_day",
        ),
        CheckConstraint(
            "day_of_month >= 1 AND day_of_month <= 31",
            name="CHK_IDE_day_of_month",
        ),
        CheckConstraint(
            "status IN ('OK', 'NOT_OK', 'NOT_CHECKED')",
            name="CHK_IDE_status",
        ),
        {"schema": "dbo"},
    )

    entry_id = Column(Integer, primary_key=True, autoincrement=True)
    inspection_id = Column(
        Integer,
        ForeignKey("dbo.InspectionCheckSheets.inspection_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    checkpoint_id = Column(
        Integer,
        ForeignKey("dbo.InspectionCheckPoints.checkpoint_id", ondelete="NO ACTION"),
        nullable=False,
    )
    day_of_month = Column(SmallInteger, nullable=False)
    value_text = Column(Unicode(100), nullable=True)
    status = Column(Unicode(20), nullable=False, server_default=text("N'NOT_CHECKED'"))
    performed_by_initial = Column(Unicode(30), nullable=True)
    verified_by_initial = Column(Unicode(30), nullable=True)
    created_at = Column(DateTime, nullable=False, server_default=func.sysdatetime())
    updated_at = Column(DateTime, nullable=False, server_default=func.sysdatetime())

    checksheet = relationship("InspectionCheckSheet", back_populates="daily_entries")
    checkpoint = relationship("InspectionCheckPoint", foreign_keys=[checkpoint_id])


class InspectionObservation(Base):
    """STD/MNT/F04 — Bottom Observation & Actions Table."""

    __tablename__ = "InspectionObservations"
    __table_args__ = {"schema": "dbo"}

    obs_id = Column(Integer, primary_key=True, autoincrement=True)
    inspection_id = Column(
        Integer,
        ForeignKey("dbo.InspectionCheckSheets.inspection_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    obs_date = Column(Date, nullable=True)
    cp_no = Column(Unicode(30), nullable=True)
    observation_and_action = Column(UnicodeText, nullable=False)
    created_at = Column(DateTime, nullable=False, server_default=func.sysdatetime())

    checksheet = relationship("InspectionCheckSheet", back_populates="observations")
