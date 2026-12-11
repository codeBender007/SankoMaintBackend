-- =============================================================================
-- Sanko Maintenance 4.0 — Fresh Database Reference Seed Script (900)
-- File: SankoBackend/sql/migrations/fresh_database/900_seed_reference_data.sql
--
-- Scope (Fresh Empty Database Only):
--   Seeds the exact synchronized RBAC reference data verified in SankoDB:
--     - 4 standard system roles (Admin, Engineer, Technician, Production Engineer)
--     - 39 canonical permission keys (reconciling 02_seed_auth_data + permission_reconciliation)
--     - 80 role-permission assignments (reconciling 02_seed_auth_data + permission_reconciliation + permission_sync_v2):
--         * Admin:               32
--         * Engineer:            24
--         * Technician:          14
--         * Production Engineer: 10
--
-- Security:
--   - Does NOT insert any users, passwords, password hashes, or tokens.
--
-- Prerequisites:
--   - 001_create_roles_permissions.sql has been executed.
-- =============================================================================

USE SankoDB;
GO

SET NOCOUNT ON;
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
SET XACT_ABORT ON;

IF OBJECT_ID(N'dbo.roles', N'U') IS NULL
   OR OBJECT_ID(N'dbo.permissions', N'U') IS NULL
   OR OBJECT_ID(N'dbo.role_permissions', N'U') IS NULL
BEGIN
    THROW 50010, N'Seed 900 aborted: required RBAC tables (dbo.roles, dbo.permissions, dbo.role_permissions) do not exist. Run 001_create_roles_permissions.sql first.', 1;
END;

