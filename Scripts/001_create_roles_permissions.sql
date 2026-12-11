-- =============================================================================
-- Sanko Maintenance 4.0 — Database Migration (001)
-- File: SankoBackend/sql/migrations/fresh_database/001_create_roles_permissions.sql
--
-- Scope:
--   Creates RBAC core tables safely in dependency order (skips if already exists):
--     1. dbo.roles
--     2. dbo.permissions
--     3. dbo.role_permissions
-- =============================================================================
USE SankoMainDB;
GO
SET NOCOUNT ON;
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
SET XACT_ABORT ON;
BEGIN TRY BEGIN TRANSACTION;
-- =========================================================================
-- 1. dbo.roles
-- =========================================================================
IF OBJECT_ID(N'dbo.roles', N'U') IS NULL BEGIN CREATE TABLE dbo.roles (
    role_id INT IDENTITY(1, 1) NOT NULL,
    role_name NVARCHAR(50) NOT NULL,
    description NVARCHAR(300) NULL,
    is_default BIT NOT NULL CONSTRAINT DF_roles_is_default DEFAULT (0),
    is_protected BIT NOT NULL CONSTRAINT DF_roles_is_protected DEFAULT (0),
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_roles_created_at DEFAULT (SYSDATETIME()),
    updated_at DATETIME2(0) NOT NULL CONSTRAINT DF_roles_updated_at DEFAULT (SYSDATETIME()),
    CONSTRAINT PK_roles PRIMARY KEY CLUSTERED (role_id),
    CONSTRAINT UQ_roles_role_name UNIQUE NONCLUSTERED (role_name)
);
PRINT N'Created table: dbo.roles';
END
ELSE BEGIN PRINT N'Skipped: dbo.roles already exists.';
END;
-- =========================================================================
-- 2. dbo.permissions
-- =========================================================================
IF OBJECT_ID(N'dbo.permissions', N'U') IS NULL BEGIN CREATE TABLE dbo.permissions (
    permission_key NVARCHAR(80) NOT NULL,
    module_id NVARCHAR(50) NOT NULL,
    module_name NVARCHAR(80) NOT NULL,
    label NVARCHAR(100) NOT NULL,
    display_order INT NOT NULL CONSTRAINT DF_permissions_display_order DEFAULT (0),
    CONSTRAINT PK_permissions PRIMARY KEY CLUSTERED (permission_key)
);
PRINT N'Created table: dbo.permissions';
END
ELSE BEGIN PRINT N'Skipped: dbo.permissions already exists.';
END;
-- =========================================================================
-- 3. dbo.role_permissions
--    UQ_role_permissions_pair (role_id, permission_key) covers role_id lookups.
-- =========================================================================
IF OBJECT_ID(N'dbo.role_permissions', N'U') IS NULL BEGIN CREATE TABLE dbo.role_permissions (
    role_permission_id INT IDENTITY(1, 1) NOT NULL,
    role_id INT NOT NULL,
    permission_key NVARCHAR(80) NOT NULL,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_role_permissions_created_at DEFAULT (SYSDATETIME()),
    CONSTRAINT PK_role_permissions PRIMARY KEY CLUSTERED (role_permission_id),
    CONSTRAINT UQ_role_permissions_pair UNIQUE NONCLUSTERED (role_id, permission_key),
    CONSTRAINT FK_role_permissions_role FOREIGN KEY (role_id) REFERENCES dbo.roles (role_id) ON DELETE CASCADE ON UPDATE NO ACTION,
    CONSTRAINT FK_role_permissions_perm FOREIGN KEY (permission_key) REFERENCES dbo.permissions (permission_key) ON DELETE CASCADE ON UPDATE CASCADE
);
PRINT N'Created table: dbo.role_permissions';
END
ELSE BEGIN PRINT N'Skipped: dbo.role_permissions already exists.';
END;
COMMIT TRANSACTION;
PRINT N'Migration 001 completed successfully.';
END TRY BEGIN CATCH IF XACT_STATE() <> 0 ROLLBACK TRANSACTION;
THROW;
END CATCH;
GO