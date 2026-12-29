/*
 * =============================================================================
 * Sanko Maintenance 4.0 — Moulds Breakdown Tables Migration (007 — Phase 1A)
 * File: SankoMaintBackend/Scripts/007_create_moulds_breakdowns.sql
 *
 * Scope:
 *   Creates isolated Phase 1A Moulds Breakdown tables without touching any
 *   Maintenance/Machine tables (dbo.Machine*, dbo.SpareParts) or creating RCA:
 *     1. dbo.moulds_breakdowns
 *     2. dbo.moulds_breakdown_spare_parts
 *     3. FK_moulds_spare_part_transactions_breakdown on dbo.moulds_spare_part_transactions
 *
 * Prerequisites:
 *   - dbo.users (PK: user_id)
 *   - dbo.moulds (PK: mould_id) — from 006_create_moulds_table.sql
 *   - dbo.moulds_spare_parts (PK: PartId) — from 008_create_moulds_spare_parts.sql
 * =============================================================================
 */

USE SankoMainDB;
GO

SET NOCOUNT ON;
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
SET XACT_ABORT ON;

IF OBJECT_ID(N'dbo.moulds', N'U') IS NULL
BEGIN
    THROW 50090, N'Migration 007 aborted: prerequisite table dbo.moulds does not exist.', 1;
END;

IF OBJECT_ID(N'dbo.moulds_spare_parts', N'U') IS NULL
BEGIN
    THROW 50091, N'Migration 007 aborted: prerequisite table dbo.moulds_spare_parts does not exist.', 1;
END;
GO

