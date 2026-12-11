-- =============================================================================
-- Sanko Maintenance 4.0 — Fresh Database Migration (002)
-- File: SankoBackend/sql/migrations/fresh_database/002_create_users.sql
--
-- Scope (Fresh Empty Database Only):
--   Creates dbo.users and its indexes:
--     - UX_users_email_notnull (filtered unique index on email IS NOT NULL)
--     - IX_users_role_status   (nonclustered index on role_id, status)
--
-- Prerequisites:
--   - 001_create_roles_permissions.sql has been executed (dbo.roles must exist).
--   - dbo.users does not already exist.
-- =============================================================================
USE SankoMainDB;
GO
SET NOCOUNT ON;
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
SET XACT_ABORT ON;
IF OBJECT_ID(N'dbo.roles', N'U') IS NULL BEGIN THROW 50002,
N'Migration 002 aborted: prerequisite table dbo.roles does not exist. Run 001_create_roles_permissions.sql first.',
1;
END;
IF OBJECT_ID(N'dbo.users', N'U') IS NOT NULL BEGIN THROW 50003,
N'Migration 002 aborted: dbo.users already exists. This package is for a fresh empty database only.',
1;
END;
BEGIN TRY BEGIN TRANSACTION;
CREATE TABLE dbo.users (
    user_id INT IDENTITY(1, 1) NOT NULL,
    employee_code NVARCHAR(30) NOT NULL,
    full_name NVARCHAR(100) NOT NULL,
    email NVARCHAR(120) NULL,
    phone_number NVARCHAR(25) NULL,
    password_hash NVARCHAR(255) NOT NULL,
    department NVARCHAR(80) NULL,
    plant NVARCHAR(80) NULL,
    role_id INT NOT NULL,
    status NVARCHAR(20) NOT NULL CONSTRAINT DF_users_status DEFAULT (N'Active'),
    token_version INT NOT NULL CONSTRAINT DF_users_token_version DEFAULT (0),
    last_login_at DATETIME2(0) NULL,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_users_created_at DEFAULT (SYSDATETIME()),
    updated_at DATETIME2(0) NOT NULL CONSTRAINT DF_users_updated_at DEFAULT (SYSDATETIME()),
    CONSTRAINT PK_users PRIMARY KEY CLUSTERED (user_id),
    CONSTRAINT UQ_users_employee_code UNIQUE NONCLUSTERED (employee_code),
    CONSTRAINT FK_users_role FOREIGN KEY (role_id) REFERENCES dbo.roles (role_id) ON DELETE NO ACTION ON UPDATE NO ACTION,
    CONSTRAINT CHK_users_status CHECK (status IN (N'Active', N'Inactive'))
);
-- Filtered unique index: allows multiple NULL emails while keeping non-null emails unique
CREATE UNIQUE NONCLUSTERED INDEX UX_users_email_notnull ON dbo.users (email)
WHERE email IS NOT NULL;
-- Non-clustered index for role assignment counts and active user queries
CREATE NONCLUSTERED INDEX IX_users_role_status ON dbo.users (role_id, status);
COMMIT TRANSACTION;
PRINT N'Migration 002 completed: created dbo.users and indexes.';
END TRY BEGIN CATCH IF XACT_STATE() <> 0 ROLLBACK TRANSACTION;
THROW;
END CATCH;
GO