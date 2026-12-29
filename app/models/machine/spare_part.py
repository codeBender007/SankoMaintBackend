from sqlalchemy import (
    CheckConstraint,
    Column,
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


class SparePart(Base):
    __tablename__ = "SpareParts"
    __table_args__ = (
        CheckConstraint("AvailableStock >= 0", name="CHK_SpareParts_AvailableStock"),
        CheckConstraint("MinStock >= 0", name="CHK_SpareParts_MinStock"),
        CheckConstraint(
            "MaxStock >= 0 AND MaxStock >= MinStock",
            name="CHK_SpareParts_MaxStock",
        ),
        CheckConstraint(
            "Status IN ('In Stock', 'Critical', 'Low Stock', 'Out of Stock', 'Active', 'Inactive')",
            name="CHK_SpareParts_Status",
        ),
        {"schema": "dbo"},
    )

    PartId = Column(Integer, primary_key=True, autoincrement=True)
    PartName = Column(Unicode(250), nullable=False, index=True)
    Category = Column("Category", Unicode(100), nullable=True)
    UOM = Column("UOM", Unicode(50), nullable=True)
    AvailableStock = Column(Integer, nullable=False, server_default=text("0"))
    MinStock = Column(Integer, nullable=False, server_default=text("0"))
    MaxStock = Column(Integer, nullable=False, server_default=text("0"))
    ReorderLevel = Column("ReorderLevel", Integer, nullable=True)
    LeadTime = Column("LeadTime", Unicode(100), nullable=True)
    StorageLocation = Column("StorageLocation", Unicode(200), nullable=True)
    Remark = Column("Remark", UnicodeText, nullable=True)
    Status = Column(
        Unicode(50),
        nullable=False,
        index=True,
        server_default=text("N'In Stock'"),
    )
    CreatedAt = Column(DateTime, nullable=False, server_default=func.sysdatetime())
    UpdatedAt = Column(DateTime, nullable=False, server_default=func.sysdatetime())


class BreakdownSparePartUsed(Base):
    __tablename__ = "BreakdownSparePartsUsed"
    __table_args__ = (
        CheckConstraint("quantity_used > 0", name="CHK_BDSpare_qty"),
        {"schema": "dbo"},
    )

    usage_id = Column(Integer, primary_key=True, autoincrement=True)
    breakdown_id = Column(
        Integer,
        ForeignKey("dbo.MachineBreakdowns.breakdown_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    PartId = Column(
        Integer,
        ForeignKey("dbo.SpareParts.PartId", ondelete="NO ACTION"),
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

    breakdown = relationship("MachineBreakdown", back_populates="spare_parts_used")
    spare_part = relationship("SparePart", foreign_keys=[PartId])
    used_by_user = relationship("User", foreign_keys=[used_by_user_id])


class SparePartTransaction(Base):
    __tablename__ = "SparePartTransactions"
    __table_args__ = (
        CheckConstraint(
            "transaction_type IN ('ADD', 'DEDUCT', 'ADJUSTMENT', 'RETURN')",
            name="CHK_SPTxn_type",
        ),
        CheckConstraint("quantity > 0", name="CHK_SPTxn_qty"),
        {"schema": "dbo"},
    )

    transaction_id = Column(Integer, primary_key=True, autoincrement=True)
    transaction_code = Column(Unicode(40), nullable=False, unique=True)
    PartId = Column(
        Integer,
        ForeignKey("dbo.SpareParts.PartId", ondelete="NO ACTION"),
        nullable=False,
        index=True,
    )
    part_name = Column(Unicode(250), nullable=False)
    transaction_type = Column(Unicode(30), nullable=False)
    quantity = Column(Integer, nullable=False)
    previous_stock = Column(Integer, nullable=False)
    updated_stock = Column(Integer, nullable=False)
    machine_id = Column(Integer, nullable=True)
    machine_name = Column(Unicode(300), nullable=True)
    breakdown_id = Column(
        Integer,
        ForeignKey("dbo.MachineBreakdowns.breakdown_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    issued_to_reference = Column(Unicode(200), nullable=True)
    purpose = Column(UnicodeText, nullable=True)
    transaction_date = Column(
        DateTime, nullable=False, server_default=func.sysdatetime()
    )
    updated_by_user_id = Column(
        Integer,
        ForeignKey("dbo.users.user_id", ondelete="NO ACTION"),
        nullable=True,
    )
    updated_by_name = Column(Unicode(150), nullable=True)
    created_at = Column(DateTime, nullable=False, server_default=func.sysdatetime())

    spare_part = relationship("SparePart", foreign_keys=[PartId])
    breakdown = relationship("MachineBreakdown", foreign_keys=[breakdown_id])
    updated_by_user = relationship("User", foreign_keys=[updated_by_user_id])
