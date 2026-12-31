/*
 * =============================================================================
 * Sanko Maintenance 4.0 — Moulds Preventive Maintenance Migration (010)
 * File: SankoMaintBackend/Scripts/010_create_moulds_pm.sql
 *
 * Scope:
 *   Creates isolated Moulds PM tables (3 frequencies: Daily, Quarterly, Yearly)
 *   without touching any Maintenance/Machine tables (dbo.Machine*, dbo.SpareParts, dbo.PM*):
 *     1. dbo.moulds_pm_schedules
 *     2. dbo.moulds_pm_checksheet_templates (left empty for future checkpoint seeding)
 *     3. dbo.moulds_pm_inspections
 *     4. dbo.moulds_pm_responses
 *     5. dbo.moulds_pm_spare_parts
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
    THROW 50094, N'Migration 010 aborted: prerequisite table dbo.moulds does not exist.', 1;
END;

IF OBJECT_ID(N'dbo.moulds_spare_parts', N'U') IS NULL
BEGIN
    THROW 50095, N'Migration 010 aborted: prerequisite table dbo.moulds_spare_parts does not exist.', 1;
END;
GO

-- =============================================================================
-- 1. dbo.moulds_pm_schedules (idempotent)
-- =============================================================================
IF OBJECT_ID(N'dbo.moulds_pm_schedules', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.moulds_pm_schedules (
        schedule_id     INT IDENTITY(1, 1) NOT NULL,
        pm_code         NVARCHAR(30)       NOT NULL,
        mould_id        INT                NOT NULL,
        frequency       NVARCHAR(20)       NOT NULL,
        scheduled_date  DATE               NOT NULL,
        status          NVARCHAR(30)       NOT NULL CONSTRAINT DF_moulds_pm_schedules_status DEFAULT (N'OPEN'),
        created_by      INT                NULL,
        is_active       BIT                NOT NULL CONSTRAINT DF_moulds_pm_schedules_is_active DEFAULT (1),
        created_at      DATETIME2(0)       NOT NULL CONSTRAINT DF_moulds_pm_schedules_created_at DEFAULT (SYSDATETIME()),
        updated_at      DATETIME2(0)       NOT NULL CONSTRAINT DF_moulds_pm_schedules_updated_at DEFAULT (SYSDATETIME()),

        CONSTRAINT PK_moulds_pm_schedules PRIMARY KEY CLUSTERED (schedule_id ASC),
        CONSTRAINT UQ_moulds_pm_schedules_code UNIQUE NONCLUSTERED (pm_code),
        CONSTRAINT FK_moulds_pm_schedules_mould
            FOREIGN KEY (mould_id) REFERENCES dbo.moulds (mould_id)
            ON DELETE NO ACTION ON UPDATE NO ACTION,
        CONSTRAINT CHK_moulds_pm_schedules_frequency
            CHECK (frequency IN (N'Daily', N'Quarterly', N'Yearly')),
        CONSTRAINT CHK_moulds_pm_schedules_status
            CHECK (status IN (
                N'OPEN',
                N'DRAFT',
                N'PENDING_ENGINEER_REVIEW',
                N'PENDING_ADMIN_APPROVAL',
                N'REJECTED_BY_ENGINEER',
                N'REJECTED_BY_ADMIN',
                N'CLOSED'
            ))
    );
END;
GO

IF OBJECT_ID(N'dbo.users', N'U') IS NOT NULL
   AND NOT EXISTS (
       SELECT 1 FROM sys.foreign_keys
       WHERE name = N'FK_moulds_pm_schedules_created_by'
         AND parent_object_id = OBJECT_ID(N'dbo.moulds_pm_schedules')
   )
BEGIN
    ALTER TABLE dbo.moulds_pm_schedules
        ADD CONSTRAINT FK_moulds_pm_schedules_created_by
        FOREIGN KEY (created_by) REFERENCES dbo.users (user_id)
        ON DELETE NO ACTION ON UPDATE NO ACTION;
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_moulds_pm_schedules_active_date' AND object_id = OBJECT_ID(N'dbo.moulds_pm_schedules'))
BEGIN
    CREATE NONCLUSTERED INDEX IX_moulds_pm_schedules_active_date
        ON dbo.moulds_pm_schedules (is_active ASC, frequency ASC, scheduled_date DESC);
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_moulds_pm_schedules_mould' AND object_id = OBJECT_ID(N'dbo.moulds_pm_schedules'))
BEGIN
    CREATE NONCLUSTERED INDEX IX_moulds_pm_schedules_mould
        ON dbo.moulds_pm_schedules (mould_id ASC, is_active ASC, scheduled_date DESC);
END;
GO

-- =============================================================================
-- 2. dbo.moulds_pm_checksheet_templates (idempotent — empty for now)
-- =============================================================================
IF OBJECT_ID(N'dbo.moulds_pm_checksheet_templates', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.moulds_pm_checksheet_templates (
        template_id      INT IDENTITY(1, 1) NOT NULL,
        frequency        NVARCHAR(20)       NOT NULL,
        sr_no            INT                NULL,
        area             NVARCHAR(150)      NULL,
        check_point      NVARCHAR(500)      NOT NULL,
        procedure_text   NVARCHAR(500)      NULL,
        checking_method  NVARCHAR(250)      NULL,
        specification    NVARCHAR(500)      NULL,
        reaction_plan    NVARCHAR(500)      NULL,
        input_type       NVARCHAR(20)       NOT NULL CONSTRAINT DF_moulds_pm_templates_input_type DEFAULT (N'OK_NG'),
        is_active        BIT                NOT NULL CONSTRAINT DF_moulds_pm_templates_is_active DEFAULT (1),

        CONSTRAINT PK_moulds_pm_checksheet_templates PRIMARY KEY CLUSTERED (template_id ASC),
        CONSTRAINT CHK_moulds_pm_templates_frequency
            CHECK (frequency IN (N'Daily', N'Quarterly', N'Yearly'))
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_moulds_pm_templates_freq' AND object_id = OBJECT_ID(N'dbo.moulds_pm_checksheet_templates'))
BEGIN
    CREATE NONCLUSTERED INDEX IX_moulds_pm_templates_freq
        ON dbo.moulds_pm_checksheet_templates (frequency ASC, is_active ASC, sr_no ASC);
END;
GO

-- =============================================================================
-- 3. dbo.moulds_pm_inspections (idempotent)
-- =============================================================================
IF OBJECT_ID(N'dbo.moulds_pm_inspections', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.moulds_pm_inspections (
        inspection_id      INT IDENTITY(1, 1) NOT NULL,
        schedule_id        INT                NOT NULL,
        mould_id           INT                NOT NULL,
        frequency          NVARCHAR(20)       NOT NULL,
        period_key         NVARCHAR(20)       NULL,
        status             NVARCHAR(30)       NOT NULL CONSTRAINT DF_moulds_pm_inspections_status DEFAULT (N'DRAFT'),
        inspection_date    DATE               NULL,
        start_time         NVARCHAR(20)       NULL,
        end_time           NVARCHAR(20)       NULL,
        observations       NVARCHAR(MAX)      NULL,
        rejection_remarks  NVARCHAR(MAX)      NULL,
        performed_by       INT                NULL,
        verified_by        INT                NULL,
        approved_by        INT                NULL,
        submitted_at       DATETIME2(0)       NULL,
        verified_at        DATETIME2(0)       NULL,
        approved_at        DATETIME2(0)       NULL,
        is_active          BIT                NOT NULL CONSTRAINT DF_moulds_pm_inspections_is_active DEFAULT (1),
        created_at         DATETIME2(0)       NOT NULL CONSTRAINT DF_moulds_pm_inspections_created_at DEFAULT (SYSDATETIME()),
        updated_at         DATETIME2(0)       NOT NULL CONSTRAINT DF_moulds_pm_inspections_updated_at DEFAULT (SYSDATETIME()),

        CONSTRAINT PK_moulds_pm_inspections PRIMARY KEY CLUSTERED (inspection_id ASC),
        CONSTRAINT FK_moulds_pm_inspections_schedule
            FOREIGN KEY (schedule_id) REFERENCES dbo.moulds_pm_schedules (schedule_id)
            ON DELETE NO ACTION ON UPDATE NO ACTION,
        CONSTRAINT FK_moulds_pm_inspections_mould
            FOREIGN KEY (mould_id) REFERENCES dbo.moulds (mould_id)
            ON DELETE NO ACTION ON UPDATE NO ACTION,
        CONSTRAINT CHK_moulds_pm_inspections_frequency
            CHECK (frequency IN (N'Daily', N'Quarterly', N'Yearly')),
        CONSTRAINT CHK_moulds_pm_inspections_status
            CHECK (status IN (
                N'OPEN',
                N'DRAFT',
                N'PENDING_ENGINEER_REVIEW',
                N'PENDING_ADMIN_APPROVAL',
                N'REJECTED_BY_ENGINEER',
                N'REJECTED_BY_ADMIN',
                N'CLOSED'
            ))
    );
END;
GO

IF OBJECT_ID(N'dbo.users', N'U') IS NOT NULL
BEGIN
    IF NOT EXISTS (SELECT 1 FROM sys.foreign_keys WHERE name = N'FK_moulds_pm_inspections_performed_by' AND parent_object_id = OBJECT_ID(N'dbo.moulds_pm_inspections'))
        ALTER TABLE dbo.moulds_pm_inspections ADD CONSTRAINT FK_moulds_pm_inspections_performed_by FOREIGN KEY (performed_by) REFERENCES dbo.users (user_id) ON DELETE NO ACTION ON UPDATE NO ACTION;

    IF NOT EXISTS (SELECT 1 FROM sys.foreign_keys WHERE name = N'FK_moulds_pm_inspections_verified_by' AND parent_object_id = OBJECT_ID(N'dbo.moulds_pm_inspections'))
        ALTER TABLE dbo.moulds_pm_inspections ADD CONSTRAINT FK_moulds_pm_inspections_verified_by FOREIGN KEY (verified_by) REFERENCES dbo.users (user_id) ON DELETE NO ACTION ON UPDATE NO ACTION;

    IF NOT EXISTS (SELECT 1 FROM sys.foreign_keys WHERE name = N'FK_moulds_pm_inspections_approved_by' AND parent_object_id = OBJECT_ID(N'dbo.moulds_pm_inspections'))
        ALTER TABLE dbo.moulds_pm_inspections ADD CONSTRAINT FK_moulds_pm_inspections_approved_by FOREIGN KEY (approved_by) REFERENCES dbo.users (user_id) ON DELETE NO ACTION ON UPDATE NO ACTION;
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_moulds_pm_inspections_schedule' AND object_id = OBJECT_ID(N'dbo.moulds_pm_inspections'))
BEGIN
    CREATE NONCLUSTERED INDEX IX_moulds_pm_inspections_schedule
        ON dbo.moulds_pm_inspections (schedule_id ASC, is_active ASC, period_key ASC);
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_moulds_pm_inspections_mould_status' AND object_id = OBJECT_ID(N'dbo.moulds_pm_inspections'))
BEGIN
    CREATE NONCLUSTERED INDEX IX_moulds_pm_inspections_mould_status
        ON dbo.moulds_pm_inspections (mould_id ASC, status ASC, inspection_date DESC);
END;
GO

-- =============================================================================
-- 4. dbo.moulds_pm_responses (idempotent)
-- =============================================================================
IF OBJECT_ID(N'dbo.moulds_pm_responses', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.moulds_pm_responses (
        response_id    INT IDENTITY(1, 1) NOT NULL,
        inspection_id  INT                NOT NULL,
        template_id    INT                NULL,
        day_number     TINYINT            NULL,
        observation    NVARCHAR(500)      NULL,
        judge          NVARCHAR(20)       NULL,
        action_taken   NVARCHAR(500)      NULL,
        decision       NVARCHAR(20)       NULL,

        CONSTRAINT PK_moulds_pm_responses PRIMARY KEY CLUSTERED (response_id ASC),
        CONSTRAINT FK_moulds_pm_responses_inspection
            FOREIGN KEY (inspection_id) REFERENCES dbo.moulds_pm_inspections (inspection_id)
            ON DELETE CASCADE ON UPDATE NO ACTION,
        CONSTRAINT FK_moulds_pm_responses_template
            FOREIGN KEY (template_id) REFERENCES dbo.moulds_pm_checksheet_templates (template_id)
            ON DELETE NO ACTION ON UPDATE NO ACTION,
        CONSTRAINT CHK_moulds_pm_responses_day
            CHECK (day_number IS NULL OR (day_number >= 1 AND day_number <= 31))
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_moulds_pm_responses_inspection' AND object_id = OBJECT_ID(N'dbo.moulds_pm_responses'))
BEGIN
    CREATE NONCLUSTERED INDEX IX_moulds_pm_responses_inspection
        ON dbo.moulds_pm_responses (inspection_id ASC, day_number ASC);
END;
GO

-- =============================================================================
-- 5. dbo.moulds_pm_spare_parts (idempotent)
-- =============================================================================
IF OBJECT_ID(N'dbo.moulds_pm_spare_parts', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.moulds_pm_spare_parts (
        pm_spare_id    INT IDENTITY(1, 1) NOT NULL,
        inspection_id  INT                NOT NULL,
        part_id        INT                NOT NULL,
        quantity_used  DECIMAL(10, 2)     NOT NULL,
        day_number     TINYINT            NULL,

        CONSTRAINT PK_moulds_pm_spare_parts PRIMARY KEY CLUSTERED (pm_spare_id ASC),
        CONSTRAINT FK_moulds_pm_spare_parts_inspection
            FOREIGN KEY (inspection_id) REFERENCES dbo.moulds_pm_inspections (inspection_id)
            ON DELETE CASCADE ON UPDATE NO ACTION,
        CONSTRAINT FK_moulds_pm_spare_parts_part
            FOREIGN KEY (part_id) REFERENCES dbo.moulds_spare_parts (PartId)
            ON DELETE NO ACTION ON UPDATE NO ACTION,
        CONSTRAINT CHK_moulds_pm_spare_parts_qty
            CHECK (quantity_used > 0),
        CONSTRAINT CHK_moulds_pm_spare_parts_day
            CHECK (day_number IS NULL OR (day_number >= 1 AND day_number <= 31))
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_moulds_pm_spare_parts_inspection' AND object_id = OBJECT_ID(N'dbo.moulds_pm_spare_parts'))
BEGIN
    CREATE NONCLUSTERED INDEX IX_moulds_pm_spare_parts_inspection
        ON dbo.moulds_pm_spare_parts (inspection_id ASC, day_number ASC);
END;
GO
