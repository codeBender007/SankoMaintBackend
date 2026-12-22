-- =============================================================================
-- Sanko Maintenance 4.0 — Normalized Inspection (STD/MNT/F04) & PM (STD/MNT/F06)
-- Target Database: SankoMainDB
--
-- Tables Created:
--   A. Daily Check Sheet / Machine Inspection (STD/MNT/F04):
--      1. dbo.InspectionCheckSheets   (Monthly Header & 3-Stage Workflow)
--      2. dbo.InspectionCheckPoints   (Master Checkpoints Template — S.No 1..27)
--      3. dbo.InspectionDailyEntries  (Days 1..31 Tracking Grid)
--      4. dbo.InspectionObservations  (Bottom Observation & Actions Table)
--
--   B. Preventive Maintenance Check List (STD/MNT/F06 — Part 1 & Part 2):
--      5. dbo.PMCheckSheets           (Header, Timing, Nozzle/Leveling & Workflow)
--      6. dbo.PMCheckItems            (Area-wise 52+ Checklist Rows)
--
-- 3-Stage Approval Workflow Statuses:
--   OPEN / DRAFT / IN_PROGRESS
--     -> PENDING_ENGINEER_REVIEW (Stage 1: Technician fills & submits)
--     -> PENDING_ADMIN_APPROVAL  (Stage 2: Maintenance Engineer reviews & submits)
--     -> CLOSED                  (Stage 3: Admin approves & closes)
-- =============================================================================

USE SankoMainDB;
GO

SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
GO