-- =============================================================================
-- 1. dbo.moulds_breakdowns (idempotent)
-- =============================================================================
IF OBJECT_ID(N'dbo.moulds_breakdowns', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.moulds_breakdowns (
        mould_breakdown_id             INT IDENTITY(1, 1) NOT NULL,
        breakdown_code                 NVARCHAR(30)       NOT NULL,

        -- Linked Mould & optional Press/Machine reference
        mould_id                       INT                NOT NULL,
        machine_id                     INT                NULL,
        machine_name_no                NVARCHAR(450)      NULL,

        -- Stage 1: Report Breakdown
        breakdown_date                 DATE               NOT NULL,
        shift                          NVARCHAR(30)       NULL,
        raised_at                      DATETIME2(0)       NOT NULL CONSTRAINT DF_moulds_breakdowns_raised_at DEFAULT (SYSDATETIME()),
        problem_description            NVARCHAR(MAX)      NOT NULL,
        priority                       NVARCHAR(20)       NOT NULL CONSTRAINT DF_moulds_breakdowns_priority DEFAULT (N'Medium'),
        complain_by                    NVARCHAR(150)      NOT NULL,
        raised_by_user_id              INT                NOT NULL,
        attended_by                    NVARCHAR(150)      NULL,
        assigned_engineer_id           INT                NULL,

        -- Stage 2: Resolve / Repair Update
        corrective_action              NVARCHAR(MAX)      NULL,
        root_cause                     NVARCHAR(MAX)      NULL,
        preventive_action              NVARCHAR(MAX)      NULL,
        maintenance_remarks            NVARCHAR(MAX)      NULL,
        handover_at                    DATETIME2(0)       NULL,
        mould_start_time               DATETIME2(0)       NULL,
        resolved_at                    DATETIME2(0)       NULL,
        resolved_by_user_id            INT                NULL,
        maintenance_incharge_sig       NVARCHAR(150)      NULL,

        -- Downtime & 45-Minute Moulds Closure / RCA Rule
        downtime_minutes               INT                NULL,
        category                       NVARCHAR(20)       NOT NULL CONSTRAINT DF_moulds_breakdowns_category DEFAULT (N'Minor'),
        requires_rca                   BIT                NOT NULL CONSTRAINT DF_moulds_breakdowns_requires_rca DEFAULT (0),

        -- Stage 3: Production Sign-Off & Closure
        production_incharge_sig        NVARCHAR(150)      NULL,
        actual_repair_completion_time  DATETIME2(0)       NULL,
        closed_by_user_id              INT                NULL,
        closed_at                      DATETIME2(0)       NULL,
        admin_remarks                  NVARCHAR(MAX)      NULL,

        -- Workflow Status, Soft-Delete & Audit Columns
        status                         NVARCHAR(40)       NOT NULL CONSTRAINT DF_moulds_breakdowns_status DEFAULT (N'Pending Engineer Update'),
        is_active                      BIT                NOT NULL CONSTRAINT DF_moulds_breakdowns_is_active DEFAULT (1),
        created_by                     INT                NULL,
        updated_by                     INT                NULL,
        created_at                     DATETIME2(0)       NOT NULL CONSTRAINT DF_moulds_breakdowns_created_at DEFAULT (SYSDATETIME()),
        updated_at                     DATETIME2(0)       NOT NULL CONSTRAINT DF_moulds_breakdowns_updated_at DEFAULT (SYSDATETIME()),

        CONSTRAINT PK_moulds_breakdowns PRIMARY KEY CLUSTERED (mould_breakdown_id ASC),
        CONSTRAINT UQ_moulds_breakdowns_code UNIQUE NONCLUSTERED (breakdown_code),

        CONSTRAINT FK_moulds_breakdowns_mould_id
            FOREIGN KEY (mould_id) REFERENCES dbo.moulds (mould_id)
            ON DELETE NO ACTION ON UPDATE NO ACTION,

        CONSTRAINT CHK_moulds_breakdowns_priority
            CHECK (priority IN (N'Critical', N'High', N'Medium', N'Low')),
        CONSTRAINT CHK_moulds_breakdowns_category
            CHECK (category IN (N'Minor', N'Major')),
        CONSTRAINT CHK_moulds_breakdowns_status
            CHECK (status IN (
                N'Pending Engineer Update',
                N'Pending Prod Eng Sign-off',
                N'Resolved',
                N'Pending RCA',
                N'Pending Admin Approval',
                N'Closed'
            )),
        CONSTRAINT CHK_moulds_breakdowns_downtime
            CHECK (downtime_minutes IS NULL OR downtime_minutes >= 0)
    );
END;
GO

IF OBJECT_ID(N'dbo.MachineList', N'U') IS NOT NULL
   AND NOT EXISTS (
       SELECT 1 FROM sys.foreign_keys
       WHERE name = N'FK_moulds_breakdowns_machine_id'
         AND parent_object_id = OBJECT_ID(N'dbo.moulds_breakdowns')
   )
BEGIN
    ALTER TABLE dbo.moulds_breakdowns
        ADD CONSTRAINT FK_moulds_breakdowns_machine_id
        FOREIGN KEY (machine_id) REFERENCES dbo.MachineList (MachineId)
        ON DELETE SET NULL ON UPDATE NO ACTION;
END;
GO

IF OBJECT_ID(N'dbo.users', N'U') IS NOT NULL
BEGIN
    IF NOT EXISTS (SELECT 1 FROM sys.foreign_keys WHERE name = N'FK_moulds_breakdowns_raised_by' AND parent_object_id = OBJECT_ID(N'dbo.moulds_breakdowns'))
        ALTER TABLE dbo.moulds_breakdowns ADD CONSTRAINT FK_moulds_breakdowns_raised_by FOREIGN KEY (raised_by_user_id) REFERENCES dbo.users (user_id) ON DELETE NO ACTION ON UPDATE NO ACTION;

    IF NOT EXISTS (SELECT 1 FROM sys.foreign_keys WHERE name = N'FK_moulds_breakdowns_assigned_engineer' AND parent_object_id = OBJECT_ID(N'dbo.moulds_breakdowns'))
        ALTER TABLE dbo.moulds_breakdowns ADD CONSTRAINT FK_moulds_breakdowns_assigned_engineer FOREIGN KEY (assigned_engineer_id) REFERENCES dbo.users (user_id) ON DELETE NO ACTION ON UPDATE NO ACTION;

    IF NOT EXISTS (SELECT 1 FROM sys.foreign_keys WHERE name = N'FK_moulds_breakdowns_resolved_by' AND parent_object_id = OBJECT_ID(N'dbo.moulds_breakdowns'))
        ALTER TABLE dbo.moulds_breakdowns ADD CONSTRAINT FK_moulds_breakdowns_resolved_by FOREIGN KEY (resolved_by_user_id) REFERENCES dbo.users (user_id) ON DELETE NO ACTION ON UPDATE NO ACTION;

    IF NOT EXISTS (SELECT 1 FROM sys.foreign_keys WHERE name = N'FK_moulds_breakdowns_closed_by' AND parent_object_id = OBJECT_ID(N'dbo.moulds_breakdowns'))
        ALTER TABLE dbo.moulds_breakdowns ADD CONSTRAINT FK_moulds_breakdowns_closed_by FOREIGN KEY (closed_by_user_id) REFERENCES dbo.users (user_id) ON DELETE NO ACTION ON UPDATE NO ACTION;

    IF NOT EXISTS (SELECT 1 FROM sys.foreign_keys WHERE name = N'FK_moulds_breakdowns_created_by' AND parent_object_id = OBJECT_ID(N'dbo.moulds_breakdowns'))
        ALTER TABLE dbo.moulds_breakdowns ADD CONSTRAINT FK_moulds_breakdowns_created_by FOREIGN KEY (created_by) REFERENCES dbo.users (user_id) ON DELETE NO ACTION ON UPDATE NO ACTION;

    IF NOT EXISTS (SELECT 1 FROM sys.foreign_keys WHERE name = N'FK_moulds_breakdowns_updated_by' AND parent_object_id = OBJECT_ID(N'dbo.moulds_breakdowns'))
        ALTER TABLE dbo.moulds_breakdowns ADD CONSTRAINT FK_moulds_breakdowns_updated_by FOREIGN KEY (updated_by) REFERENCES dbo.users (user_id) ON DELETE NO ACTION ON UPDATE NO ACTION;
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_moulds_breakdowns_active_status_date' AND object_id = OBJECT_ID(N'dbo.moulds_breakdowns'))
BEGIN
    CREATE NONCLUSTERED INDEX IX_moulds_breakdowns_active_status_date
        ON dbo.moulds_breakdowns (is_active ASC, status ASC, breakdown_date DESC, raised_at DESC);
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_moulds_breakdowns_mould' AND object_id = OBJECT_ID(N'dbo.moulds_breakdowns'))
BEGIN
    CREATE NONCLUSTERED INDEX IX_moulds_breakdowns_mould
        ON dbo.moulds_breakdowns (mould_id ASC, is_active ASC, raised_at DESC);
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_moulds_breakdowns_requires_rca' AND object_id = OBJECT_ID(N'dbo.moulds_breakdowns'))
BEGIN
    CREATE NONCLUSTERED INDEX IX_moulds_breakdowns_requires_rca
        ON dbo.moulds_breakdowns (requires_rca ASC, status ASC)
        WHERE requires_rca = 1 AND is_active = 1;
END;
GO

-- =============================================================================
-- 2. dbo.moulds_breakdown_spare_parts (idempotent)
-- =============================================================================
IF OBJECT_ID(N'dbo.moulds_breakdown_spare_parts', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.moulds_breakdown_spare_parts (
        usage_id            INT IDENTITY(1, 1) NOT NULL,
        mould_breakdown_id  INT                NOT NULL,
        PartId              INT                NOT NULL,
        quantity_used       INT                NOT NULL,
        used_by_user_id     INT                NULL,
        created_at          DATETIME2(0)       NOT NULL CONSTRAINT DF_moulds_breakdown_spare_parts_created_at DEFAULT (SYSDATETIME()),

        CONSTRAINT PK_moulds_breakdown_spare_parts PRIMARY KEY CLUSTERED (usage_id ASC),
        CONSTRAINT FK_moulds_breakdown_spare_parts_breakdown
            FOREIGN KEY (mould_breakdown_id) REFERENCES dbo.moulds_breakdowns (mould_breakdown_id)
            ON DELETE CASCADE ON UPDATE NO ACTION,
        CONSTRAINT FK_moulds_breakdown_spare_parts_PartId
            FOREIGN KEY (PartId) REFERENCES dbo.moulds_spare_parts (PartId)
            ON DELETE NO ACTION ON UPDATE NO ACTION,
        CONSTRAINT CHK_moulds_breakdown_spare_parts_qty
            CHECK (quantity_used > 0)
    );
END;
GO

IF OBJECT_ID(N'dbo.users', N'U') IS NOT NULL
   AND NOT EXISTS (
       SELECT 1 FROM sys.foreign_keys
       WHERE name = N'FK_moulds_breakdown_spare_parts_user'
         AND parent_object_id = OBJECT_ID(N'dbo.moulds_breakdown_spare_parts')
   )
BEGIN
    ALTER TABLE dbo.moulds_breakdown_spare_parts
        ADD CONSTRAINT FK_moulds_breakdown_spare_parts_user
        FOREIGN KEY (used_by_user_id) REFERENCES dbo.users (user_id)
        ON DELETE NO ACTION ON UPDATE NO ACTION;
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_moulds_breakdown_spare_parts_breakdown' AND object_id = OBJECT_ID(N'dbo.moulds_breakdown_spare_parts'))
BEGIN
    CREATE NONCLUSTERED INDEX IX_moulds_breakdown_spare_parts_breakdown
        ON dbo.moulds_breakdown_spare_parts (mould_breakdown_id ASC);
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_moulds_breakdown_spare_parts_PartId' AND object_id = OBJECT_ID(N'dbo.moulds_breakdown_spare_parts'))
BEGIN
    CREATE NONCLUSTERED INDEX IX_moulds_breakdown_spare_parts_PartId
        ON dbo.moulds_breakdown_spare_parts (PartId ASC);
END;
GO

-- =============================================================================
-- 3. Link dbo.moulds_spare_part_transactions(mould_breakdown_id) -> dbo.moulds_breakdowns
-- =============================================================================
IF OBJECT_ID(N'dbo.moulds_spare_part_transactions', N'U') IS NOT NULL
   AND OBJECT_ID(N'dbo.moulds_breakdowns', N'U') IS NOT NULL
   AND NOT EXISTS (
       SELECT 1
       FROM sys.foreign_keys
       WHERE name = N'FK_moulds_spare_part_transactions_breakdown'
         AND parent_object_id = OBJECT_ID(N'dbo.moulds_spare_part_transactions')
   )
BEGIN
    ALTER TABLE dbo.moulds_spare_part_transactions
        ADD CONSTRAINT FK_moulds_spare_part_transactions_breakdown
        FOREIGN KEY (mould_breakdown_id) REFERENCES dbo.moulds_breakdowns (mould_breakdown_id)
        ON DELETE SET NULL ON UPDATE NO ACTION;
END;
GO

PRINT N'Migration 007 completed: ensured dbo.moulds_breakdowns, dbo.moulds_breakdown_spare_parts, and transactions FK exist.';
GO
