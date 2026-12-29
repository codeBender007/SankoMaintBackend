/*
 * =============================================================================
 * Sanko Maintenance 4.0 — Moulds Spare Parts & Stock History Migration (008)
 * File: SankoMaintBackend/Scripts/008_create_moulds_spare_parts.sql
 *
 * Scope:
 *   Creates isolated Moulds Inventory tables mirroring dbo.SpareParts and
 *   dbo.SparePartTransactions without touching any Maintenance/Machine tables:
 *     1. dbo.moulds_spare_parts
 *     2. dbo.moulds_spare_part_transactions
 *
 * Prerequisites:
 *   - dbo.users (PK: user_id)
 *   - dbo.moulds (PK: mould_id) — from 006_create_moulds_table.sql
 * =============================================================================
 */

USE SankoMainDB;
GO

SET NOCOUNT ON;
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
SET XACT_ABORT ON;

IF OBJECT_ID(N'dbo.users', N'U') IS NULL
BEGIN
    THROW 50080, N'Migration 008 aborted: prerequisite table dbo.users does not exist.', 1;
END;

IF OBJECT_ID(N'dbo.moulds', N'U') IS NULL
BEGIN
    THROW 50081, N'Migration 008 aborted: prerequisite table dbo.moulds does not exist.', 1;
END;
GO

-- =============================================================================
-- 1. dbo.moulds_spare_parts (mirrors dbo.SpareParts + is_active soft-delete)
-- =============================================================================
IF OBJECT_ID(N'dbo.moulds_spare_parts', N'U') IS NULL
BEGIN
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

        -- Soft-delete & Audit columns
        is_active        BIT                NOT NULL CONSTRAINT DF_moulds_spare_parts_is_active DEFAULT (1),
        created_by       INT                NULL,
        updated_by       INT                NULL,
        created_at       DATETIME2(0)       NOT NULL CONSTRAINT DF_moulds_spare_parts_created_at DEFAULT (SYSDATETIME()),
        updated_at       DATETIME2(0)       NOT NULL CONSTRAINT DF_moulds_spare_parts_updated_at DEFAULT (SYSDATETIME()),

        CONSTRAINT PK_moulds_spare_parts PRIMARY KEY CLUSTERED (PartId ASC),

        -- Foreign Keys (NO ACTION on dbo.users to avoid multiple cascade paths in MSSQL)
        CONSTRAINT FK_moulds_spare_parts_created_by
            FOREIGN KEY (created_by) REFERENCES dbo.users (user_id)
            ON DELETE NO ACTION ON UPDATE NO ACTION,
        CONSTRAINT FK_moulds_spare_parts_updated_by
            FOREIGN KEY (updated_by) REFERENCES dbo.users (user_id)
            ON DELETE NO ACTION ON UPDATE NO ACTION,

        -- Domain Constraints (exact parity with dbo.SpareParts)
        CONSTRAINT CHK_moulds_spare_parts_AvailableStock
            CHECK (AvailableStock >= 0),
        CONSTRAINT CHK_moulds_spare_parts_MinStock
            CHECK (MinStock >= 0),
        CONSTRAINT CHK_moulds_spare_parts_MaxStock
            CHECK (MaxStock >= 0 AND MaxStock >= MinStock),
        CONSTRAINT CHK_moulds_spare_parts_Status
            CHECK (Status IN (
                N'In Stock',
                N'Critical',
                N'Low Stock',
                N'Out of Stock',
                N'Active',
                N'Inactive'
            ))
    );
END;
GO

IF NOT EXISTS (
    SELECT 1 FROM sys.indexes
    WHERE name = N'IX_moulds_spare_parts_is_active'
      AND object_id = OBJECT_ID(N'dbo.moulds_spare_parts')
)
BEGIN
    CREATE NONCLUSTERED INDEX IX_moulds_spare_parts_is_active
        ON dbo.moulds_spare_parts (is_active ASC, PartId ASC);
END;
GO

IF NOT EXISTS (
    SELECT 1 FROM sys.indexes
    WHERE name = N'IX_moulds_spare_parts_PartName'
      AND object_id = OBJECT_ID(N'dbo.moulds_spare_parts')
)
BEGIN
    CREATE NONCLUSTERED INDEX IX_moulds_spare_parts_PartName
        ON dbo.moulds_spare_parts (PartName ASC);
END;
GO