BEGIN TRY
    BEGIN TRANSACTION;

    -- =========================================================================
    -- 1. Seed 4 Standard System Roles
    -- =========================================================================
    INSERT INTO dbo.roles (role_name, description, is_default, is_protected)
    SELECT v.role_name, v.description, v.is_default, v.is_protected
    FROM (VALUES
        (N'Admin',               N'Complete administrative control across plant modules, failure reviews, breakdown/RCA closures, and user access.', 1, 1),
        (N'Engineer',            N'Manages machine breakdowns, submits RCA reports, schedules PMs, and oversees spare parts and tool inventory.',    1, 0),
        (N'Technician',          N'Executes assigned PM checklists, reports machine breakdowns, and performs self-service spare part & tool actions.', 1, 0),
        (N'Production Engineer', N'Plans and monitors shift production output, updates production data, and reports line breakdowns.',                1, 0)
    ) AS v (role_name, description, is_default, is_protected)
    WHERE NOT EXISTS (
        SELECT 1 FROM dbo.roles r WHERE r.role_name = v.role_name
    );

    -- =========================================================================
    -- 2. Seed Exact 39 Canonical Permission Keys
    -- =========================================================================
    INSERT INTO dbo.permissions (permission_key, module_id, module_name, label, display_order)
    SELECT v.permission_key, v.module_id, v.module_name, v.label, v.display_order
    FROM (VALUES
        -- Dashboard (1)
        (N'dashboard.view',               N'dashboard',              N'Dashboard',              N'View',                                       1),

        -- Machine Management (14: machines + breakdowns + inspections)
        (N'machines.view_status',         N'machine-management',     N'Machine Management',     N'View Machine Status',                        2),
        (N'machines.add',                 N'machine-management',     N'Machine Management',     N'Add Machine',                                3),
        (N'machines.edit',                N'machine-management',     N'Machine Management',     N'Edit Machine',                               4),
        (N'breakdowns.view',              N'machine-management',     N'Machine Management',     N'View Breakdown',                             5),
        (N'breakdowns.report',            N'machine-management',     N'Machine Management',     N'Report Breakdown',                           6),
        (N'breakdowns.assign_engineer',   N'machine-management',     N'Machine Management',     N'Assign Engineer',                            7),
        (N'breakdowns.submit_rca',        N'machine-management',     N'Machine Management',     N'Submit RCA',                                 8),
        (N'breakdowns.close',             N'machine-management',     N'Machine Management',     N'Close Breakdown',                            9),
        (N'breakdowns.update_repair',     N'machine-management',     N'Machine Management',     N'Update Breakdown Repair',                   34),
        (N'inspections.view',             N'machine-management',     N'Machine Management',     N'View Machine Inspection',                   35),
        (N'inspections.manage_schedule',  N'machine-management',     N'Machine Management',     N'Manage Inspection Schedules',               36),
        (N'inspections.fill_submit',      N'machine-management',     N'Machine Management',     N'Fill & Submit Machine Checksheet',          37),
        (N'inspections.engineer_review',  N'machine-management',     N'Machine Management',     N'Review Machine Checksheet (Engineer)',      38),
        (N'inspections.admin_approve',    N'machine-management',     N'Machine Management',     N'Approve & Close Machine Checksheet (Admin)', 39),

        -- Production (5)
        (N'production.view_plan',         N'production',             N'Production',             N'View Production Plan',                      10),
        (N'production.create_plan',       N'production',             N'Production',             N'Create Production Plan',                    11),
        (N'production.edit_plan',         N'production',             N'Production',             N'Edit Production Plan',                      12),
        (N'production.view_monitoring',   N'production',             N'Production',             N'View Production Monitoring',                13),
        (N'production.update_data',       N'production',             N'Production',             N'Update Production Data',                    14),

        -- Preventive Maintenance (9)
        (N'pm.view_calendar',             N'preventive-maintenance', N'Preventive Maintenance', N'View PM Calendar',                          15),
        (N'pm.schedule',                  N'preventive-maintenance', N'Preventive Maintenance', N'Schedule PM',                               16),
        (N'pm.edit_schedule',             N'preventive-maintenance', N'Preventive Maintenance', N'Edit PM Schedule',                          17),
        (N'pm.fill_checklist',            N'preventive-maintenance', N'Preventive Maintenance', N'Fill PM Checklist',                         18),
        (N'pm.submit_checklist',          N'preventive-maintenance', N'Preventive Maintenance', N'Submit PM Checklist',                       19),
        (N'pm.review_checklist',          N'preventive-maintenance', N'Preventive Maintenance', N'Review PM Checklist',                       20),
        (N'pm.approve_checklist',         N'preventive-maintenance', N'Preventive Maintenance', N'Approve PM Checklist',                      21),
        (N'pm.reject_checklist',          N'preventive-maintenance', N'Preventive Maintenance', N'Reject / Return PM Checklist',              22),
        (N'pm.view_history',              N'preventive-maintenance', N'Preventive Maintenance', N'View PM History',                           23),

        -- Inventory Management (8)
        (N'inventory.view_spare_parts',   N'inventory-management',   N'Inventory Management',   N'View Spare Parts',                          24),
        (N'inventory.add_spare_parts',    N'inventory-management',   N'Inventory Management',   N'Add Spare Parts',                           25),
        (N'inventory.edit_spare_parts',   N'inventory-management',   N'Inventory Management',   N'Edit Spare Parts',                          26),
        (N'inventory.update_stock',       N'inventory-management',   N'Inventory Management',   N'Update Stock',                              27),
        (N'inventory.view_tools',         N'inventory-management',   N'Inventory Management',   N'View Tool Management',                      28),
        (N'inventory.add_tool',           N'inventory-management',   N'Inventory Management',   N'Add Tool',                                  29),
        (N'inventory.edit_tool',          N'inventory-management',   N'Inventory Management',   N'Edit Tool',                                 30),
        (N'inventory.issue_return_tool',  N'inventory-management',   N'Inventory Management',   N'Issue / Return Tool',                       31),

        -- Administration (2)
        (N'admin.manage_users',           N'administration',         N'Administration',         N'Manage Users',                              32),
        (N'admin.manage_roles',           N'administration',         N'Administration',         N'Manage Roles & Permissions',                33)
    ) AS v (permission_key, module_id, module_name, label, display_order)
    WHERE NOT EXISTS (
        SELECT 1 FROM dbo.permissions p WHERE p.permission_key = v.permission_key
    );

    -- =========================================================================
    -- 3. Seed Exact 80 Role-Permission Assignments (32 + 24 + 14 + 10)
    --    Resolved dynamically by role_name and permission_key (no hardcoded IDs).
    -- =========================================================================
    INSERT INTO dbo.role_permissions (role_id, permission_key)
    SELECT r.role_id, m.permission_key
    FROM (VALUES
        -- ---------------------------------------------------------------------
        -- Admin (32)
        -- ---------------------------------------------------------------------
        (N'Admin', N'admin.manage_roles'),
        (N'Admin', N'admin.manage_users'),
        (N'Admin', N'breakdowns.assign_engineer'),
        (N'Admin', N'breakdowns.close'),
        (N'Admin', N'breakdowns.report'),
        (N'Admin', N'breakdowns.view'),
        (N'Admin', N'dashboard.view'),
        (N'Admin', N'inspections.admin_approve'),
        (N'Admin', N'inspections.manage_schedule'),
        (N'Admin', N'inspections.view'),
        (N'Admin', N'inventory.add_spare_parts'),
        (N'Admin', N'inventory.add_tool'),
        (N'Admin', N'inventory.edit_spare_parts'),
        (N'Admin', N'inventory.edit_tool'),
        (N'Admin', N'inventory.issue_return_tool'),
        (N'Admin', N'inventory.update_stock'),
        (N'Admin', N'inventory.view_spare_parts'),
        (N'Admin', N'inventory.view_tools'),
        (N'Admin', N'machines.add'),
        (N'Admin', N'machines.edit'),
        (N'Admin', N'machines.view_status'),
        (N'Admin', N'pm.approve_checklist'),
        (N'Admin', N'pm.edit_schedule'),
        (N'Admin', N'pm.review_checklist'),
        (N'Admin', N'pm.schedule'),
        (N'Admin', N'pm.view_calendar'),
        (N'Admin', N'pm.view_history'),
        (N'Admin', N'production.create_plan'),
        (N'Admin', N'production.edit_plan'),
        (N'Admin', N'production.update_data'),
        (N'Admin', N'production.view_monitoring'),
        (N'Admin', N'production.view_plan'),

        -- ---------------------------------------------------------------------
        -- Engineer (24)
        -- ---------------------------------------------------------------------
        (N'Engineer', N'breakdowns.submit_rca'),
        (N'Engineer', N'breakdowns.update_repair'),
        (N'Engineer', N'breakdowns.view'),
        (N'Engineer', N'dashboard.view'),
        (N'Engineer', N'inspections.engineer_review'),
        (N'Engineer', N'inspections.manage_schedule'),
        (N'Engineer', N'inspections.view'),
        (N'Engineer', N'inventory.add_spare_parts'),
        (N'Engineer', N'inventory.add_tool'),
        (N'Engineer', N'inventory.edit_spare_parts'),
        (N'Engineer', N'inventory.edit_tool'),
        (N'Engineer', N'inventory.issue_return_tool'),
        (N'Engineer', N'inventory.update_stock'),
        (N'Engineer', N'inventory.view_spare_parts'),
        (N'Engineer', N'inventory.view_tools'),
        (N'Engineer', N'machines.add'),
        (N'Engineer', N'machines.edit'),
        (N'Engineer', N'machines.view_status'),
        (N'Engineer', N'pm.edit_schedule'),
        (N'Engineer', N'pm.review_checklist'),
        (N'Engineer', N'pm.schedule'),
        (N'Engineer', N'pm.view_calendar'),
        (N'Engineer', N'pm.view_history'),
        (N'Engineer', N'production.view_monitoring'),

        -- ---------------------------------------------------------------------
        -- Technician (14)
        -- ---------------------------------------------------------------------
        (N'Technician', N'breakdowns.report'),
        (N'Technician', N'breakdowns.view'),
        (N'Technician', N'dashboard.view'),
        (N'Technician', N'inspections.fill_submit'),
        (N'Technician', N'inspections.view'),
        (N'Technician', N'inventory.issue_return_tool'),
        (N'Technician', N'inventory.update_stock'),
        (N'Technician', N'inventory.view_spare_parts'),
        (N'Technician', N'inventory.view_tools'),
        (N'Technician', N'machines.view_status'),
        (N'Technician', N'pm.fill_checklist'),
        (N'Technician', N'pm.submit_checklist'),
        (N'Technician', N'pm.view_calendar'),
        (N'Technician', N'pm.view_history'),

        -- ---------------------------------------------------------------------
        -- Production Engineer (10)
        -- ---------------------------------------------------------------------
        (N'Production Engineer', N'breakdowns.report'),
        (N'Production Engineer', N'breakdowns.view'),
        (N'Production Engineer', N'dashboard.view'),
        (N'Production Engineer', N'inspections.view'),
        (N'Production Engineer', N'machines.view_status'),
        (N'Production Engineer', N'production.create_plan'),
        (N'Production Engineer', N'production.edit_plan'),
        (N'Production Engineer', N'production.update_data'),
        (N'Production Engineer', N'production.view_monitoring'),
        (N'Production Engineer', N'production.view_plan')
    ) AS m (role_name, permission_key)
    INNER JOIN dbo.roles r
        ON r.role_name = m.role_name
    INNER JOIN dbo.permissions p
        ON p.permission_key = m.permission_key
    WHERE NOT EXISTS (
        SELECT 1
        FROM dbo.role_permissions rp
        WHERE rp.role_id = r.role_id
          AND rp.permission_key = m.permission_key
    );

    -- =========================================================================
    -- 4. Validate Exact Seed Totals Before Commit
    -- =========================================================================
    IF (SELECT COUNT(*) FROM dbo.roles) <> 4
       OR (SELECT COUNT(*) FROM dbo.permissions) <> 39
       OR (SELECT COUNT(*) FROM dbo.role_permissions) <> 80
    BEGIN
        THROW 50011, N'Seed 900 validation failed: expected 4 roles, 39 permissions, and 80 role-permission mappings.', 1;
    END;

    COMMIT TRANSACTION;
    PRINT N'Seed 900 completed: 4 roles, 39 permissions, and 80 role-permission mappings verified.';
END TRY
BEGIN CATCH
    IF XACT_STATE() <> 0
        ROLLBACK TRANSACTION;
    THROW;
END CATCH;
GO
