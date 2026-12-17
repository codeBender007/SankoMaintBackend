-- =============================================================================
-- Sanko Maintenance 4.0 — Machine Breakdowns Migration (003)
-- File: SankoMaintBackend/Scripts/003_create_machine_breakdowns.sql
--
-- Scope:
--   Creates dbo.MachineBreakdowns for the 3-stage Breakdown Call Slip workflow
--   (DO.NO- STD / TR / F07):
--     Stage 1 — Raise Breakdown (Production Engineer)
--     Stage 2 — Resolve / Repair Update (Maintenance Engineer) + downtime calc
--     Stage 3 — 30-Minute Closure Rule (<= 30 mins direct close by raising
--               Production Engineer; > 30 mins flagged requires_rca = 1 / Pending RCA)
--
-- Prerequisites:
--   - dbo.MachineList (PK: MachineId)
--   - dbo.SubMachineList (PK: SubMachineId)
--   - dbo.users (PK: user_id)
-- =============================================================================

USE SankoMainDB;
GO

SET NOCOUNT ON;
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
SET XACT_ABORT ON;

IF OBJECT_ID(N'dbo.MachineList', N'U') IS NULL
BEGIN
    THROW 50020, N'Migration 003 aborted: prerequisite table dbo.MachineList does not exist.', 1;
END;

IF OBJECT_ID(N'dbo.SubMachineList', N'U') IS NULL
BEGIN
    THROW 50021, N'Migration 003 aborted: prerequisite table dbo.SubMachineList does not exist.', 1;
END;

IF OBJECT_ID(N'dbo.users', N'U') IS NULL
BEGIN
    THROW 50022, N'Migration 003 aborted: prerequisite table dbo.users does not exist.', 1;
END;

IF OBJECT_ID(N'dbo.MachineBreakdowns', N'U') IS NOT NULL
BEGIN
    PRINT N'Migration 003 skipped: dbo.MachineBreakdowns already exists.';
    RETURN;
END;

