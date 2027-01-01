/*
 * =============================================================================
 * Sanko Maintenance 4.0 — Moulds PM Daily Checksheet Template Seed (011)
 * File: SankoMaintBackend/Scripts/011_seed_moulds_pm_daily_templates.sql
 *
 * Scope:
 *   Idempotently seeds the exact 16 Daily checkpoints from STD/TR/F09
 *   ("DAILY CHECK POINTS OF MOULD DURING RUNNING") into
 *   dbo.moulds_pm_checksheet_templates.
 *
 *   - Leaves Quarterly and Yearly frequencies completely empty (0 rows).
 *   - Does NOT touch any Maintenance/Machine tables.
 * =============================================================================
 */

USE SankoMainDB;
GO

SET NOCOUNT ON;
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
SET XACT_ABORT ON;

IF OBJECT_ID(N'dbo.moulds_pm_checksheet_templates', N'U') IS NULL
BEGIN
    THROW 50096, N'Seed 011 aborted: dbo.moulds_pm_checksheet_templates does not exist. Run 010_create_moulds_pm.sql first.', 1;
END;
GO

DECLARE @DailyCheckpoints TABLE (
    sr_no       INT           NOT NULL,
    check_point NVARCHAR(500) NOT NULL
);

INSERT INTO @DailyCheckpoints (sr_no, check_point)
VALUES
    (1,  N'PROPER CLEAN CORE AND CAVITY'),
    (2,  N'APPLY OIL & GREASING ON GUIDE PILLER AND GUIDE BUSH & SLIDER PARTS'),
    (3,  N'CHECK ABNORMAL SOUND IN MOLD'),
    (4,  N'IDENTIFICATION OF CALANDER PROVISION'),
    (5,  N'CHECK & CONFIRM SLIDER MOVEMENT'),
    (6,  N'CHECK & CONFIRM EJECTOR MOVEMENT AND SLIDER, LIFTER & PARTING LINE SCORING.'),
    (7,  N'CHECK & CONFIRM COOLING LEAKAGE'),
    (8,  N'CHECK & CONFIRM CLEAN AIR VENTS'),
    (9,  N'CHECK & CONFIRM FINGER CAM PIN DELAY PROVISION'),
    (10, N'CHECK MACHINE NOZZLE LEAKAGE'),
    (11, N'CHECK THE LOSSEN WIRE OF HRS/TC CONNECTOR'),
    (12, N'CHECK EJECTOR LIMIT SWITCH WORKING ON THE MACHINE.'),
    (13, N'CHECK FOR LOOSENESS OF LIFTER AND SPRUNG CORE.'),
    (14, N'CHECK MOVEMENT & OIL LEAKAGE IN HYDRAULIC CYLINDER.'),
    (15, N'CHECK THE MOULD SAFETY'),
    (16, N'CHECK & CONFIRM INSERT SCORING');

INSERT INTO dbo.moulds_pm_checksheet_templates (
    frequency,
    sr_no,
    area,
    check_point,
    input_type,
    is_active
)
SELECT
    N'Daily',
    src.sr_no,
    N'STD/TR/F09',
    src.check_point,
    N'OK_NG',
    1
FROM @DailyCheckpoints AS src
WHERE NOT EXISTS (
    SELECT 1
    FROM dbo.moulds_pm_checksheet_templates AS dst
    WHERE dst.frequency = N'Daily'
      AND dst.sr_no = src.sr_no
);
GO
