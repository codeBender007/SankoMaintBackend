/*
 * 006_create_moulds_table.sql
 * Creates dbo.moulds table and seeds initial Mould Status reference rows (idempotent).
 */

IF OBJECT_ID(N'dbo.moulds', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.moulds (
        mould_id             INT IDENTITY(1, 1) NOT NULL,
        part_no              NVARCHAR(100)      NOT NULL,
        mould_name           NVARCHAR(255)      NOT NULL,
        pm_cycle_target      NVARCHAR(150)      NULL,
        plastic_raw_material NVARCHAR(150)      NULL,
        is_active            BIT                NOT NULL CONSTRAINT DF_moulds_is_active DEFAULT (1),
        created_by           INT                NULL,
        updated_by           INT                NULL,
        created_at           DATETIME2(0)       NOT NULL CONSTRAINT DF_moulds_created_at DEFAULT (SYSDATETIME()),
        updated_at           DATETIME2(0)       NOT NULL CONSTRAINT DF_moulds_updated_at DEFAULT (SYSDATETIME()),

        CONSTRAINT PK_moulds PRIMARY KEY CLUSTERED (mould_id ASC),
        CONSTRAINT FK_moulds_created_by FOREIGN KEY (created_by) REFERENCES dbo.users (user_id),
        CONSTRAINT FK_moulds_updated_by FOREIGN KEY (updated_by) REFERENCES dbo.users (user_id)
    );
END;
GO

-- Drop legacy UNIQUE constraint on part_no if present so multi-mould part_no rows are allowed
IF EXISTS (
    SELECT 1
    FROM sys.key_constraints
    WHERE name = N'UQ_moulds_part_no'
      AND parent_object_id = OBJECT_ID(N'dbo.moulds')
)
BEGIN
    ALTER TABLE dbo.moulds DROP CONSTRAINT UQ_moulds_part_no;
END;
GO

IF NOT EXISTS (
    SELECT 1
    FROM sys.indexes
    WHERE name = N'IX_moulds_part_no'
      AND object_id = OBJECT_ID(N'dbo.moulds')
)
BEGIN
    CREATE NONCLUSTERED INDEX IX_moulds_part_no
        ON dbo.moulds (part_no ASC);
END;
GO

IF NOT EXISTS (
    SELECT 1
    FROM sys.indexes
    WHERE name = N'IX_moulds_is_active'
      AND object_id = OBJECT_ID(N'dbo.moulds')
)
BEGIN
    CREATE NONCLUSTERED INDEX IX_moulds_is_active
        ON dbo.moulds (is_active ASC, mould_id ASC);
END;
GO

IF NOT EXISTS (
    SELECT 1
    FROM sys.indexes
    WHERE name = N'IX_moulds_mould_name'
      AND object_id = OBJECT_ID(N'dbo.moulds')
)
BEGIN
    CREATE NONCLUSTERED INDEX IX_moulds_mould_name
        ON dbo.moulds (mould_name ASC);
END;
GO

-- Idempotent seed rows matching the Mould Status reference sheet
INSERT INTO dbo.moulds (part_no, mould_name, pm_cycle_target, plastic_raw_material, is_active)
SELECT v.part_no, v.mould_name, v.pm_cycle_target, v.plastic_raw_material, 1
FROM (
    VALUES
        (N'73822-55R00', N'YSD GARNISH IP RH', N'35.000 / Three Month', N'APIP4K - 5PK'),
        (N'73822-55R50', N'YSD GARNISH IP LH', N'35.000 / Three Month', N'APIP4K - 5PK'),
        (N'73311-55R00', N'YSD PANNEL INSTUMENT CLUSTER RH', N'35.000 / Three Month', N'APIP4K - 5PK'),
        (N'73311-55R50', N'YSD PANNEL INSTRUMENT CLUSTER LH', N'35.000 / Three Month', N'APIP4K - 5PK')
) AS v(part_no, mould_name, pm_cycle_target, plastic_raw_material)
WHERE NOT EXISTS (
    SELECT 1
    FROM dbo.moulds m
    WHERE m.part_no = v.part_no
);
GO

