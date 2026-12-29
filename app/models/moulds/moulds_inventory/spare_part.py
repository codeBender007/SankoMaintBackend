from sqlalchemy import (
    Boolean,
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


class MouldSparePart(Base):
    __tablename__ = "moulds_spare_parts"
    __table_args__ = (
        CheckConstraint(
            "AvailableStock >= 0",
            name="CHK_moulds_spare_parts_AvailableStock",
        ),
        CheckConstraint(
            "MinStock >= 0",
            name="CHK_moulds_spare_parts_MinStock",
        ),
        CheckConstraint(
            "MaxStock >= 0 AND MaxStock >= MinStock",
            name="CHK_moulds_spare_parts_MaxStock",
        ),
        CheckConstraint(
            "Status IN ('In Stock', 'Critical', 'Low Stock', 'Out of Stock', 'Active', 'Inactive')",
            name="CHK_moulds_spare_parts_Status",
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

    # Soft-delete & Audit columns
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

    transactions = relationship(
        "MouldSparePartTransaction",
        back_populates="spare_part",
        order_by="MouldSparePartTransaction.transaction_id.desc()",
    )


class MouldSparePartTransaction(Base):
    __tablename__ = "moulds_spare_part_transactions"
    __table_args__ = (
        CheckConstraint(
            "transaction_type IN ('ADD', 'DEDUCT', 'ADJUSTMENT', 'RETURN', 'IN', 'OUT', 'ADJUST')",
            name="CHK_moulds_spare_part_transactions_type",
        ),
        CheckConstraint(
            "quantity > 0",
            name="CHK_moulds_spare_part_transactions_qty",
        ),
        {"schema": "dbo"},
    )

    transaction_id = Column(Integer, primary_key=True, autoincrement=True)
    transaction_code = Column(Unicode(40), nullable=False, unique=True)
    PartId = Column(
        Integer,
        ForeignKey("dbo.moulds_spare_parts.PartId", ondelete="NO ACTION"),
        nullable=False,
        index=True,
    )
    part_name = Column(Unicode(250), nullable=False)
    transaction_type = Column(Unicode(30), nullable=False)
    quantity = Column(Integer, nullable=False)
    previous_stock = Column(Integer, nullable=False)
    updated_stock = Column(Integer, nullable=False)
    mould_id = Column(
        Integer,
        ForeignKey("dbo.moulds.mould_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    mould_name = Column(Unicode(300), nullable=True)
    mould_breakdown_id = Column(Integer, nullable=True)
    issued_to_reference = Column(Unicode(200), nullable=True)
    purpose = Column(UnicodeText, nullable=True)
    transaction_date = Column(
        DateTime,
        nullable=False,
        server_default=func.sysdatetime(),
    )
    updated_by_user_id = Column(
        Integer,
        ForeignKey("dbo.users.user_id", ondelete="NO ACTION"),
        nullable=True,
    )
    updated_by_name = Column(Unicode(150), nullable=True)

    # Audit columns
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

    spare_part = relationship(
        "MouldSparePart",
        back_populates="transactions",
        foreign_keys=[PartId],
    )
    mould = relationship("Mould", foreign_keys=[mould_id])
    updated_by_user = relationship("User", foreign_keys=[updated_by_user_id])
