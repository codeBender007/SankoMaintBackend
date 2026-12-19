from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    Integer,
    Unicode,
    func,
    text,
)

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
    AvailableStock = Column(Integer, nullable=False, server_default=text("0"))
    MinStock = Column(Integer, nullable=False, server_default=text("0"))
    MaxStock = Column(Integer, nullable=False, server_default=text("0"))
    Status = Column(
        Unicode(50),
        nullable=False,
        index=True,
        server_default=text("N'In Stock'"),
    )
    CreatedAt = Column(DateTime, nullable=False, server_default=func.sysdatetime())
    UpdatedAt = Column(DateTime, nullable=False, server_default=func.sysdatetime())