IF NOT EXISTS (
    SELECT 1 FROM sys.indexes
    WHERE name = N'IX_moulds_spare_parts_Status'
      AND object_id = OBJECT_ID(N'dbo.moulds_spare_parts')
)
BEGIN
    CREATE NONCLUSTERED INDEX IX_moulds_spare_parts_Status
        ON dbo.moulds_spare_parts (Status ASC, is_active ASC);
END;
GO

-- =============================================================================
-- 2. dbo.moulds_spare_part_transactions (mirrors dbo.SparePartTransactions)
-- =============================================================================
IF OBJECT_ID(N'dbo.moulds_spare_part_transactions', N'U') IS NULL
BEGIN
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

        -- Audit columns
        created_by           INT                NULL,
        updated_by           INT                NULL,
        created_at           DATETIME2(0)       NOT NULL CONSTRAINT DF_moulds_spare_part_transactions_created_at DEFAULT (SYSDATETIME()),
        updated_at           DATETIME2(0)       NOT NULL CONSTRAINT DF_moulds_spare_part_transactions_updated_at DEFAULT (SYSDATETIME()),

        CONSTRAINT PK_moulds_spare_part_transactions PRIMARY KEY CLUSTERED (transaction_id ASC),
        CONSTRAINT UQ_moulds_spare_part_transactions_code UNIQUE NONCLUSTERED (transaction_code),

        -- Foreign Keys (NO ACTION on dbo.users & PartId to avoid MSSQL cascade path conflicts)
        CONSTRAINT FK_moulds_spare_part_transactions_PartId
            FOREIGN KEY (PartId) REFERENCES dbo.moulds_spare_parts (PartId)
            ON DELETE NO ACTION ON UPDATE NO ACTION,
        CONSTRAINT FK_moulds_spare_part_transactions_mould_id
            FOREIGN KEY (mould_id) REFERENCES dbo.moulds (mould_id)
            ON DELETE SET NULL ON UPDATE NO ACTION,
        CONSTRAINT FK_moulds_spare_part_transactions_updated_by_user
            FOREIGN KEY (updated_by_user_id) REFERENCES dbo.users (user_id)
            ON DELETE NO ACTION ON UPDATE NO ACTION,
        CONSTRAINT FK_moulds_spare_part_transactions_created_by
            FOREIGN KEY (created_by) REFERENCES dbo.users (user_id)
            ON DELETE NO ACTION ON UPDATE NO ACTION,
        CONSTRAINT FK_moulds_spare_part_transactions_updated_by
            FOREIGN KEY (updated_by) REFERENCES dbo.users (user_id)
            ON DELETE NO ACTION ON UPDATE NO ACTION,

        -- Domain Constraints
        CONSTRAINT CHK_moulds_spare_part_transactions_type
            CHECK (transaction_type IN (
                N'ADD',
                N'DEDUCT',
                N'ADJUSTMENT',
                N'RETURN',
                N'IN',
                N'OUT',
                N'ADJUST'
            )),
        CONSTRAINT CHK_moulds_spare_part_transactions_qty
            CHECK (quantity > 0)
    );
END;
GO

IF NOT EXISTS (
    SELECT 1 FROM sys.indexes
    WHERE name = N'IX_moulds_spare_part_transactions_PartId'
      AND object_id = OBJECT_ID(N'dbo.moulds_spare_part_transactions')
)
BEGIN
    CREATE NONCLUSTERED INDEX IX_moulds_spare_part_transactions_PartId
        ON dbo.moulds_spare_part_transactions (PartId ASC, created_at DESC, transaction_id DESC);
END;
GO

IF NOT EXISTS (
    SELECT 1 FROM sys.indexes
    WHERE name = N'IX_moulds_spare_part_transactions_mould_id'
      AND object_id = OBJECT_ID(N'dbo.moulds_spare_part_transactions')
)
BEGIN
    CREATE NONCLUSTERED INDEX IX_moulds_spare_part_transactions_mould_id
        ON dbo.moulds_spare_part_transactions (mould_id ASC, transaction_date DESC);
END;
GO

IF NOT EXISTS (
    SELECT 1 FROM sys.indexes
    WHERE name = N'IX_moulds_spare_part_transactions_date'
      AND object_id = OBJECT_ID(N'dbo.moulds_spare_part_transactions')
)
BEGIN
    CREATE NONCLUSTERED INDEX IX_moulds_spare_part_transactions_date
        ON dbo.moulds_spare_part_transactions (created_at DESC, transaction_date DESC, transaction_id DESC);
END;
GO

PRINT N'Migration 008 completed: ensured dbo.moulds_spare_parts and dbo.moulds_spare_part_transactions exist.';
GO
