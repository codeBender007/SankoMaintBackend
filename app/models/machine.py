from sqlalchemy import (
    Column,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    Unicode,
    func,
)
from sqlalchemy.orm import relationship

from app.core.database import Base


class MachineList(Base):
    __tablename__ = "MachineList"
    __table_args__ = {"schema": "dbo"}

    MachineId = Column(Integer, primary_key=True, autoincrement=True)
    MainMachine = Column(Unicode(300), nullable=False)
    Sno = Column(Integer, nullable=True)
    MachineName = Column(Unicode(400), nullable=False)
    Category = Column(Unicode(200), nullable=True)
    MachineSrNo = Column(Unicode(200), nullable=True)
    Model = Column(Unicode(200), nullable=True)
    Make = Column(Unicode(200), nullable=True)
    Type = Column(Unicode(200), nullable=True)
    SerialNo = Column(Unicode(200), nullable=True)
    YearOfManu = Column(Integer, nullable=True)
    InstallDate = Column(Date, nullable=True)
    MaxConnect = Column(Unicode(200), nullable=True)
    ApproxCostInr = Column(Numeric(18, 2), nullable=True)
    CreatedAt = Column(DateTime, nullable=False, server_default=func.sysdatetime())
    UpdatedAt = Column(DateTime, nullable=False, server_default=func.sysdatetime())

    sub_machines = relationship(
        "SubMachineList",
        back_populates="machine",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="SubMachineList.SubMachineId",
    )


class SubMachineList(Base):
    __tablename__ = "SubMachineList"
    __table_args__ = {"schema": "dbo"}

    SubMachineId = Column(Integer, primary_key=True, autoincrement=True)
    MachineId = Column(
        Integer,
        ForeignKey("dbo.MachineList.MachineId", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    SubCategory = Column(Unicode(300), nullable=False)
    Sno = Column(Integer, nullable=True)
    MachineName = Column(Unicode(400), nullable=False)
    MachineSrNo = Column(Unicode(200), nullable=True)
    Model = Column(Unicode(200), nullable=True)
    Make = Column(Unicode(200), nullable=True)
    Type = Column(Unicode(200), nullable=True)
    SerialNo = Column(Unicode(200), nullable=True)
    YearOfManu = Column(Integer, nullable=True)
    InstallDate = Column(Date, nullable=True)
    MaxConnect = Column(Unicode(200), nullable=True)
    ApproxCostInr = Column(Numeric(18, 2), nullable=True)
    CreatedAt = Column(DateTime, nullable=False, server_default=func.sysdatetime())
    UpdatedAt = Column(DateTime, nullable=False, server_default=func.sysdatetime())

    machine = relationship("MachineList", back_populates="sub_machines")
