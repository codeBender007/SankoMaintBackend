"""Official Sanko Gosei STD/MNT/F06 Quarterly / Half-Yearly / Yearly PM Checkpoints (52 items)
and Auxiliary-to-Area resolution helpers."""

from typing import Optional

STD_MNT_F06_CHECKPOINTS: tuple[dict, ...] = (
    # ------------------------------------------------------------------
    # IMM (S.No 1.1 and 1..33)
    # ------------------------------------------------------------------
    {
        "s_no": "1.1",
        "area": "IMM",
        "check_point": "Operators Observation need to be collected",
        "procedure_text": "Get the abnormalities from machine operators before PM",
        "checking_method": None,
        "specification": "OK if all observation completed",
        "frequency": "Q",
    },
    {
        "s_no": "1",
        "area": "IMM",
        "check_point": "Cleaning of the machine",
        "procedure_text": "Manually- Clean the machine thoroughly and remove the protecting cover and clean wherever is applicable",
        "checking_method": "Manually/Visual",
        "specification": "OK if the machine is free from dust, dirt and strain",
        "frequency": "Q",
    },
    {
        "s_no": "2",
        "area": "IMM",
        "check_point": "Check cooling water strainer",
        "procedure_text": "Remove & Check cooling water strainer, clean if found dirty",
        "checking_method": "Manually/Visual",
        "specification": "Cooling water strainer should be in clean",
        "frequency": "Q",
    },
    {
        "s_no": "3",
        "area": "IMM",
        "check_point": "Check input Voltage",
        "procedure_text": "Visual, measure voltage across R Y B using multimeter",
        "checking_method": "By Multimeter",
        "specification": "The voltage should be within 395 V to 435.75 V between Lines and 218.5 V to 241.5 V",
        "frequency": "Q",
    },
    {
        "s_no": "4",
        "area": "IMM",
        "check_point": "Check Neutral - Earth Voltage",
        "procedure_text": "With multimeter, measure the voltage across neutral to earth",
        "checking_method": "By Multimeter",
        "specification": "The voltage should be below 1 Volt",
        "frequency": "Q",
    },
    {
        "s_no": "5",
        "area": "IMM",
        "check_point": "Check the cleanliness of electrical panel",
        "procedure_text": "Check the cleanliness of electrical panel, If dusty, clean the panel using vacuum cleaner",
        "checking_method": "Manually/Visual",
        "specification": "OK if the electrical panel is clean & free from dust.",
        "frequency": "Q",
    },
    {
        "s_no": "6",
        "area": "IMM",
        "check_point": "Check ..5.. no.of air filter of electrical cabinet",
        "procedure_text": "Visual, inspect & clean if the filter is dirty",
        "checking_method": "Manually/Visual",
        "specification": "OK if the filter is clean",
        "frequency": "Q",
    },
    {
        "s_no": "7",
        "area": "IMM",
        "check_point": "Check ..5.. no. of cooling fans of electrical cabinet",
        "procedure_text": "Visual",
        "checking_method": "Manually/Visual",
        "specification": "OK if the cooling fan is working.",
        "frequency": "Q",
    },
    {
        "s_no": "8",
        "area": "IMM",
        "check_point": "Check heater circuit current each zone individually and heater tightness with the cylinder",
        "procedure_text": "Check that the heaters are tightly fastened make good contact with the cylinder and check heater circuit current each zone individually.",
        "checking_method": "By Multimeter",
        "specification": "The heaters should be tightly fastened and make good contact with the cylinder. OK if all the heaters are drawing the specified current.",
        "frequency": "Q",
    },
    {
        "s_no": "9",
        "area": "IMM",
        "check_point": "Check lubrication pressure build up of central lubrication pump",
        "procedure_text": "Switch on the central greasing pump manually by the lubrication option available in maintenance page in monitor screen",
        "checking_method": "Manually/Visual",
        "specification": "OK if lubrication pressure build up takes place in central lubrication pump",
        "frequency": "Q",
    },
    {
        "s_no": "10",
        "area": "IMM",
        "check_point": "Check for corrosion of the uncovered parts (Ball screws, tie bar, guide rails) where there no movement.",
        "procedure_text": "Visual, Manual - Check & Coat all the bare parts (Piston rods, tie bar, guide rails) where there no movement with corrosion inhibitors.",
        "checking_method": "Manually/Visual",
        "specification": "OK if the bare parts where there is no movement are free from corrosion & coated with rust inhibitors.",
        "frequency": "Q",
    },
    {
        "s_no": "11",
        "area": "IMM",
        "check_point": "Check the SMPS output voltage",
        "procedure_text": "Check the voltage using multimeter",
        "checking_method": "By Multimeter",
        "specification": "The SMPS output voltage should be within the specified (DC +24 V to +29 V)",
        "frequency": "Q",
    },
    {
        "s_no": "12",
        "area": "IMM",
        "check_point": "Check the skate setting of platen",
        "procedure_text": "Check with filler gauge gap between platen and guide bearing",
        "checking_method": "Filler Gauge",
        "specification": "Gap should not be more than 0.5mm",
        "frequency": "Q",
    },
    {
        "s_no": "13",
        "area": "IMM",
        "check_point": "Greasing of mold adjustment die height gear and nozzle unit slide.",
        "procedure_text": "Through manual grease points, pump in grease till it forms thin layer on the part to be lubricated when moving.",
        "checking_method": "Manually/Visual",
        "specification": "OK if the grease forms thin layer on the part to be lubricated when moving.",
        "frequency": "Q",
    },
    {
        "s_no": "14",
        "area": "IMM",
        "check_point": "Check and clean the feedthroat water solenoid valve",
        "procedure_text": "Remove & Check solenoid valves and clean if found dirty and stuck",
        "checking_method": "Manually/Visual",
        "specification": "The solenoid valve should be working properly and spool should be moving freely",
        "frequency": "Q",
    },
    {
        "s_no": "15",
        "area": "IMM",
        "check_point": "Check Thermocouples",
        "procedure_text": "Check that the thermocouples are coupled tightly in seat & touches bottom of the mounting hole.",
        "checking_method": "Manually/Visual",
        "specification": "OK if the thermocouples are coupled tightly in seat",
        "frequency": "Q",
    },
    {
        "s_no": "16",
        "area": "IMM",
        "check_point": "Check the nozzle tip radius & condition of nozzle tip",
        "procedure_text": "Measure the nozzle tip radius using radius gauge & visually check the nozzle tip condition for any damage",
        "checking_method": "With Radius Gauge",
        "specification": "OK if the Radius is R20 & tip should not be damaged condition",
        "frequency": "Q",
    },
    {
        "s_no": "17",
        "area": "IMM",
        "check_point": "Replace the return line filter elements every 1500 operating hours or three month which will come early",
        "procedure_text": "Replace with new one in return line cabinet",
        "checking_method": "Manually/Visual",
        "specification": "OK after replace the filter",
        "frequency": "Q",
    },
    {
        "s_no": "18",
        "area": "IMM",
        "check_point": "Check the condition of the air breather on the hydraulic oil reservoir",
        "procedure_text": "Open the air breather and check the condition",
        "checking_method": "Manually/Visual",
        "specification": "Replaced if found damage condition",
        "frequency": "Q",
    },
    {
        "s_no": "19",
        "area": "IMM",
        "check_point": "Check main electrical cabinet for any loose connections.",
        "procedure_text": "Check & tighten the wire terminals in main electrical cabinet & terminal connectors.",
        "checking_method": "Manually/Visual/With Screw Driver",
        "specification": "OK if the wire terminals in main electrical cabinet & terminal connectors are tight.",
        "frequency": "H",
    },
    {
        "s_no": "20",
        "area": "IMM",
        "check_point": "Check the tightness of ball screw mounting screw and screw stopper",
        "procedure_text": "Check the ball screw mounting screw and screw stopper using allen key",
        "checking_method": "Manually/Visual",
        "specification": "All the bolts should be fully tightened",
        "frequency": "H",
    },
    {
        "s_no": "21",
        "area": "IMM",
        "check_point": "Check the ball screws",
        "procedure_text": "Visual, check wear and tear of the all ball screws",
        "checking_method": "Manually/Visual",
        "specification": "Ball screws should be free from wear and tear",
        "frequency": "H",
    },
    {
        "s_no": "22",
        "area": "IMM",
        "check_point": "Check nozzle concentricity.",
        "procedure_text": "With mould unloaded, bring the carriage forward & measure",
        "checking_method": "With Vernier Caliper",
        "specification": "OK if the concentricity is within 1.00mm.",
        "frequency": "H",
    },
    {
        "s_no": "23",
        "area": "IMM",
        "check_point": "Check the tiebar nuts",
        "procedure_text": "Check the tie bar mounting screws using allen keys",
        "checking_method": "Tightness with Allen Keys",
        "specification": "All mounting screws should be tight",
        "frequency": "H",
    },
    {
        "s_no": "24",
        "area": "IMM",
        "check_point": "Check for Mechanical latch alignment tightness & condition of wire rope",
        "procedure_text": "1. Check the tightness of the mounting screws\n2. Visual check of wire rope",
        "checking_method": "Manually/Visual",
        "specification": "1. OK if the tightness of the screws is good\n2. No damage should be in wire rope",
        "frequency": "H",
    },
    {
        "s_no": "25",
        "area": "IMM",
        "check_point": "Clean the feedthroat and Heat exchanger water circulation unit",
        "procedure_text": "Check for scaling. Do the descaling with descaling chemical. Measure the LPM from the Oil Feedthroat Unit. LPM should not be less than 20 LPM",
        "checking_method": "Manually/Visual",
        "specification": "OK if the measured LPM is more than the specified LPM",
        "frequency": "H",
    },
    {
        "s_no": "26",
        "area": "IMM",
        "check_point": "Replace the electrical cabinet filter",
        "procedure_text": "Remove the filter, and replace with new filter",
        "checking_method": "Manually/Visual",
        "specification": "Filter should be replaced",
        "frequency": "H",
    },
    {
        "s_no": "27",
        "area": "IMM",
        "check_point": "Check hydraulic oil testing",
        "procedure_text": "Check with Oil supplier NAS Value, Viscosity, Water Content and TAN Value, Density",
        "checking_method": "With Oil Testing Report",
        "specification": "Kinematic Viscosity < 46mm²/s and colour should not be dark",
        "frequency": "H",
    },
    {
        "s_no": "28",
        "area": "IMM",
        "check_point": "Ejector Assembly Condition",
        "procedure_text": "Open the Ejector assembly from Ramp of the machine and check the tightness",
        "checking_method": "Manually/Visual/With Allen Keys",
        "specification": "OK if all nut, cylinder are in tight condition",
        "frequency": "H",
    },
    {
        "s_no": "29",
        "area": "IMM",
        "check_point": "Reboot the PLC program",
        "procedure_text": "Reload the PLC program with the help of software and Pendrive",
        "checking_method": "Manually",
        "specification": "OK if found no error",
        "frequency": "H",
    },
    {
        "s_no": "30",
        "area": "IMM",
        "check_point": "Check contact points of contactors.",
        "procedure_text": "Check contact points of contactors for dirt & carbon deposit & wear. If dirt & carbon found then clean with CRC spray or if the contact is worn-out to about 1/3rd of the original size then replace.",
        "checking_method": "Manually/Visual/With Screw Driver",
        "specification": "OK if contactors free from dirt & carbon deposit and OK if the contact is not worn-out to more than 1/3rd of the original size.",
        "frequency": "Y",
    },
    {
        "s_no": "31",
        "area": "IMM",
        "check_point": "Check the machine level, and hydraulic hose condition of machine",
        "procedure_text": "Take a precision spirit level, check the level of the machine parallel & perpendicular direction of length of machine & Visually",
        "checking_method": "Check with Spirit Level",
        "specification": "The level should fall within the range of ± 0.2mm / 1000 mm, hose should be good condition",
        "frequency": "Y",
    },
    {
        "s_no": "32",
        "area": "IMM",
        "check_point": "Check platen surface & Clamping hole thread",
        "procedure_text": "Check the platen surface for rust / dent & clamping hole threaded condition.",
        "checking_method": "Manually/Visual",
        "specification": "The platen surface should be free from rust / dent & Threaded hole should not be damaged",
        "frequency": "Y",
    },
    {
        "s_no": "33",
        "area": "IMM",
        "check_point": "Check the Batteries of sequencer, encoder and HMI",
        "procedure_text": "Remove the connector of the batteries when the control power is on & measure the voltage using multimeter",
        "checking_method": "Manually/ Visual/ With Multimeter",
        "specification": "OK if the voltage measured is same as the voltage rating of the battery",
        "frequency": "Y",
    },
    # ------------------------------------------------------------------
    # MAT RECEIVER (S.No 34..38)
    # ------------------------------------------------------------------
    {
        "s_no": "34",
        "area": "MAT RECEIVER",
        "check_point": "Check the raw material receiver gasket, whether gasket is correctly sticking or not",
        "procedure_text": "Open the raw material receiver and check. If gasket is not sticking correctly fix the gasket using SEALANT",
        "checking_method": "Manually/Visual",
        "specification": "OK if the gasket is sticking correctly",
        "frequency": "Q",
    },
    {
        "s_no": "35",
        "area": "MAT RECEIVER",
        "check_point": "Check the tightness of the material receiver mounting bolts",
        "procedure_text": "Check the tightness of the screws using spanner or allen key",
        "checking_method": "Manually/Visual",
        "specification": "All the bolts should be fully tightened",
        "frequency": "Q",
    },
    {
        "s_no": "36",
        "area": "MAT RECEIVER",
        "check_point": "Replace all the filter",
        "procedure_text": "Manually/ Visual",
        "checking_method": "Manually/Visual",
        "specification": "OK if all filter replaced",
        "frequency": "H",
    },
    {
        "s_no": "37",
        "area": "MAT RECEIVER",
        "check_point": "Check for all hose",
        "procedure_text": "Visual, check the pipe",
        "checking_method": "Manually/Visual",
        "specification": "OK if there is no leakage, NG then replace the hose",
        "frequency": "H",
    },
    {
        "s_no": "38",
        "area": "MAT RECEIVER",
        "check_point": "Check the drying agent molecules",
        "procedure_text": "Check if drying performance rate decline",
        "checking_method": "Manually/Visual",
        "specification": "Life of agent is 20000 Hrs, OK if the dew point is less than 2°C",
        "frequency": "H",
    },
    # ------------------------------------------------------------------
    # MTC (S.No 39..42)
    # ------------------------------------------------------------------
    {
        "s_no": "39",
        "area": "MTC",
        "check_point": "Electrical panel cleaning",
        "procedure_text": "Electrical Panel should be cleaned by vacuum blower",
        "checking_method": "Manually/Visual",
        "specification": "Electrical panel should not get more dust",
        "frequency": "Q",
    },
    {
        "s_no": "40",
        "area": "MTC",
        "check_point": "MTC strainer cleaning",
        "procedure_text": "MTC strainer should be cleaned with regulated pneumatic air",
        "checking_method": "Manually/Visual",
        "specification": "MTC strainer should be in neat condition",
        "frequency": "Q",
    },
    {
        "s_no": "41",
        "area": "MTC",
        "check_point": "Check MTC heater condition.",
        "procedure_text": "Check the current for each individual heater (three phase star winding), Average of each phase current (7.5 A - 13.40 A)",
        "checking_method": "By Multimeter",
        "specification": "OK if the current is within the tolerance limit of (7.5 A - 13.40 A) for MTC",
        "frequency": "Q",
    },
    {
        "s_no": "42",
        "area": "MTC",
        "check_point": "Check electrical connection for any loose connections.",
        "procedure_text": "Check & tighten the wire terminals in terminal connectors.",
        "checking_method": "Manually/Visual/With Screw Driver",
        "specification": "OK if the electrical connections are tight.",
        "frequency": "H",
    },
    # ------------------------------------------------------------------
    # ROBOT (S.No 43..45)
    # ------------------------------------------------------------------
    {
        "s_no": "43",
        "area": "ROBOT",
        "check_point": "Check and apply grease in all movement area",
        "procedure_text": "Through manual grease points, pump in grease till it forms thin layer on the part to be lubricated when moving.",
        "checking_method": "Manually/Visual",
        "specification": "OK if the grease forms thin layer on the part to be lubricated when moving.",
        "frequency": "Q",
    },
    {
        "s_no": "44",
        "area": "ROBOT",
        "check_point": "Electrical panel cleaning",
        "procedure_text": "Electrical Panel should be cleaned by vacuum blower",
        "checking_method": "Manually/Visual",
        "specification": "Electrical panel should not get more dust",
        "frequency": "Q",
    },
    {
        "s_no": "45",
        "area": "ROBOT",
        "check_point": "Check electrical connection for any loose connections.",
        "procedure_text": "Check & tighten the wire terminals in terminal connectors.",
        "checking_method": "Manually/Visual/With Screw Driver",
        "specification": "OK if the electrical connections are tight.",
        "frequency": "Q",
    },
    # ------------------------------------------------------------------
    # HRTC (S.No 46..51)
    # ------------------------------------------------------------------
    {
        "s_no": "46",
        "area": "HRTC",
        "check_point": "Check the cleanliness of electrical panel",
        "procedure_text": "Check the cleanliness of electrical panel, If dusty, clean the panel using vacuum cleaner",
        "checking_method": "Manually/Visual",
        "specification": "OK if the electrical panel is clean & free from dust.",
        "frequency": "Q",
    },
    {
        "s_no": "47",
        "area": "HRTC",
        "check_point": "Check two number of air filter of electrical cabinet",
        "procedure_text": "Visual, inspect & clean if the filter is dirty",
        "checking_method": "Manually/Visual",
        "specification": "OK if the filter is clean",
        "frequency": "Q",
    },
    {
        "s_no": "48",
        "area": "HRTC",
        "check_point": "Check cooling fans of electrical cabinet",
        "procedure_text": "Visual",
        "checking_method": "Manually/Visual",
        "specification": "OK if the cooling fan is working.",
        "frequency": "Q",
    },
    {
        "s_no": "49",
        "area": "HRTC",
        "check_point": "Check the fuses of individual zone",
        "procedure_text": "Visual, check the fuses using multimeter",
        "checking_method": "By Multimeter",
        "specification": "OK if all zones have fuse and fuses are good",
        "frequency": "Q",
    },
    {
        "s_no": "50",
        "area": "HRTC",
        "check_point": "Check finally mould opening and closing, Ejection unit forward and retraction, carriage unit front and back after completing preventive maintenance",
        "procedure_text": "Visual, check the operation of the machine",
        "checking_method": "Manually/Visual",
        "specification": "OK if the machine is operating normally after completing Preventive maintenance",
        "frequency": "Q",
    },
    {
        "s_no": "51",
        "area": "HRTC",
        "check_point": "Check electrical connection for any loose connections.",
        "procedure_text": "Check & tighten the wire terminals in terminal connectors.",
        "checking_method": "Manually/Visual/With Screw Driver",
        "specification": "OK if the electrical connections are tight.",
        "frequency": "H",
    },
)


