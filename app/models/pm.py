from sqlalchemy import (
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Unicode,
    UnicodeText,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import relationship

from app.core.database import Base


class PMCheckSheet(Base):
    """STD/MNT/F06 — Preventive Maintenance Check List Header, Readings & 3-Stage Workflow."""

    __tablename__ = "PMCheckSheets"
    __table_args__ = (
        CheckConstraint(
            "frequency IN ('M', 'Q', 'H', 'Y')",
            name="CHK_PMCheckSheets_frequency",
        ),
        CheckConstraint(
            "month_code IS NULL OR month_code IN ('JAN', 'FEB', 'MAR', 'APR', 'MAY', 'JUN', 'JUL', 'AUG', 'SEP', 'OCT', 'NOV', 'DEC')",
            name="CHK_PMCheckSheets_month_code",
        ),
        CheckConstraint(
            "status IN ('OPEN', 'DRAFT', 'IN_PROGRESS', 'PENDING_ENGINEER_REVIEW', 'PENDING_ADMIN_APPROVAL', 'REJECTED', 'CLOSED')",
            name="CHK_PMCheckSheets_status",
        ),
        {"schema": "dbo"},
    )

    pm_id = Column(Integer, primary_key=True, autoincrement=True)
    pm_code = Column(Unicode(30), nullable=False, unique=True)
    doc_no = Column(Unicode(50), nullable=False, server_default=text("N'STD/MNT/F06'"))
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
    model = Column(Unicode(200), nullable=True)
    date_of_insp = Column(Date, nullable=False, index=True)
    inspected_by = Column(Unicode(150), nullable=True)
    start_time = Column(Unicode(20), nullable=True)
    end_time = Column(Unicode(20), nullable=True)
    frequency = Column(Unicode(20), nullable=False, server_default=text("N'Q'"))
    month_code = Column(Unicode(10), nullable=True)
    other_abnormalities = Column(UnicodeText, nullable=True)

    # Nozzle Centering Readings (CP 22)
    nozzle_top = Column(Unicode(50), nullable=True)
    nozzle_bottom = Column(Unicode(50), nullable=True)
    nozzle_opr = Column(Unicode(50), nullable=True)
    nozzle_nopr = Column(Unicode(50), nullable=True)

    # M/C Leveling Readings (CP 31)
    level_rear = Column(Unicode(50), nullable=True)
    level_front = Column(Unicode(50), nullable=True)
    level_left = Column(Unicode(50), nullable=True)
    level_right = Column(Unicode(50), nullable=True)

    # Voltage / Earthing Readings
    volt_rs = Column(Unicode(100), nullable=True)
    volt_st = Column(Unicode(100), nullable=True)
    volt_rt = Column(Unicode(100), nullable=True)
    volt_re = Column(Unicode(100), nullable=True)
    volt_se = Column(Unicode(100), nullable=True)
    volt_te = Column(Unicode(100), nullable=True)
    volt_ne = Column(Unicode(100), nullable=True)

    # Core MTC Readings
    core_mtc_h1 = Column(Unicode(100), nullable=True)
    core_mtc_h2 = Column(Unicode(100), nullable=True)
    core_mtc_h3 = Column(Unicode(100), nullable=True)
    core_mtc_avg = Column(Unicode(100), nullable=True)

    # Cavity MTC Readings
    cavity_mtc_h1 = Column(Unicode(100), nullable=True)
    cavity_mtc_h2 = Column(Unicode(100), nullable=True)
    cavity_mtc_h3 = Column(Unicode(100), nullable=True)
    cavity_mtc_avg = Column(Unicode(100), nullable=True)

    checked_by = Column(Unicode(150), nullable=True)
    verified_by = Column(Unicode(150), nullable=True)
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

    items = relationship(
        "PMCheckItem",
        back_populates="checksheet",
        cascade="all, delete-orphan",
        order_by="PMCheckItem.pm_item_id",
    )


class PMCheckItem(Base):
    """STD/MNT/F06 — Area-wise Checklist Rows (52+ Items: 1.1 and 1..51)."""

    __tablename__ = "PMCheckItems"
    __table_args__ = (
        UniqueConstraint("pm_id", "s_no", name="UQ_PMCheckItems_pm_sno"),
        CheckConstraint("frequency IN ('M', 'Q', 'H', 'Y')", name="CHK_PMCheckItems_frequency"),
        CheckConstraint(
            "judgement IS NULL OR judgement IN ('OK', 'NOT_OK')",
            name="CHK_PMCheckItems_judgement",
        ),
        CheckConstraint(
            "decision IS NULL OR decision IN ('OK', 'NOT_OK')",
            name="CHK_PMCheckItems_decision",
        ),
        {"schema": "dbo"},
    )

    pm_item_id = Column(Integer, primary_key=True, autoincrement=True)
    pm_id = Column(
        Integer,
        ForeignKey("dbo.PMCheckSheets.pm_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    s_no = Column(Unicode(20), nullable=False)
    area = Column(Unicode(50), nullable=False)
    check_point = Column(Unicode(500), nullable=False)
    procedure_text = Column(UnicodeText, nullable=True)
    checking_method = Column(Unicode(200), nullable=True)
    specification = Column(UnicodeText, nullable=True)
    frequency = Column(Unicode(20), nullable=False, server_default=text("N'Q'"))
    observation_before_pm = Column(UnicodeText, nullable=True)
    judgement = Column(Unicode(20), nullable=True)
    action_taken_after_pm = Column(UnicodeText, nullable=True)
    decision = Column(Unicode(20), nullable=True)
    created_at = Column(DateTime, nullable=False, server_default=func.sysdatetime())
    updated_at = Column(DateTime, nullable=False, server_default=func.sysdatetime())

    checksheet = relationship("PMCheckSheet", back_populates="items")


class DailyPMCheckSheet(Base):
    """STD/MNT/F04 — Daily / Weekly / Monthly PM Check Sheet (simplified JSON grid + 3-stage workflow)."""

    __tablename__ = "DailyPMCheckSheets"
    __table_args__ = (
        CheckConstraint(
            "frequency IN ('Daily', 'Weekly', 'Monthly')",
            name="CHK_DailyPMCheckSheets_frequency",
        ),
        CheckConstraint(
            "status IN ('OPEN', 'DRAFT', 'IN_PROGRESS', 'PENDING_ENGINEER_REVIEW', 'PENDING_ADMIN_APPROVAL', 'REJECTED', 'CLOSED')",
            name="CHK_DailyPMCheckSheets_status",
        ),
        {"schema": "dbo"},
    )

    daily_pm_id = Column(Integer, primary_key=True, autoincrement=True)
    pm_code = Column(Unicode(30), nullable=False, unique=True)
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

    # Simplified JSON storage for Days 1..31 grid and bottom observation rows
    entries_data = Column(UnicodeText, nullable=True)
    observations_data = Column(UnicodeText, nullable=True)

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

    # Stage 2: Maintenance Engineer Review / Reject
    reviewed_by_user_id = Column(
        Integer,
        ForeignKey("dbo.users.user_id", ondelete="NO ACTION"),
        nullable=True,
    )
    reviewed_at = Column(DateTime, nullable=True)
    engineer_remarks = Column(UnicodeText, nullable=True)

    # Stage 3: Admin Final Approval / Close / Reject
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


class AuxiliaryPMCheckSheet(Base):
    """Auxiliary Equipment PM Check Sheet (MTC / HOPPER_DRYER / VACUUM_LOADER) with 3-stage workflow."""

    __tablename__ = "AuxiliaryPMCheckSheets"
    __table_args__ = (
        CheckConstraint(
            "auxiliary_type IN ('MTC', 'HOPPER_DRYER', 'VACUUM_LOADER')",
            name="CHK_AuxiliaryPMCheckSheets_type",
        ),
        CheckConstraint(
            "frequency IN ('Daily', 'Weekly', 'Monthly')",
            name="CHK_AuxiliaryPMCheckSheets_frequency",
        ),
        CheckConstraint(
            "status IN ('OPEN', 'DRAFT', 'IN_PROGRESS', 'PENDING_ENGINEER_REVIEW', 'PENDING_ADMIN_APPROVAL', 'REJECTED', 'CLOSED')",
            name="CHK_AuxiliaryPMCheckSheets_status",
        ),
        {"schema": "dbo"},
    )

    aux_pm_id = Column(Integer, primary_key=True, autoincrement=True)
    aux_pm_code = Column(Unicode(30), nullable=False, unique=True)
    auxiliary_type = Column(Unicode(50), nullable=False, index=True)
    equipment_name = Column(Unicode(150), nullable=False)
    doc_no = Column(Unicode(50), nullable=False)
    rev_no = Column(Unicode(20), nullable=False, server_default=text("N'01'"))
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
    performed_by_initials = Column(UnicodeText, nullable=True)
    verified_by_initials = Column(UnicodeText, nullable=True)
    revisions_data = Column(UnicodeText, nullable=True)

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

    # Stage 2: Maintenance Engineer Review / Reject
    reviewed_by_user_id = Column(
        Integer,
        ForeignKey("dbo.users.user_id", ondelete="NO ACTION"),
        nullable=True,
    )
    reviewed_at = Column(DateTime, nullable=True)
    engineer_remarks = Column(UnicodeText, nullable=True)

    # Stage 3: Admin Final Approval / Close / Reject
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

    checkpoints = relationship(
        "AuxiliaryPMCheckPoint",
        back_populates="checksheet",
        cascade="all, delete-orphan",
        order_by="AuxiliaryPMCheckPoint.s_no",
    )
    observations = relationship(
        "AuxiliaryPMObservation",
        back_populates="checksheet",
        cascade="all, delete-orphan",
        order_by="AuxiliaryPMObservation.row_no",
    )


class AuxiliaryPMCheckPoint(Base):
    """Child checkpoint rows (13 for MTC/HOPPER_DRYER, 14 for VACUUM_LOADER) + per-row days_data JSON."""

    __tablename__ = "AuxiliaryPMCheckPoints"
    __table_args__ = ({"schema": "dbo"},)

    checkpoint_id = Column(Integer, primary_key=True, autoincrement=True)
    aux_pm_id = Column(
        Integer,
        ForeignKey("dbo.AuxiliaryPMCheckSheets.aux_pm_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    s_no = Column(Integer, nullable=False)
    check_point = Column(Unicode(500), nullable=False)
    frequency = Column(Unicode(20), nullable=False)
    where_to_check = Column(Unicode(500), nullable=True)
    how_to_check = Column(Unicode(300), nullable=True)
    reaction_plan = Column(Unicode(500), nullable=True)
    days_data = Column(UnicodeText, nullable=True)
    created_at = Column(DateTime, nullable=False, server_default=func.sysdatetime())
    updated_at = Column(DateTime, nullable=False, server_default=func.sysdatetime())

    checksheet = relationship("AuxiliaryPMCheckSheet", back_populates="checkpoints")


class AuxiliaryPMObservation(Base):
    """Child rows for bottom Observation & actions table (rows 1..10) on Auxiliary PM Check Sheets."""

    __tablename__ = "AuxiliaryPMObservations"
    __table_args__ = ({"schema": "dbo"},)

    obs_id = Column(Integer, primary_key=True, autoincrement=True)
    aux_pm_id = Column(
        Integer,
        ForeignKey("dbo.AuxiliaryPMCheckSheets.aux_pm_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    row_no = Column(Integer, nullable=False)
    obs_date = Column(Date, nullable=True)
    cp_no = Column(Unicode(50), nullable=True)
    observation_and_actions = Column(UnicodeText, nullable=True)
    created_at = Column(DateTime, nullable=False, server_default=func.sysdatetime())
    updated_at = Column(DateTime, nullable=False, server_default=func.sysdatetime())

    checksheet = relationship("AuxiliaryPMCheckSheet", back_populates="observations")
