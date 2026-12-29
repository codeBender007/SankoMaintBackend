import os
import sys
from pathlib import Path
from sqlalchemy import create_engine, text

BACKEND_ROOT = Path(__file__).resolve().parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

SQL_STATEMENTS = [
    # 1. Safely drop child table first, then parent table (both newly created & empty)
    """
    IF OBJECT_ID(N'dbo.moulds_spare_part_transactions', N'U') IS NOT NULL
    BEGIN
        DROP TABLE dbo.moulds_spare_part_transactions;
    END;
    """,
    """
    IF OBJECT_ID(N'dbo.moulds_spare_parts', N'U') IS NOT NULL
    BEGIN
        DROP TABLE dbo.moulds_spare_parts;
    END;
    """,
    # 2. Recreate dbo.moulds_spare_parts matching app/models/moulds/moulds_inventory/spare_part.py
    """
    CREATE TABLE dbo.moulds_spare_parts (
        PartId           INT IDENTITY(1, 1) NOT NULL,
        PartName         NVARCHAR(250)      NOT NULL,
        Category         NVARCHAR(100)      NULL,
        UOM              NVARCHAR(50)       NULL,
        AvailableStock   INT                NOT NULL CONSTRAINT DF_moulds_spare_parts_AvailableStock DEFAULT (0),
        MinStock         INT                NOT NULL CONSTRAINT DF_moulds_spare_parts_MinStock DEFAULT (0),
        MaxStock         INT                NOT NULL CONSTRAINT DF_moulds_spare_parts_MaxStock DEFAULT (0),
        ReorderLevel     INT                NULL,
        LeadTime         NVARCHAR(100)      NULL,
        StorageLocation  NVARCHAR(200)      NULL,
        Remark           NVARCHAR(MAX)      NULL,
        Status           NVARCHAR(50)       NOT NULL CONSTRAINT DF_moulds_spare_parts_Status DEFAULT (N'In Stock'),
        is_active        BIT                NOT NULL CONSTRAINT DF_moulds_spare_parts_is_active DEFAULT (1),
        created_by       INT                NULL,
        updated_by       INT                NULL,
        created_at       DATETIME2(0)       NOT NULL CONSTRAINT DF_moulds_spare_parts_created_at DEFAULT (SYSDATETIME()),
        updated_at       DATETIME2(0)       NOT NULL CONSTRAINT DF_moulds_spare_parts_updated_at DEFAULT (SYSDATETIME()),

        CONSTRAINT PK_moulds_spare_parts PRIMARY KEY CLUSTERED (PartId ASC),
        CONSTRAINT CHK_moulds_spare_parts_AvailableStock CHECK (AvailableStock >= 0),
        CONSTRAINT CHK_moulds_spare_parts_MinStock CHECK (MinStock >= 0),
        CONSTRAINT CHK_moulds_spare_parts_MaxStock CHECK (MaxStock >= 0 AND MaxStock >= MinStock),
        CONSTRAINT CHK_moulds_spare_parts_Status CHECK (
            Status IN (N'In Stock', N'Critical', N'Low Stock', N'Out of Stock', N'Active', N'Inactive')
        )
    );

    IF OBJECT_ID(N'dbo.users', N'U') IS NOT NULL
    BEGIN
        ALTER TABLE dbo.moulds_spare_parts
            ADD CONSTRAINT FK_moulds_spare_parts_created_by
            FOREIGN KEY (created_by) REFERENCES dbo.users (user_id)
            ON DELETE NO ACTION ON UPDATE NO ACTION;

        ALTER TABLE dbo.moulds_spare_parts
            ADD CONSTRAINT FK_moulds_spare_parts_updated_by
            FOREIGN KEY (updated_by) REFERENCES dbo.users (user_id)
            ON DELETE NO ACTION ON UPDATE NO ACTION;
    END;

    CREATE NONCLUSTERED INDEX IX_moulds_spare_parts_is_active
        ON dbo.moulds_spare_parts (is_active ASC, PartId ASC);
    CREATE NONCLUSTERED INDEX IX_moulds_spare_parts_PartName
        ON dbo.moulds_spare_parts (PartName ASC);
    CREATE NONCLUSTERED INDEX IX_moulds_spare_parts_Status
        ON dbo.moulds_spare_parts (Status ASC, is_active ASC);
    """,
    # 3. Recreate dbo.moulds_spare_part_transactions matching MouldSparePartTransaction
    """
    CREATE TABLE dbo.moulds_spare_part_transactions (
        transaction_id       INT IDENTITY(1, 1) NOT NULL,
        transaction_code     NVARCHAR(40)       NOT NULL,
        PartId               INT                NOT NULL,
        part_name            NVARCHAR(250)      NOT NULL,
        transaction_type     NVARCHAR(30)       NOT NULL,
        quantity             INT                NOT NULL,
        previous_stock       INT                NOT NULL,
        updated_stock        INT                NOT NULL,
        mould_id             INT                NULL,
        mould_name           NVARCHAR(300)      NULL,
        mould_breakdown_id   INT                NULL,
        issued_to_reference  NVARCHAR(200)      NULL,
        purpose              NVARCHAR(MAX)      NULL,
        transaction_date     DATETIME2(0)       NOT NULL CONSTRAINT DF_moulds_spare_part_transactions_date DEFAULT (SYSDATETIME()),
        updated_by_user_id   INT                NULL,
        updated_by_name      NVARCHAR(150)      NULL,
        created_by           INT                NULL,
        updated_by           INT                NULL,
        created_at           DATETIME2(0)       NOT NULL CONSTRAINT DF_moulds_spare_part_transactions_created_at DEFAULT (SYSDATETIME()),
        updated_at           DATETIME2(0)       NOT NULL CONSTRAINT DF_moulds_spare_part_transactions_updated_at DEFAULT (SYSDATETIME()),

        CONSTRAINT PK_moulds_spare_part_transactions PRIMARY KEY CLUSTERED (transaction_id ASC),
        CONSTRAINT UQ_moulds_spare_part_transactions_code UNIQUE NONCLUSTERED (transaction_code),
        CONSTRAINT FK_moulds_spare_part_transactions_PartId
            FOREIGN KEY (PartId) REFERENCES dbo.moulds_spare_parts (PartId)
            ON DELETE NO ACTION ON UPDATE NO ACTION,
        CONSTRAINT CHK_moulds_spare_part_transactions_type CHECK (
            transaction_type IN (N'ADD', N'DEDUCT', N'ADJUSTMENT', N'RETURN', N'IN', N'OUT', N'ADJUST')
        ),
        CONSTRAINT CHK_moulds_spare_part_transactions_qty CHECK (quantity > 0)
    );

    IF OBJECT_ID(N'dbo.moulds', N'U') IS NOT NULL
    BEGIN
        ALTER TABLE dbo.moulds_spare_part_transactions
            ADD CONSTRAINT FK_moulds_spare_part_transactions_mould_id
            FOREIGN KEY (mould_id) REFERENCES dbo.moulds (mould_id)
            ON DELETE SET NULL ON UPDATE NO ACTION;
    END;

    IF OBJECT_ID(N'dbo.users', N'U') IS NOT NULL
    BEGIN
        ALTER TABLE dbo.moulds_spare_part_transactions
            ADD CONSTRAINT FK_moulds_spare_part_transactions_updated_by_user
            FOREIGN KEY (updated_by_user_id) REFERENCES dbo.users (user_id)
            ON DELETE NO ACTION ON UPDATE NO ACTION;

        ALTER TABLE dbo.moulds_spare_part_transactions
            ADD CONSTRAINT FK_moulds_spare_part_transactions_created_by
            FOREIGN KEY (created_by) REFERENCES dbo.users (user_id)
            ON DELETE NO ACTION ON UPDATE NO ACTION;

        ALTER TABLE dbo.moulds_spare_part_transactions
            ADD CONSTRAINT FK_moulds_spare_part_transactions_updated_by
            FOREIGN KEY (updated_by) REFERENCES dbo.users (user_id)
            ON DELETE NO ACTION ON UPDATE NO ACTION;
    END;

    CREATE NONCLUSTERED INDEX IX_moulds_spare_part_transactions_PartId
        ON dbo.moulds_spare_part_transactions (PartId ASC, created_at DESC, transaction_id DESC);
    CREATE NONCLUSTERED INDEX IX_moulds_spare_part_transactions_mould_id
        ON dbo.moulds_spare_part_transactions (mould_id ASC, transaction_date DESC);
    CREATE NONCLUSTERED INDEX IX_moulds_spare_part_transactions_date
        ON dbo.moulds_spare_part_transactions (created_at DESC, transaction_date DESC, transaction_id DESC);
    """,
]


