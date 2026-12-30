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
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import relationship

from app.core.database import Base


class MouldRCA(Base):
    """Isolated Moulds RCA header table (dbo.moulds_rca — STD/QA/F13)."""

    __tablename__ = "moulds_rca"
    __table_args__ = (
        CheckConstraint(
            "found_at IN ('INCOMING', 'INPROCESS', 'FINAL', 'CUSTOMER', 'OTHERS')",
            name="CHK_moulds_rca_found_at",
        ),
        CheckConstraint(
            "status IN ('DRAFT', 'PENDING_REVIEW', 'OPEN', 'REJECTED', 'CLOSED')",
            name="CHK_moulds_rca_status",
        ),
        {"schema": "dbo"},
    )

    mould_rca_id = Column(Integer, primary_key=True, autoincrement=True)
    rca_code = Column(Unicode(30), nullable=False, unique=True)
    mould_breakdown_id = Column(
        Integer,
        ForeignKey("dbo.moulds_breakdowns.mould_breakdown_id", ondelete="NO ACTION"),
        nullable=False,
        unique=True,
    )
    mould_id = Column(
        Integer,
        ForeignKey("dbo.moulds.mould_id", ondelete="NO ACTION"),
        nullable=False,
    )

    # Document Header Metadata (STD/QA/F13)
    doc_no = Column(Unicode(50), nullable=False, server_default=text("N'STD/QA/F13'"))
    rev_no = Column(Unicode(20), nullable=False, server_default=text("N'01'"))
    rev_date = Column(Date, nullable=True)

    # Problem Details
    problem_description = Column(UnicodeText, nullable=False)
    root_cause = Column(UnicodeText, nullable=True)
    date_of_occurrence = Column(Date, nullable=False)
    found_at = Column(
        Unicode(30), nullable=False, server_default=text("N'INPROCESS'")
    )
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
    status = Column(Unicode(30), nullable=False, server_default=text("N'DRAFT'"))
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

    rejection_reason = Column(UnicodeText, nullable=True)
    admin_remarks = Column(UnicodeText, nullable=True)

    # Soft-Delete & Audit Columns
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
    updated_at = Column(DateTime, nullable=False, server_default=func.sysdatetime())

    # Parent & User Relationships
    breakdown = relationship("MouldBreakdown", foreign_keys=[mould_breakdown_id])
    mould = relationship("Mould", foreign_keys=[mould_id])
    prepared_by_user = relationship("User", foreign_keys=[prepared_by_user_id])
    verified_by_user = relationship("User", foreign_keys=[verified_by_user_id])
    approved_by_user = relationship("User", foreign_keys=[approved_by_user_id])
    closed_by_user = relationship("User", foreign_keys=[closed_by_user_id])

    # 5 Child Section Relationships
    immediate_actions = relationship(
        "MouldRCAImmediateAction",
        back_populates="rca",
        cascade="all, delete-orphan",
        order_by="MouldRCAImmediateAction.s_no",
    )
    why_analysis = relationship(
        "MouldRCAWhyAnalysis",
        back_populates="rca",
        cascade="all, delete-orphan",
        order_by="(MouldRCAWhyAnalysis.analysis_type, MouldRCAWhyAnalysis.why_level)",
    )
    capa_actions = relationship(
        "MouldRCACapaAction",
        back_populates="rca",
        cascade="all, delete-orphan",
        order_by="MouldRCACapaAction.s_no",
    )
    document_checks = relationship(
        "MouldRCADocumentCheck",
        back_populates="rca",
        cascade="all, delete-orphan",
        order_by="MouldRCADocumentCheck.doc_check_id",
    )
    revisions = relationship(
        "MouldRCARevision",
        back_populates="rca",
        cascade="all, delete-orphan",
        order_by="MouldRCARevision.revision_id",
    )


