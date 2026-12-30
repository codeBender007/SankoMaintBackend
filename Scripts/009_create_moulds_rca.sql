/*
 * =============================================================================
 * Sanko Maintenance 4.0 — Moulds RCA Tables Migration (009 — Phase 1B)
 * File: SankoMaintBackend/Scripts/009_create_moulds_rca.sql
 *
 * Scope:
 *   Creates isolated Moulds RCA (STD/QA/F13) tables without touching any
 *   Maintenance/Machine tables (dbo.Machine*, dbo.SpareParts):
 *     1. dbo.moulds_rca
 *     2. dbo.moulds_rca_immediate_actions
 *     3. dbo.moulds_rca_why_analysis
 *     4. dbo.moulds_rca_capa_actions
 *     5. dbo.moulds_rca_document_checks
 *     6. dbo.moulds_rca_revisions
 *
 * Prerequisites:
 *   - dbo.users (PK: user_id)
 *   - dbo.moulds (PK: mould_id) — from 006_create_moulds_table.sql
 *   - dbo.moulds_breakdowns (PK: mould_breakdown_id) — from 007_create_moulds_breakdowns.sql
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
    THROW 50092, N'Migration 009 aborted: prerequisite table dbo.moulds does not exist.', 1;
END;

IF OBJECT_ID(N'dbo.moulds_breakdowns', N'U') IS NULL
BEGIN
    THROW 50093, N'Migration 009 aborted: prerequisite table dbo.moulds_breakdowns does not exist.', 1;
END;
GO

-- =============================================================================
-- 1. dbo.moulds_rca (idempotent)
-- =============================================================================
IF OBJECT_ID(N'dbo.moulds_rca', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.moulds_rca (
        mould_rca_id             INT IDENTITY(1, 1) NOT NULL,
        rca_code                 NVARCHAR(30)       NOT NULL,
        mould_breakdown_id       INT                NOT NULL,
        mould_id                 INT                NOT NULL,

        -- Document Header Metadata (STD/QA/F13)
        doc_no                   NVARCHAR(50)       NOT NULL CONSTRAINT DF_moulds_rca_doc_no DEFAULT (N'STD/QA/F13'),
        rev_no                   NVARCHAR(20)       NOT NULL CONSTRAINT DF_moulds_rca_rev_no DEFAULT (N'01'),
        rev_date                 DATE               NULL,

        -- Problem Details
        problem_description      NVARCHAR(MAX)      NOT NULL,
        root_cause               NVARCHAR(MAX)      NULL,
        date_of_occurrence       DATE               NOT NULL,
        found_at                 NVARCHAR(30)       NOT NULL CONSTRAINT DF_moulds_rca_found_at DEFAULT (N'INPROCESS'),
        found_at_other           NVARCHAR(200)      NULL,
        team_members             NVARCHAR(MAX)      NULL,

        -- Cloudinary Problem Sketch / Photo
        problem_image_url        NVARCHAR(1000)     NULL,
        problem_image_public_id  NVARCHAR(300)      NULL,

        -- Effectiveness Check & Horizontal Deployment
        effectiveness_month_1    NVARCHAR(MAX)      NULL,
        effectiveness_month_2    NVARCHAR(MAX)      NULL,
        effectiveness_month_3    NVARCHAR(MAX)      NULL,
        horizontal_deployment    NVARCHAR(MAX)      NULL,

        -- Workflow Status & Sign-offs
        status                   NVARCHAR(30)       NOT NULL CONSTRAINT DF_moulds_rca_status DEFAULT (N'DRAFT'),
        prepared_by_user_id      INT                NOT NULL,
        prepared_by_name         NVARCHAR(150)      NULL,
        prepared_at              DATETIME2(0)       NOT NULL CONSTRAINT DF_moulds_rca_prepared_at DEFAULT (SYSDATETIME()),

        verified_by_user_id      INT                NULL,
        verified_by_name         NVARCHAR(150)      NULL,
        verified_at              DATETIME2(0)       NULL,

        approved_by_user_id      INT                NULL,
        approved_by_name         NVARCHAR(150)      NULL,
        approved_at              DATETIME2(0)       NULL,

        closed_by_user_id        INT                NULL,
        closed_at                DATETIME2(0)       NULL,

        rejection_reason         NVARCHAR(MAX)      NULL,
        admin_remarks            NVARCHAR(MAX)      NULL,

        -- Soft-Delete & Audit Columns
        is_active                BIT                NOT NULL CONSTRAINT DF_moulds_rca_is_active DEFAULT (1),
        created_by               INT                NULL,
        updated_by               INT                NULL,
        created_at               DATETIME2(0)       NOT NULL CONSTRAINT DF_moulds_rca_created_at DEFAULT (SYSDATETIME()),
        updated_at               DATETIME2(0)       NOT NULL CONSTRAINT DF_moulds_rca_updated_at DEFAULT (SYSDATETIME()),

        CONSTRAINT PK_moulds_rca PRIMARY KEY CLUSTERED (mould_rca_id ASC),
        CONSTRAINT UQ_moulds_rca_code UNIQUE NONCLUSTERED (rca_code),
        CONSTRAINT UQ_moulds_rca_breakdown UNIQUE NONCLUSTERED (mould_breakdown_id),

        CONSTRAINT FK_moulds_rca_breakdown
            FOREIGN KEY (mould_breakdown_id) REFERENCES dbo.moulds_breakdowns (mould_breakdown_id)
            ON DELETE NO ACTION ON UPDATE NO ACTION,
        CONSTRAINT FK_moulds_rca_mould
            FOREIGN KEY (mould_id) REFERENCES dbo.moulds (mould_id)
            ON DELETE NO ACTION ON UPDATE NO ACTION,

        CONSTRAINT CHK_moulds_rca_found_at
            CHECK (found_at IN (N'INCOMING', N'INPROCESS', N'FINAL', N'CUSTOMER', N'OTHERS')),
        CONSTRAINT CHK_moulds_rca_status
            CHECK (status IN (N'DRAFT', N'PENDING_REVIEW', N'OPEN', N'REJECTED', N'CLOSED'))
    );
END;
GO

IF OBJECT_ID(N'dbo.users', N'U') IS NOT NULL
BEGIN
    IF NOT EXISTS (SELECT 1 FROM sys.foreign_keys WHERE name = N'FK_moulds_rca_prepared_by' AND parent_object_id = OBJECT_ID(N'dbo.moulds_rca'))
        ALTER TABLE dbo.moulds_rca ADD CONSTRAINT FK_moulds_rca_prepared_by FOREIGN KEY (prepared_by_user_id) REFERENCES dbo.users (user_id) ON DELETE NO ACTION ON UPDATE NO ACTION;

    IF NOT EXISTS (SELECT 1 FROM sys.foreign_keys WHERE name = N'FK_moulds_rca_verified_by' AND parent_object_id = OBJECT_ID(N'dbo.moulds_rca'))
        ALTER TABLE dbo.moulds_rca ADD CONSTRAINT FK_moulds_rca_verified_by FOREIGN KEY (verified_by_user_id) REFERENCES dbo.users (user_id) ON DELETE NO ACTION ON UPDATE NO ACTION;

    IF NOT EXISTS (SELECT 1 FROM sys.foreign_keys WHERE name = N'FK_moulds_rca_approved_by' AND parent_object_id = OBJECT_ID(N'dbo.moulds_rca'))
        ALTER TABLE dbo.moulds_rca ADD CONSTRAINT FK_moulds_rca_approved_by FOREIGN KEY (approved_by_user_id) REFERENCES dbo.users (user_id) ON DELETE NO ACTION ON UPDATE NO ACTION;

    IF NOT EXISTS (SELECT 1 FROM sys.foreign_keys WHERE name = N'FK_moulds_rca_closed_by' AND parent_object_id = OBJECT_ID(N'dbo.moulds_rca'))
        ALTER TABLE dbo.moulds_rca ADD CONSTRAINT FK_moulds_rca_closed_by FOREIGN KEY (closed_by_user_id) REFERENCES dbo.users (user_id) ON DELETE NO ACTION ON UPDATE NO ACTION;

    IF NOT EXISTS (SELECT 1 FROM sys.foreign_keys WHERE name = N'FK_moulds_rca_created_by' AND parent_object_id = OBJECT_ID(N'dbo.moulds_rca'))
        ALTER TABLE dbo.moulds_rca ADD CONSTRAINT FK_moulds_rca_created_by FOREIGN KEY (created_by) REFERENCES dbo.users (user_id) ON DELETE NO ACTION ON UPDATE NO ACTION;

    IF NOT EXISTS (SELECT 1 FROM sys.foreign_keys WHERE name = N'FK_moulds_rca_updated_by' AND parent_object_id = OBJECT_ID(N'dbo.moulds_rca'))
        ALTER TABLE dbo.moulds_rca ADD CONSTRAINT FK_moulds_rca_updated_by FOREIGN KEY (updated_by) REFERENCES dbo.users (user_id) ON DELETE NO ACTION ON UPDATE NO ACTION;
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_moulds_rca_active_status' AND object_id = OBJECT_ID(N'dbo.moulds_rca'))
BEGIN
    CREATE NONCLUSTERED INDEX IX_moulds_rca_active_status
        ON dbo.moulds_rca (is_active ASC, status ASC, created_at DESC);
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_moulds_rca_mould' AND object_id = OBJECT_ID(N'dbo.moulds_rca'))
BEGIN
    CREATE NONCLUSTERED INDEX IX_moulds_rca_mould
        ON dbo.moulds_rca (mould_id ASC, is_active ASC, date_of_occurrence DESC);
END;
GO

-- =============================================================================
-- 2. dbo.moulds_rca_immediate_actions (idempotent)
-- =============================================================================
IF OBJECT_ID(N'dbo.moulds_rca_immediate_actions', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.moulds_rca_immediate_actions (
        action_id         INT IDENTITY(1, 1) NOT NULL,
        mould_rca_id      INT                NOT NULL,
        s_no              INT                NOT NULL,
        immediate_action  NVARCHAR(MAX)      NOT NULL,
        responsibility    NVARCHAR(150)      NULL,
        action_date       DATE               NULL,
        created_at        DATETIME2(0)       NOT NULL CONSTRAINT DF_moulds_rca_imm_created_at DEFAULT (SYSDATETIME()),

        CONSTRAINT PK_moulds_rca_immediate_actions PRIMARY KEY CLUSTERED (action_id ASC),
        CONSTRAINT FK_moulds_rca_immediate_actions_rca
            FOREIGN KEY (mould_rca_id) REFERENCES dbo.moulds_rca (mould_rca_id)
            ON DELETE CASCADE ON UPDATE NO ACTION
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_moulds_rca_immediate_actions_rca' AND object_id = OBJECT_ID(N'dbo.moulds_rca_immediate_actions'))
BEGIN
    CREATE NONCLUSTERED INDEX IX_moulds_rca_immediate_actions_rca
        ON dbo.moulds_rca_immediate_actions (mould_rca_id ASC, s_no ASC);
END;
GO

-- =============================================================================
-- 3. dbo.moulds_rca_why_analysis (idempotent)
-- =============================================================================
IF OBJECT_ID(N'dbo.moulds_rca_why_analysis', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.moulds_rca_why_analysis (
        why_id         INT IDENTITY(1, 1) NOT NULL,
        mould_rca_id   INT                NOT NULL,
        analysis_type  NVARCHAR(20)       NOT NULL,
        why_level      INT                NOT NULL,
        reason_text    NVARCHAR(MAX)      NULL,

        CONSTRAINT PK_moulds_rca_why_analysis PRIMARY KEY CLUSTERED (why_id ASC),
        CONSTRAINT FK_moulds_rca_why_analysis_rca
            FOREIGN KEY (mould_rca_id) REFERENCES dbo.moulds_rca (mould_rca_id)
            ON DELETE CASCADE ON UPDATE NO ACTION,
        CONSTRAINT CHK_moulds_rca_why_type
            CHECK (analysis_type IN (N'OCCURRENCE', N'OUTFLOW')),
        CONSTRAINT CHK_moulds_rca_why_level
            CHECK (why_level >= 1 AND why_level <= 5),
        CONSTRAINT UQ_moulds_rca_why_level
            UNIQUE NONCLUSTERED (mould_rca_id ASC, analysis_type ASC, why_level ASC)
    );
END;
GO

-- =============================================================================
-- 4. dbo.moulds_rca_capa_actions (idempotent)
-- =============================================================================
IF OBJECT_ID(N'dbo.moulds_rca_capa_actions', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.moulds_rca_capa_actions (
        capa_id           INT IDENTITY(1, 1) NOT NULL,
        mould_rca_id      INT                NOT NULL,
        s_no              INT                NOT NULL,
        capa_description  NVARCHAR(MAX)      NOT NULL,
        responsibility    NVARCHAR(150)      NULL,
        target_date       DATE               NULL,
        created_at        DATETIME2(0)       NOT NULL CONSTRAINT DF_moulds_rca_capa_created_at DEFAULT (SYSDATETIME()),

        CONSTRAINT PK_moulds_rca_capa_actions PRIMARY KEY CLUSTERED (capa_id ASC),
        CONSTRAINT FK_moulds_rca_capa_actions_rca
            FOREIGN KEY (mould_rca_id) REFERENCES dbo.moulds_rca (mould_rca_id)
            ON DELETE CASCADE ON UPDATE NO ACTION
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_moulds_rca_capa_actions_rca' AND object_id = OBJECT_ID(N'dbo.moulds_rca_capa_actions'))
BEGIN
    CREATE NONCLUSTERED INDEX IX_moulds_rca_capa_actions_rca
        ON dbo.moulds_rca_capa_actions (mould_rca_id ASC, s_no ASC);
END;
GO

-- =============================================================================
-- 5. dbo.moulds_rca_document_checks (idempotent)
-- =============================================================================
IF OBJECT_ID(N'dbo.moulds_rca_document_checks', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.moulds_rca_document_checks (
        doc_check_id          INT IDENTITY(1, 1) NOT NULL,
        mould_rca_id          INT                NOT NULL,
        document_name         NVARCHAR(100)      NOT NULL,
        standardization_desc  NVARCHAR(MAX)      NULL,
        target_date           DATE               NULL,
        status                NVARCHAR(30)       NOT NULL CONSTRAINT DF_moulds_rca_doc_status DEFAULT (N'OPEN'),

        CONSTRAINT PK_moulds_rca_document_checks PRIMARY KEY CLUSTERED (doc_check_id ASC),
        CONSTRAINT FK_moulds_rca_document_checks_rca
            FOREIGN KEY (mould_rca_id) REFERENCES dbo.moulds_rca (mould_rca_id)
            ON DELETE CASCADE ON UPDATE NO ACTION,
        CONSTRAINT CHK_moulds_rca_doc_status
            CHECK (status IN (N'OPEN', N'CLOSED', N'NA'))
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_moulds_rca_document_checks_rca' AND object_id = OBJECT_ID(N'dbo.moulds_rca_document_checks'))
BEGIN
    CREATE NONCLUSTERED INDEX IX_moulds_rca_document_checks_rca
        ON dbo.moulds_rca_document_checks (mould_rca_id ASC);
END;
GO

-- =============================================================================
-- 6. dbo.moulds_rca_revisions (idempotent)
-- =============================================================================
IF OBJECT_ID(N'dbo.moulds_rca_revisions', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.moulds_rca_revisions (
        revision_id       INT IDENTITY(1, 1) NOT NULL,
        mould_rca_id      INT                NOT NULL,
        revision_no       NVARCHAR(20)       NOT NULL,
        revision_details  NVARCHAR(MAX)      NOT NULL,
        revision_date     DATE               NOT NULL,
        revised_by        NVARCHAR(150)      NULL,
        approved_by       NVARCHAR(150)      NULL,

        CONSTRAINT PK_moulds_rca_revisions PRIMARY KEY CLUSTERED (revision_id ASC),
        CONSTRAINT FK_moulds_rca_revisions_rca
            FOREIGN KEY (mould_rca_id) REFERENCES dbo.moulds_rca (mould_rca_id)
            ON DELETE CASCADE ON UPDATE NO ACTION
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_moulds_rca_revisions_rca' AND object_id = OBJECT_ID(N'dbo.moulds_rca_revisions'))
BEGIN
    CREATE NONCLUSTERED INDEX IX_moulds_rca_revisions_rca
        ON dbo.moulds_rca_revisions (mould_rca_id ASC);
END;
GO