def normalize_f06_area(value: Optional[str]) -> Optional[str]:
    """
    Map an area name or auxiliary SubCategory / MachineName string (case-insensitive substring match)
    to its canonical STD/MNT/F06 PMCheckItems.area section:
      - 'MAT RECEIVER' (hopper dryer, hot air dryer, twin loader, vacuum loader, mat receiver, matlreceiver)
      - 'MTC'          (mtc, mould/mold temperature controller)
      - 'ROBOT'        (robot, robot arm)
      - 'HRTC'         (hrtc)
      - 'IMM'          (imm, img, img1, img2, injection moulding)
    """
    cleaned = str(value or "").strip().lower()
    if not cleaned:
        return None

    # Check HRTC before MTC so nothing collides
    if "hrtc" in cleaned:
        return "HRTC"
    if (
        "hopper dryer" in cleaned
        or "hopper-dryer" in cleaned
        or "hopper air dryer" in cleaned
        or "hot air dryer" in cleaned
        or "twin loader" in cleaned
        or "twin-loader" in cleaned
        or "vacuum loader" in cleaned
        or "vacuum-loader" in cleaned
        or "mat receiver" in cleaned
        or "mat'l receiver" in cleaned
        or "matlreceiver" in cleaned
        or "material receiver" in cleaned
        or cleaned == "matl"
    ):
        return "MAT RECEIVER"
    if (
        "mould temperature controller" in cleaned
        or "mold temperature controller" in cleaned
        or "mtc" in cleaned
    ):
        return "MTC"
    if "robot" in cleaned:
        return "ROBOT"
    if cleaned in {"imm", "img", "img1", "img2"} or "injection moulding" in cleaned:
        return "IMM"
    return None


def resolve_f06_area_from_sub_machine(sub_machine) -> Optional[str]:
    """Resolve canonical STD/MNT/F06 area from a SubMachineList ORM row (handles MachineId=NULL cleanly)."""
    if sub_machine is None:
        return None
    for candidate in (
        getattr(sub_machine, "SubCategory", None),
        getattr(sub_machine, "MachineName", None),
        f"{getattr(sub_machine, 'SubCategory', '') or ''} {getattr(sub_machine, 'MachineName', '') or ''}",
    ):
        area = normalize_f06_area(candidate)
        if area:
            return area
    return None