class MouldRCAImmediateAction(Base):
    __tablename__ = "moulds_rca_immediate_actions"
    __table_args__ = {"schema": "dbo"}

    action_id = Column(Integer, primary_key=True, autoincrement=True)
    mould_rca_id = Column(
        Integer,
        ForeignKey("dbo.moulds_rca.mould_rca_id", ondelete="CASCADE"),
        nullable=False,
    )
    s_no = Column(Integer, nullable=False)
    immediate_action = Column(UnicodeText, nullable=False)
    responsibility = Column(Unicode(150), nullable=True)
    action_date = Column(Date, nullable=True)
    created_at = Column(DateTime, nullable=False, server_default=func.sysdatetime())

    rca = relationship("MouldRCA", back_populates="immediate_actions")


class MouldRCAWhyAnalysis(Base):
    __tablename__ = "moulds_rca_why_analysis"
    __table_args__ = (
        CheckConstraint(
            "analysis_type IN ('OCCURRENCE', 'OUTFLOW')",
            name="CHK_moulds_rca_why_type",
        ),
        CheckConstraint(
            "why_level >= 1 AND why_level <= 5",
            name="CHK_moulds_rca_why_level",
        ),
        UniqueConstraint(
            "mould_rca_id",
            "analysis_type",
            "why_level",
            name="UQ_moulds_rca_why_level",
        ),
        {"schema": "dbo"},
    )

    why_id = Column(Integer, primary_key=True, autoincrement=True)
    mould_rca_id = Column(
        Integer,
        ForeignKey("dbo.moulds_rca.mould_rca_id", ondelete="CASCADE"),
        nullable=False,
    )
    analysis_type = Column(Unicode(20), nullable=False)
    why_level = Column(Integer, nullable=False)
    reason_text = Column(UnicodeText, nullable=True)

    rca = relationship("MouldRCA", back_populates="why_analysis")


class MouldRCACapaAction(Base):
    __tablename__ = "moulds_rca_capa_actions"
    __table_args__ = {"schema": "dbo"}

    capa_id = Column(Integer, primary_key=True, autoincrement=True)
    mould_rca_id = Column(
        Integer,
        ForeignKey("dbo.moulds_rca.mould_rca_id", ondelete="CASCADE"),
        nullable=False,
    )
    s_no = Column(Integer, nullable=False)
    capa_description = Column(UnicodeText, nullable=False)
    responsibility = Column(Unicode(150), nullable=True)
    target_date = Column(Date, nullable=True)
    created_at = Column(DateTime, nullable=False, server_default=func.sysdatetime())

    rca = relationship("MouldRCA", back_populates="capa_actions")


class MouldRCADocumentCheck(Base):
    __tablename__ = "moulds_rca_document_checks"
    __table_args__ = (
        CheckConstraint(
            "status IN ('OPEN', 'CLOSED', 'NA')",
            name="CHK_moulds_rca_doc_status",
        ),
        {"schema": "dbo"},
    )

    doc_check_id = Column(Integer, primary_key=True, autoincrement=True)
    mould_rca_id = Column(
        Integer,
        ForeignKey("dbo.moulds_rca.mould_rca_id", ondelete="CASCADE"),
        nullable=False,
    )
    document_name = Column(Unicode(100), nullable=False)
    standardization_desc = Column(UnicodeText, nullable=True)
    target_date = Column(Date, nullable=True)
    status = Column(Unicode(30), nullable=False, server_default=text("N'OPEN'"))

    rca = relationship("MouldRCA", back_populates="document_checks")


class MouldRCARevision(Base):
    __tablename__ = "moulds_rca_revisions"
    __table_args__ = {"schema": "dbo"}

    revision_id = Column(Integer, primary_key=True, autoincrement=True)
    mould_rca_id = Column(
        Integer,
        ForeignKey("dbo.moulds_rca.mould_rca_id", ondelete="CASCADE"),
        nullable=False,
    )
    revision_no = Column(Unicode(20), nullable=False)
    revision_details = Column(UnicodeText, nullable=False)
    revision_date = Column(Date, nullable=False)
    revised_by = Column(Unicode(150), nullable=True)
    approved_by = Column(Unicode(150), nullable=True)

    rca = relationship("MouldRCA", back_populates="revisions")