BEGIN TRY
    BEGIN TRANSACTION;

    CREATE TABLE dbo.MachineBreakdowns (
        breakdown_id                   INT IDENTITY(1, 1) NOT NULL,
        breakdown_code                 NVARCHAR(30)       NOT NULL,

        -- Linked Machine & optional Auxiliary Sub-Machine
        machine_id                     INT                NOT NULL,
        sub_machine_id                 INT                NULL,
        machine_name_no                NVARCHAR(450)      NULL,

        -- Stage 1: Raise Breakdown (Production Engineer)
        breakdown_date                 DATE               NOT NULL,
        raised_at                      DATETIME2(0)       NOT NULL CONSTRAINT DF_MachineBreakdowns_raised_at DEFAULT (SYSDATETIME()),
        problem_description            NVARCHAR(MAX)      NOT NULL,
        priority                       NVARCHAR(20)       NOT NULL CONSTRAINT DF_MachineBreakdowns_priority DEFAULT (N'Medium'),
        complain_by                    NVARCHAR(150)      NOT NULL,
        raised_by_user_id              INT                NOT NULL,
        attended_by                    NVARCHAR(150)      NULL,
        assigned_engineer_id           INT                NULL,

        -- Stage 2: Resolve / Repair Update (Maintenance Engineer)
        corrective_action              NVARCHAR(MAX)      NULL,
        root_cause                     NVARCHAR(MAX)      NULL,
        maintenance_remarks            NVARCHAR(MAX)      NULL,
        handover_at                    DATETIME2(0)       NULL,
        resolved_at                    DATETIME2(0)       NULL,
        resolved_by_user_id            INT                NULL,
        maintenance_incharge_sig       NVARCHAR(150)      NULL,

        -- Downtime & 30-Minute Closure / RCA Rule
        downtime_minutes               INT                NULL,
        category                       NVARCHAR(20)       NOT NULL CONSTRAINT DF_MachineBreakdowns_category DEFAULT (N'Minor'),
        requires_rca                   BIT                NOT NULL CONSTRAINT DF_MachineBreakdowns_requires_rca DEFAULT (0),

        -- Stage 3: Production Sign-Off & Closure
        production_incharge_sig        NVARCHAR(150)      NULL,
        actual_repair_completion_time  DATETIME2(0)       NULL,
        closed_by_user_id              INT                NULL,
        closed_at                      DATETIME2(0)       NULL,
        admin_remarks                  NVARCHAR(MAX)      NULL,

        -- Workflow Status & Audit Timestamps
        status                         NVARCHAR(40)       NOT NULL CONSTRAINT DF_MachineBreakdowns_status DEFAULT (N'Pending Engineer Update'),
        created_at                     DATETIME2(0)       NOT NULL CONSTRAINT DF_MachineBreakdowns_created_at DEFAULT (SYSDATETIME()),
        updated_at                     DATETIME2(0)       NOT NULL CONSTRAINT DF_MachineBreakdowns_updated_at DEFAULT (SYSDATETIME()),

        CONSTRAINT PK_MachineBreakdowns PRIMARY KEY CLUSTERED (breakdown_id),
        CONSTRAINT UQ_MachineBreakdowns_code UNIQUE NONCLUSTERED (breakdown_code),

        -- Foreign Keys (NO ACTION on dbo.users FKs to avoid multiple cascade paths in MSSQL)
        CONSTRAINT FK_MachineBreakdowns_MachineList
            FOREIGN KEY (machine_id) REFERENCES dbo.MachineList (MachineId)
            ON DELETE NO ACTION ON UPDATE NO ACTION,
        CONSTRAINT FK_MachineBreakdowns_SubMachineList
            FOREIGN KEY (sub_machine_id) REFERENCES dbo.SubMachineList (SubMachineId)
            ON DELETE SET NULL ON UPDATE NO ACTION,
        CONSTRAINT FK_MachineBreakdowns_RaisedBy
            FOREIGN KEY (raised_by_user_id) REFERENCES dbo.users (user_id)
            ON DELETE NO ACTION ON UPDATE NO ACTION,
        CONSTRAINT FK_MachineBreakdowns_AssignedEngineer
            FOREIGN KEY (assigned_engineer_id) REFERENCES dbo.users (user_id)
            ON DELETE NO ACTION ON UPDATE NO ACTION,
        CONSTRAINT FK_MachineBreakdowns_ResolvedBy
            FOREIGN KEY (resolved_by_user_id) REFERENCES dbo.users (user_id)
            ON DELETE NO ACTION ON UPDATE NO ACTION,
        CONSTRAINT FK_MachineBreakdowns_ClosedBy
            FOREIGN KEY (closed_by_user_id) REFERENCES dbo.users (user_id)
            ON DELETE NO ACTION ON UPDATE NO ACTION,

        -- Domain Constraints
        CONSTRAINT CHK_MachineBreakdowns_priority
            CHECK (priority IN (N'Critical', N'High', N'Medium', N'Low')),
        CONSTRAINT CHK_MachineBreakdowns_category
            CHECK (category IN (N'Minor', N'Major')),
        CONSTRAINT CHK_MachineBreakdowns_status
            CHECK (status IN (
                N'Pending Engineer Update',
                N'Pending Prod Eng Sign-off',
                N'Resolved',
                N'Pending RCA',
                N'Pending Admin Approval',
                N'Closed'
            )),
        CONSTRAINT CHK_MachineBreakdowns_downtime
            CHECK (downtime_minutes IS NULL OR downtime_minutes >= 0)
    );

    -- Query & Filter Indexes
    CREATE NONCLUSTERED INDEX IX_MachineBreakdowns_status_date
        ON dbo.MachineBreakdowns (status, breakdown_date DESC, raised_at DESC);

    CREATE NONCLUSTERED INDEX IX_MachineBreakdowns_machine
        ON dbo.MachineBreakdowns (machine_id, sub_machine_id, raised_at DESC);

    CREATE NONCLUSTERED INDEX IX_MachineBreakdowns_users
        ON dbo.MachineBreakdowns (raised_by_user_id, resolved_by_user_id, assigned_engineer_id);

    CREATE NONCLUSTERED INDEX IX_MachineBreakdowns_requires_rca
        ON dbo.MachineBreakdowns (requires_rca, status)
        WHERE requires_rca = 1;

    COMMIT TRANSACTION;
    PRINT N'Migration 003 completed: created dbo.MachineBreakdowns and indexes.';
END TRY
BEGIN CATCH
    IF XACT_STATE() <> 0
        ROLLBACK TRANSACTION;
    THROW;
END CATCH;
GO
