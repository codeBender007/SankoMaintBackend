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


class MachineRCA(Base):
    __tablename__ = "MachineRCA"
    __table_args__ = (
        CheckConstraint(
            "found_at IN ('INCOMING', 'INPROCESS', 'FINAL', 'CUSTOMER', 'OTHERS')",
            name="CHK_MachineRCA_found_at",
        ),
        CheckConstraint(
            "status IN ('DRAFT', 'PENDING_REVIEW', 'OPEN', 'REJECTED', 'CLOSED')",
            name="CHK_MachineRCA_status",
        ),
        {"schema": "dbo"},
    )

    rca_id = Column(Integer, primary_key=True, autoincrement=True)
    rca_code = Column(Unicode(30), nullable=False, unique=True)
    breakdown_id = Column(
        Integer,
        ForeignKey("dbo.MachineBreakdowns.breakdown_id", ondelete="NO ACTION"),
        nullable=False,
        unique=True,
    )

    # Document Header Metadata (STD/QA/F13)
    doc_no = Column(Unicode(50), nullable=False, server_default=text("N'STD/QA/F13'"))
    rev_no = Column(Unicode(20), nullable=False, server_default=text("N'01'"))
    rev_date = Column(Date, nullable=True)

    # Problem Details
    problem_description = Column(UnicodeText, nullable=False)
    date_of_occurrence = Column(Date, nullable=False)
    found_at = Column(Unicode(30), nullable=False)
    found_at_other = Column(Unicode(200), nullable=True)
    team_members = Column(UnicodeText, nullable=True)

    # Cloudinary Problem Sketch / Photo
    problem_image_url = Column(Unicode(1000), nullable=True)
    problem_image_public_id = Column(Unicode(300), nullable=True)

    # Effectiveness Check & Horizontal Deployment
    effectiveness_month_1 = Column(UnicodeText, nullable=True)
    effectiveness_month_2 = Column(UnicodeText, nullable=True)
    effectiveness_month_3 = Column(UnicodeText, nullable=True)
    horizontal_deployment = Column(UnicodeText, nullable=True)

    # Workflow Status & Sign-offs
    status = Column(
        Unicode(30),
        nullable=False,
        server_default=text("N'PENDING_REVIEW'"),
    )
    prepared_by_user_id = Column(
        Integer,
        ForeignKey("dbo.users.user_id", ondelete="NO ACTION"),
        nullable=False,
    )
    prepared_by_name = Column(Unicode(150), nullable=True)
    prepared_at = Column(DateTime, nullable=False, server_default=func.sysdatetime())

    verified_by_user_id = Column(
        Integer,
        ForeignKey("dbo.users.user_id", ondelete="NO ACTION"),
        nullable=True,
    )
    verified_by_name = Column(Unicode(150), nullable=True)
    verified_at = Column(DateTime, nullable=True)

    approved_by_user_id = Column(
        Integer,
        ForeignKey("dbo.users.user_id", ondelete="NO ACTION"),
        nullable=True,
    )
    approved_by_name = Column(Unicode(150), nullable=True)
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

    # Parent & User Relationships
    breakdown = relationship("MachineBreakdown", foreign_keys=[breakdown_id])
    prepared_by_user = relationship("User", foreign_keys=[prepared_by_user_id])
    verified_by_user = relationship("User", foreign_keys=[verified_by_user_id])
    approved_by_user = relationship("User", foreign_keys=[approved_by_user_id])
    closed_by_user = relationship("User", foreign_keys=[closed_by_user_id])

    # 5 Child Section Relationships
    immediate_actions = relationship(
        "MachineRCAImmediateAction",
        back_populates="rca",
        cascade="all, delete-orphan",
        order_by="MachineRCAImmediateAction.s_no",
    )
    why_analysis = relationship(
        "MachineRCAWhyAnalysis",
        back_populates="rca",
        cascade="all, delete-orphan",
        order_by="(MachineRCAWhyAnalysis.analysis_type, MachineRCAWhyAnalysis.why_level)",
    )
    capa_actions = relationship(
        "MachineRCACapaAction",
        back_populates="rca",
        cascade="all, delete-orphan",
        order_by="MachineRCACapaAction.s_no",
    )
    document_checks = relationship(
        "MachineRCADocumentCheck",
        back_populates="rca",
        cascade="all, delete-orphan",
        order_by="MachineRCADocumentCheck.doc_check_id",
    )
    revisions = relationship(
        "MachineRCARevision",
        back_populates="rca",
        cascade="all, delete-orphan",
        order_by="MachineRCARevision.revision_id",
    )