def get_database_url() -> str:
    url = os.getenv("DATABASE_URL")
    if url:
        return url
    try:
        from app.core.config import settings  # type: ignore

        for attr in (
            "sqlalchemy_database_url",
            "DATABASE_URL",
            "SQLALCHEMY_DATABASE_URI",
            "SQLSERVER_URL",
        ):
            val = getattr(settings, attr, None)
            if val:
                return val
    except Exception:
        pass
    raise RuntimeError(
        "DATABASE_URL env variable or app.core.config settings not found."
    )


def main() -> None:
    db_url = get_database_url()
    engine = create_engine(db_url, future=True)

    with engine.begin() as conn:
        for idx, stmt in enumerate(SQL_STATEMENTS, start=1):
            conn.execute(text(stmt))
            print(f"[OK] Statement {idx} executed.")

        rows = conn.execute(
            text(
                "SELECT name FROM sys.tables WHERE name LIKE 'moulds_spare_%' ORDER BY name;"
            )
        ).fetchall()
        print("Recreated/Verified tables:", [r[0] for r in rows])

        for tbl in ("moulds_spare_parts", "moulds_spare_part_transactions"):
            cols = conn.execute(
                text(
                    "SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS "
                    "WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = :t ORDER BY ORDINAL_POSITION;"
                ),
                {"t": tbl},
            ).fetchall()
            print(f"Columns in dbo.{tbl}:", [c[0] for c in cols])


if __name__ == "__main__":
    main()