-- =============================================================================
-- A1. dbo.InspectionCheckSheets (STD/MNT/F04 Monthly Header & Workflow)
-- =============================================================================
IF OBJECT_ID(N'dbo.InspectionCheckSheets', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.InspectionCheckSheets (
        inspection_id           INT IDENTITY(1,1) NOT NULL,
        inspection_code         NVARCHAR(30)      NOT NULL,
        doc_no                  NVARCHAR(50)      NOT NULL CONSTRAINT DF_ICS_doc_no DEFAULT (N'STD/MNT/F04'),
        rev_no                  NVARCHAR(20)      NOT NULL CONSTRAINT DF_ICS_rev_no DEFAULT (N'00'),
        rev_date                DATE              NULL,

        machine_id              INT               NOT NULL,
        sub_machine_id          INT               NULL,
        month_year              NVARCHAR(7)       NOT NULL, -- e.g. '2026-11'
        frequency               NVARCHAR(20)      NOT NULL CONSTRAINT DF_ICS_frequency DEFAULT (N'Daily'),

        prepared_by             NVARCHAR(150)     NULL,
        approved_by             NVARCHAR(150)     NULL,
        assigned_technician_id  INT               NULL,
        assigned_engineer_id    INT               NULL,

        -- 3-Stage Workflow & Audit
        status                  NVARCHAR(40)      NOT NULL CONSTRAINT DF_ICS_status DEFAULT (N'OPEN'),
        created_by_user_id      INT               NOT NULL,

        submitted_by_user_id    INT               NULL,
        submitted_at            DATETIME2(0)      NULL,
        technician_remarks      NVARCHAR(MAX)     NULL,

        reviewed_by_user_id     INT               NULL,
        reviewed_at             DATETIME2(0)      NULL,
        engineer_remarks        NVARCHAR(MAX)     NULL,

        approved_by_user_id     INT               NULL,
        approved_at             DATETIME2(0)      NULL,
        closed_by_user_id       INT               NULL,
        closed_at               DATETIME2(0)      NULL,
        admin_remarks           NVARCHAR(MAX)     NULL,

        created_at              DATETIME2(0)      NOT NULL CONSTRAINT DF_ICS_created_at DEFAULT (SYSDATETIME()),
        updated_at              DATETIME2(0)      NOT NULL CONSTRAINT DF_ICS_updated_at DEFAULT (SYSDATETIME()),

        CONSTRAINT PK_InspectionCheckSheets PRIMARY KEY CLUSTERED (inspection_id),
        CONSTRAINT UQ_InspectionCheckSheets_code UNIQUE (inspection_code),
        CONSTRAINT CHK_InspectionCheckSheets_frequency CHECK (
            frequency IN (N'Daily', N'Weekly', N'Monthly')
        ),
        CONSTRAINT CHK_InspectionCheckSheets_status CHECK (
            status IN (
                N'OPEN',
                N'DRAFT',
                N'IN_PROGRESS',
                N'PENDING_ENGINEER_REVIEW',
                N'PENDING_ADMIN_APPROVAL',
                N'REJECTED',
                N'CLOSED'
            )
        ),
        CONSTRAINT FK_ICS_Machine FOREIGN KEY (machine_id) REFERENCES dbo.MachineList(MachineId),
        CONSTRAINT FK_ICS_SubMachine FOREIGN KEY (sub_machine_id) REFERENCES dbo.SubMachineList(SubMachineId) ON DELETE SET NULL,
        CONSTRAINT FK_ICS_CreatedBy FOREIGN KEY (created_by_user_id) REFERENCES dbo.users(user_id),
        CONSTRAINT FK_ICS_AssignedTech FOREIGN KEY (assigned_technician_id) REFERENCES dbo.users(user_id),
        CONSTRAINT FK_ICS_AssignedEng FOREIGN KEY (assigned_engineer_id) REFERENCES dbo.users(user_id),
        CONSTRAINT FK_ICS_SubmittedBy FOREIGN KEY (submitted_by_user_id) REFERENCES dbo.users(user_id),
        CONSTRAINT FK_ICS_ReviewedBy FOREIGN KEY (reviewed_by_user_id) REFERENCES dbo.users(user_id),
        CONSTRAINT FK_ICS_ApprovedBy FOREIGN KEY (approved_by_user_id) REFERENCES dbo.users(user_id),
        CONSTRAINT FK_ICS_ClosedBy FOREIGN KEY (closed_by_user_id) REFERENCES dbo.users(user_id)
    );

    CREATE INDEX IX_ICS_machine_month ON dbo.InspectionCheckSheets (machine_id, month_year);
    CREATE INDEX IX_ICS_status ON dbo.InspectionCheckSheets (status);
END;
GO

-- =============================================================================
-- A2. dbo.InspectionCheckPoints (STD/MNT/F04 Template — S.No 1 to 27)
-- =============================================================================
IF OBJECT_ID(N'dbo.InspectionCheckPoints', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.InspectionCheckPoints (
        checkpoint_id           INT IDENTITY(1,1) NOT NULL,
        s_no                    INT               NOT NULL,
        check_point             NVARCHAR(500)     NOT NULL,
        where_to_check_spec     NVARCHAR(500)     NULL,
        how_to_check            NVARCHAR(300)     NULL,
        reaction_plan           NVARCHAR(500)     NULL,
        frequency               NVARCHAR(20)      NOT NULL CONSTRAINT DF_ICP_frequency DEFAULT (N'Daily'),
        is_active               BIT               NOT NULL CONSTRAINT DF_ICP_is_active DEFAULT (1),
        created_at              DATETIME2(0)      NOT NULL CONSTRAINT DF_ICP_created_at DEFAULT (SYSDATETIME()),

        CONSTRAINT PK_InspectionCheckPoints PRIMARY KEY CLUSTERED (checkpoint_id),
        CONSTRAINT UQ_InspectionCheckPoints_s_no UNIQUE (s_no),
        CONSTRAINT CHK_InspectionCheckPoints_frequency CHECK (
            frequency IN (N'Daily', N'Weekly', N'Monthly')
        )
    );
END;
GO

-- Seed official Sanko Gosei STD/MNT/F04 Checkpoints (1..27) idempotently
INSERT INTO dbo.InspectionCheckPoints (s_no, check_point, where_to_check_spec, how_to_check, reaction_plan, frequency)
SELECT v.s_no, v.check_point, v.where_to_check_spec, v.how_to_check, v.reaction_plan, v.frequency
FROM (VALUES
    (1,  N'Clean the machine and surrounding area', N'Machine end', N'Visual', N'any abnormality, inform to dept Heads', N'Daily'),
    (2,  N'Check the emergency button, front gate, rear guard, purge shield, gate valve interlock condition', N'Near machine HMI', N'Manual and Visual', N'any abnormality, inform to maintenance dept, provide B/D report.', N'Daily'),
    (3,  N'Check and ensure that hydraulic gate valve safety', N'On machine HMI, During clamp close condition', N'Perform Clamp close operation, It should not be closed', N'any abnormality, inform to maintenance dept, provide B/D report', N'Daily'),
    (4,  N'Check and ensure the oil level in oil tank', N'On oil level indicator on oil tank / More than 3/4 of the tank', N'Visual', N'any abnormality, inform to maintenance dept, provide B/D report', N'Daily'),
    (5,  N'Check the oil temperature of the tank it should be 20°C to 50°C.', N'On the HMI of the machine / Temp should be 45±5°C', N'Visual', N'any abnormality, inform to maintenance dept, provide B/D report', N'Daily'),
    (6,  N'Check the feed throat temperature of the machine it should be less than 60°C', N'On the HMI of the machine / Temp should be less than 60°C', N'Visual', N'any abnormality, inform to maintenance dept, provide B/D report', N'Daily'),
    (7,  N'Check no material accumulation on nozzle / Barrel heater', N'Injection unit', N'Visual', N'any abnormality, inform to maintenance dept, provide B/D report', N'Daily'),
    (8,  N'Check grease level and function of grease pump', N'Lubrication tank / More than 3/4 of the tank', N'Observe and visual', N'any abnormality, inform to maintenance dept, provide B/D report', N'Daily'),
    (9,  N'Check gear oil level and color also', N'On the injection unit / Colour should not be dark', N'Observe and visual', N'any abnormality, inform to maintenance dept, provide B/D report', N'Daily'),
    (10, N'Check and ensure voltage between earthing and Neutral', N'In Electrical panel / Should be less than 1Vac', N'Check with multimeter', N'any abnormality, inform to maintenance dept, provide B/D report', N'Daily'),
    (11, N'Check the visualizer indicator on the machine', N'On the oil tank unit / All three lights Red, Green, Yellow should blink', N'Visual', N'any abnormality, inform to maintenance dept, provide B/D report', N'Daily'),
    (12, N'Check and ensure the main input supply', N'In Electrical panel / Should be between 380 to 450 Vac', N'Check with multimeter', N'any abnormality, inform to maintenance dept, provide B/D report', N'Daily'),
    (13, N'Check the blower fan working condition, Clean the air filter of electrical cabinet', N'In Electrical cabinet / It should be free from dust', N'Visual / With Mild air pressure using electrical air blower', N'Any abnormality, inform to maintenance dept.', N'Weekly'),
    (14, N'Check and clean air breather filter', N'On the top of oil tank / It should be free from dust', N'Visual / Manual', N'Found blockage then replace with spare', N'Weekly'),
    (15, N'Check for tightness of drive terminal, connector, contactor and relay and loose wiring of limit switch', N'In the electrical cabinet / It should not be loose', N'Manual pull with hand; if loose then tighten with screw driver', N'Any abnormality, inform to maintenance dept.', N'Weekly'),
    (16, N'Check thermocouple and holder condition', N'Injection unit / breakage and loosening not allowed', N'Visual', N'Any abnormality, inform to maintenance dept.', N'Weekly'),
    (17, N'Check and tighten injection piston nut', N'Injection unit / it should not be loose', N'Visual / Manual', N'Any abnormality, inform to maintenance dept.', N'Weekly'),
    (18, N'Check Nozzle tip radius', N'Nozzle tip radius should be R20', N'With Radius gauge', N'Any abnormality, inform to maintenance dept.', N'Weekly'),
    (19, N'Check the strain rods condition', N'Clamp unit side / scoring not allowed', N'Visual', N'Any abnormality, inform to maintenance dept.', N'Monthly'),
    (20, N'Check the fuse block condition', N'In the electrical cabinet / It should be clean', N'Visual / Manual', N'any abnormality, inform to maintenance dept / provide B/D report', N'Monthly'),
    (21, N'Check the heater band', N'Injection unit / It should not be loose', N'Manually pull the wire of heater band', N'Any abnormality, inform to maintenance dept.', N'Monthly'),
    (22, N'Clean Y type strainer of the machine', N'Near heat exchanger', N'Manual', N'Any abnormality, inform to maintenance dept.', N'Monthly'),
    (23, N'Check HRS Card condition', N'Check on HRS System; current in each zone should not be more than 50Amp', N'With Multimeter', N'Any abnormality, inform to maintenance dept.', N'Monthly'),
    (24, N'Check cable insulation condition', N'In Injection unit / Cable insulation should not be damaged', N'Visual / Manual', N'Any abnormality, inform to maintenance dept.', N'Monthly'),
    (25, N'Check the Drive cooling fan working condition', N'Check on the machine drive', N'If air blows out from drive then fan is working (Visual / Manual)', N'Any abnormality, inform to maintenance dept.', N'Monthly'),
    (26, N'Check the nozzle centering of the machine', N'In the injection unit / Centering should not be more than 1mm for all directions', N'With Vernier Caliper', N'Any abnormality, inform to maintenance dept.', N'Monthly'),
    (27, N'Check the temperature inside the panel', N'In the electrical panel of the machine / Temp should not be more than 40°C', N'With temperature gun', N'Any abnormality, inform to maintenance dept.', N'Monthly')
) AS v (s_no, check_point, where_to_check_spec, how_to_check, reaction_plan, frequency)
WHERE NOT EXISTS (
    SELECT 1 FROM dbo.InspectionCheckPoints p WHERE p.s_no = v.s_no
);
GO

-- =============================================================================
-- A3. dbo.InspectionDailyEntries (Days 1..31 Tracking Grid)
-- =============================================================================
IF OBJECT_ID(N'dbo.InspectionDailyEntries', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.InspectionDailyEntries (
        entry_id                INT IDENTITY(1,1) NOT NULL,
        inspection_id           INT               NOT NULL,
        checkpoint_id           INT               NOT NULL,
        day_of_month            TINYINT           NOT NULL,
        value_text              NVARCHAR(100)     NULL,
        status                  NVARCHAR(20)      NOT NULL CONSTRAINT DF_IDE_status DEFAULT (N'NOT_CHECKED'),
        performed_by_initial    NVARCHAR(30)      NULL,
        verified_by_initial     NVARCHAR(30)      NULL,
        created_at              DATETIME2(0)      NOT NULL CONSTRAINT DF_IDE_created_at DEFAULT (SYSDATETIME()),
        updated_at              DATETIME2(0)      NOT NULL CONSTRAINT DF_IDE_updated_at DEFAULT (SYSDATETIME()),

        CONSTRAINT PK_InspectionDailyEntries PRIMARY KEY CLUSTERED (entry_id),
        CONSTRAINT UQ_IDE_sheet_cp_day UNIQUE (inspection_id, checkpoint_id, day_of_month),
        CONSTRAINT CHK_IDE_day_of_month CHECK (day_of_month >= 1 AND day_of_month <= 31),
        CONSTRAINT CHK_IDE_status CHECK (status IN (N'OK', N'NOT_OK', N'NOT_CHECKED')),
        CONSTRAINT FK_IDE_CheckSheet FOREIGN KEY (inspection_id) REFERENCES dbo.InspectionCheckSheets(inspection_id) ON DELETE CASCADE,
        CONSTRAINT FK_IDE_CheckPoint FOREIGN KEY (checkpoint_id) REFERENCES dbo.InspectionCheckPoints(checkpoint_id)
    );

    CREATE INDEX IX_IDE_inspection_id ON dbo.InspectionDailyEntries (inspection_id);
END;
GO

-- =============================================================================
-- A4. dbo.InspectionObservations (Bottom Observation & Actions Table)
-- =============================================================================
IF OBJECT_ID(N'dbo.InspectionObservations', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.InspectionObservations (
        obs_id                  INT IDENTITY(1,1) NOT NULL,
        inspection_id           INT               NOT NULL,
        obs_date                DATE              NULL,
        cp_no                   NVARCHAR(30)      NULL,
        observation_and_action  NVARCHAR(MAX)     NOT NULL,
        created_at              DATETIME2(0)      NOT NULL CONSTRAINT DF_IOB_created_at DEFAULT (SYSDATETIME()),

        CONSTRAINT PK_InspectionObservations PRIMARY KEY CLUSTERED (obs_id),
        CONSTRAINT FK_IOB_CheckSheet FOREIGN KEY (inspection_id) REFERENCES dbo.InspectionCheckSheets(inspection_id) ON DELETE CASCADE
    );

    CREATE INDEX IX_IOB_inspection_id ON dbo.InspectionObservations (inspection_id);
END;
GO

-- =============================================================================
-- B1. dbo.PMCheckSheets (STD/MNT/F06 Header, Timing, Nozzle/Leveling & Workflow)
-- =============================================================================
IF OBJECT_ID(N'dbo.PMCheckSheets', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.PMCheckSheets (
        pm_id                   INT IDENTITY(1,1) NOT NULL,
        pm_code                 NVARCHAR(30)      NOT NULL,
        doc_no                  NVARCHAR(50)      NOT NULL CONSTRAINT DF_PMCS_doc_no DEFAULT (N'STD/MNT/F06'),
        rev_no                  NVARCHAR(20)      NOT NULL CONSTRAINT DF_PMCS_rev_no DEFAULT (N'00'),
        rev_date                DATE              NULL,

        machine_id              INT               NOT NULL,
        sub_machine_id          INT               NULL,
        model                   NVARCHAR(200)     NULL,
        date_of_insp            DATE              NOT NULL,
        inspected_by            NVARCHAR(150)     NULL,
        start_time              NVARCHAR(20)      NULL,
        end_time                NVARCHAR(20)      NULL,
        frequency               NVARCHAR(20)      NOT NULL CONSTRAINT DF_PMCS_frequency DEFAULT (N'Q'),
        month_code              NVARCHAR(10)      NULL,
        other_abnormalities     NVARCHAR(MAX)     NULL,

        -- Nozzle Centering Readings (CP 22)
        nozzle_top              NVARCHAR(50)      NULL,
        nozzle_bottom           NVARCHAR(50)      NULL,
        nozzle_opr              NVARCHAR(50)      NULL,
        nozzle_nopr             NVARCHAR(50)      NULL,

        -- M/C Leveling Readings (CP 31)
        level_rear              NVARCHAR(50)      NULL,
        level_front             NVARCHAR(50)      NULL,
        level_left              NVARCHAR(50)      NULL,
        level_right             NVARCHAR(50)      NULL,

        checked_by              NVARCHAR(150)     NULL,
        verified_by             NVARCHAR(150)     NULL,
        assigned_technician_id  INT               NULL,
        assigned_engineer_id    INT               NULL,

        -- 3-Stage Workflow & Audit
        status                  NVARCHAR(40)      NOT NULL CONSTRAINT DF_PMCS_status DEFAULT (N'OPEN'),
        created_by_user_id      INT               NOT NULL,

        submitted_by_user_id    INT               NULL,
        submitted_at            DATETIME2(0)      NULL,
        technician_remarks      NVARCHAR(MAX)     NULL,

        reviewed_by_user_id     INT               NULL,
        reviewed_at             DATETIME2(0)      NULL,
        engineer_remarks        NVARCHAR(MAX)     NULL,

        approved_by_user_id     INT               NULL,
        approved_at             DATETIME2(0)      NULL,
        closed_by_user_id       INT               NULL,
        closed_at               DATETIME2(0)      NULL,
        admin_remarks           NVARCHAR(MAX)     NULL,

        created_at              DATETIME2(0)      NOT NULL CONSTRAINT DF_PMCS_created_at DEFAULT (SYSDATETIME()),
        updated_at              DATETIME2(0)      NOT NULL CONSTRAINT DF_PMCS_updated_at DEFAULT (SYSDATETIME()),

        CONSTRAINT PK_PMCheckSheets PRIMARY KEY CLUSTERED (pm_id),
        CONSTRAINT UQ_PMCheckSheets_code UNIQUE (pm_code),
        CONSTRAINT CHK_PMCheckSheets_frequency CHECK (frequency IN (N'M', N'Q', N'H', N'Y')),
        CONSTRAINT CHK_PMCheckSheets_month_code CHECK (
            month_code IS NULL OR month_code IN (
                N'JAN', N'FEB', N'MAR', N'APR', N'MAY', N'JUN',
                N'JUL', N'AUG', N'SEP', N'OCT', N'NOV', N'DEC'
            )
        ),
        CONSTRAINT CHK_PMCheckSheets_status CHECK (
            status IN (
                N'OPEN',
                N'DRAFT',
                N'IN_PROGRESS',
                N'PENDING_ENGINEER_REVIEW',
                N'PENDING_ADMIN_APPROVAL',
                N'REJECTED',
                N'CLOSED'
            )
        ),
        CONSTRAINT FK_PMCS_Machine FOREIGN KEY (machine_id) REFERENCES dbo.MachineList(MachineId),
        CONSTRAINT FK_PMCS_SubMachine FOREIGN KEY (sub_machine_id) REFERENCES dbo.SubMachineList(SubMachineId) ON DELETE SET NULL,
        CONSTRAINT FK_PMCS_CreatedBy FOREIGN KEY (created_by_user_id) REFERENCES dbo.users(user_id),
        CONSTRAINT FK_PMCS_AssignedTech FOREIGN KEY (assigned_technician_id) REFERENCES dbo.users(user_id),
        CONSTRAINT FK_PMCS_AssignedEng FOREIGN KEY (assigned_engineer_id) REFERENCES dbo.users(user_id),
        CONSTRAINT FK_PMCS_SubmittedBy FOREIGN KEY (submitted_by_user_id) REFERENCES dbo.users(user_id),
        CONSTRAINT FK_PMCS_ReviewedBy FOREIGN KEY (reviewed_by_user_id) REFERENCES dbo.users(user_id),
        CONSTRAINT FK_PMCS_ApprovedBy FOREIGN KEY (approved_by_user_id) REFERENCES dbo.users(user_id),
        CONSTRAINT FK_PMCS_ClosedBy FOREIGN KEY (closed_by_user_id) REFERENCES dbo.users(user_id)
    );

    CREATE INDEX IX_PMCS_machine_date ON dbo.PMCheckSheets (machine_id, date_of_insp);
    CREATE INDEX IX_PMCS_status ON dbo.PMCheckSheets (status);
END;
GO

-- =============================================================================
-- B2. dbo.PMCheckItems (STD/MNT/F06 Area-wise Checklist Rows — 52+ Items)
-- =============================================================================
IF OBJECT_ID(N'dbo.PMCheckItems', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.PMCheckItems (
        pm_item_id              INT IDENTITY(1,1) NOT NULL,
        pm_id                   INT               NOT NULL,
        s_no                    NVARCHAR(20)      NOT NULL, -- supports '1.1' and '1'..'51'
        area                    NVARCHAR(50)      NOT NULL, -- IMM, MAT RECEIVER, MTC, ROBOT, HRTC
        check_point             NVARCHAR(500)     NOT NULL,
        procedure_text          NVARCHAR(MAX)     NULL,
        checking_method         NVARCHAR(200)     NULL,
        specification           NVARCHAR(MAX)     NULL,
        frequency               NVARCHAR(20)      NOT NULL CONSTRAINT DF_PMCI_frequency DEFAULT (N'Q'),
        observation_before_pm   NVARCHAR(MAX)     NULL,
        judgement               NVARCHAR(20)      NULL,
        action_taken_after_pm   NVARCHAR(MAX)     NULL,
        decision                NVARCHAR(20)      NULL,
        created_at              DATETIME2(0)      NOT NULL CONSTRAINT DF_PMCI_created_at DEFAULT (SYSDATETIME()),
        updated_at              DATETIME2(0)      NOT NULL CONSTRAINT DF_PMCI_updated_at DEFAULT (SYSDATETIME()),

        CONSTRAINT PK_PMCheckItems PRIMARY KEY CLUSTERED (pm_item_id),
        CONSTRAINT UQ_PMCheckItems_pm_sno UNIQUE (pm_id, s_no),
        CONSTRAINT CHK_PMCheckItems_frequency CHECK (frequency IN (N'M', N'Q', N'H', N'Y')),
        CONSTRAINT CHK_PMCheckItems_judgement CHECK (judgement IS NULL OR judgement IN (N'OK', N'NOT_OK')),
        CONSTRAINT CHK_PMCheckItems_decision CHECK (decision IS NULL OR decision IN (N'OK', N'NOT_OK')),
        CONSTRAINT FK_PMCI_CheckSheet FOREIGN KEY (pm_id) REFERENCES dbo.PMCheckSheets(pm_id) ON DELETE CASCADE
    );

    CREATE INDEX IX_PMCI_pm_id ON dbo.PMCheckItems (pm_id);
END;
GO