class MachineRCAImmediateAction(Base):
    __tablename__ = "MachineRCA_ImmediateActions"
    __table_args__ = {"schema": "dbo"}

    action_id = Column(Integer, primary_key=True, autoincrement=True)
    rca_id = Column(
        Integer,
        ForeignKey("dbo.MachineRCA.rca_id", ondelete="CASCADE"),
        nullable=False,
    )
    s_no = Column(Integer, nullable=False)
    immediate_action = Column(UnicodeText, nullable=False)
    responsibility = Column(Unicode(150), nullable=True)
    action_date = Column(Date, nullable=True)
    created_at = Column(DateTime, nullable=False, server_default=func.sysdatetime())

    rca = relationship("MachineRCA", back_populates="immediate_actions")


class MachineRCAWhyAnalysis(Base):
    __tablename__ = "MachineRCA_WhyAnalysis"
    __table_args__ = (
        CheckConstraint(
            "analysis_type IN ('OCCURRENCE', 'OUTFLOW')",
            name="CHK_RCA_Why_type",
        ),
        CheckConstraint(
            "why_level >= 1 AND why_level <= 5",
            name="CHK_RCA_Why_level",
        ),
        UniqueConstraint("rca_id", "analysis_type", "why_level", name="UQ_RCA_Why_level"),
        {"schema": "dbo"},
    )

    why_id = Column(Integer, primary_key=True, autoincrement=True)
    rca_id = Column(
        Integer,
        ForeignKey("dbo.MachineRCA.rca_id", ondelete="CASCADE"),
        nullable=False,
    )
    analysis_type = Column(Unicode(20), nullable=False)
    why_level = Column(Integer, nullable=False)
    reason_text = Column(UnicodeText, nullable=True)

    rca = relationship("MachineRCA", back_populates="why_analysis")


class MachineRCACapaAction(Base):
    __tablename__ = "MachineRCA_CapaActions"
    __table_args__ = {"schema": "dbo"}

    capa_id = Column(Integer, primary_key=True, autoincrement=True)
    rca_id = Column(
        Integer,
        ForeignKey("dbo.MachineRCA.rca_id", ondelete="CASCADE"),
        nullable=False,
    )
    s_no = Column(Integer, nullable=False)
    capa_description = Column(UnicodeText, nullable=False)
    responsibility = Column(Unicode(150), nullable=True)
    target_date = Column(Date, nullable=True)
    created_at = Column(DateTime, nullable=False, server_default=func.sysdatetime())

    rca = relationship("MachineRCA", back_populates="capa_actions")


class MachineRCADocumentCheck(Base):
    __tablename__ = "MachineRCA_DocumentChecks"
    __table_args__ = (
        CheckConstraint(
            "status IN ('OPEN', 'CLOSED', 'NA')",
            name="CHK_RCA_Doc_status",
        ),
        {"schema": "dbo"},
    )

    doc_check_id = Column(Integer, primary_key=True, autoincrement=True)
    rca_id = Column(
        Integer,
        ForeignKey("dbo.MachineRCA.rca_id", ondelete="CASCADE"),
        nullable=False,
    )
    document_name = Column(Unicode(100), nullable=False)
    standardization_desc = Column(UnicodeText, nullable=True)
    target_date = Column(Date, nullable=True)
    status = Column(Unicode(30), nullable=False, server_default=text("N'OPEN'"))

    rca = relationship("MachineRCA", back_populates="document_checks")


class MachineRCARevision(Base):
    __tablename__ = "MachineRCA_Revisions"
    __table_args__ = {"schema": "dbo"}

    revision_id = Column(Integer, primary_key=True, autoincrement=True)
    rca_id = Column(
        Integer,
        ForeignKey("dbo.MachineRCA.rca_id", ondelete="CASCADE"),
        nullable=False,
    )
    revision_no = Column(Unicode(20), nullable=False)
    revision_details = Column(UnicodeText, nullable=False)
    revision_date = Column(Date, nullable=False)
    revised_by = Column(Unicode(150), nullable=True)
    approved_by = Column(Unicode(150), nullable=True)

    rca = relationship("MachineRCA", back_populates="revisions")
