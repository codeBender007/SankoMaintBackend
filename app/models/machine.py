from sqlalchemy import Column, Date, DateTime, Integer, Numeric, Unicode, func

from app.core.database import Base


class MachineList(Base):
    __tablename__ = "MachineList"
    __table_args__ = {"schema": "dbo"}

    MachineId = Column(Integer, primary_key=True, autoincrement=True)
    MainMachine = Column(Unicode(150), nullable=True)
    Sno = Column(Integer, nullable=True)
    MachineName = Column(Unicode(200), nullable=False)
    Category = Column(Unicode(100), nullable=True)
    MachineSrNo = Column(Unicode(100), nullable=True)
    Model = Column(Unicode(100), nullable=True)
    Make = Column(Unicode(100), nullable=True)
    Type = Column(Unicode(100), nullable=True)
    SerialNo = Column(Unicode(100), nullable=True)
    YearOfManu = Column(Integer, nullable=True)
    InstalLDate = Column(Date, nullable=True)
    MaxConnect = Column(Unicode(100), nullable=True)
    ApproxCostInr = Column(Numeric(18, 2), nullable=True)
    CreatedAt = Column(DateTime, nullable=False, server_default=func.sysdatetime())
    UpdatedAt = Column(DateTime, nullable=False, server_default=func.sysdatetime())
