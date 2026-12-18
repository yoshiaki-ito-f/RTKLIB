from enum import Enum


class PosMode(Enum):
    SINGLE = 0
    DGPS = 1
    KINEMATIC = 2
    STATIC = 3
    STATICSTART = 4
    MOVINGBASE = 5
    FIXED = 6
    PPPKINE = 7
    PPPSTATIC = 8
    PPPFIXED = 9
    DSTATIC = 10
    DAILY = 11


class Software(Enum):
    RTKLIB = 0
    MALIB = 1
    GIPSYX = 2
    PRIDE = 3


class QFlag(Enum):
    NONE = 0
    FIXED = 1
    FLOAT = 2
    SBAS = 3
    DGPS = 4
    SINGLE = 5
    PPP = 6


L1_FREQ = 1.57542 * (10**9)  # GPS, Galileo, QZSS
L2_FREQ = 1.22760 * (10**9)  # GPS, QZSS
L5_FREQ = 1.17645 * (10**9)  # GPS, QZSS
GAL_E5a_FREQ = 1.17645 * (10**9)  # ?5?
GAL_E5b_FREQ = 1.20714 * (10**9)  # ?7?
GAL_E5_FREQ = 1.191795 * (10**9)  # E5a+E5b, ?8?
GAL_E6_FREQ = 1.27875 * (10**9)  # E6, ?6?
BDS_B1I_FREQ = 1.561098 * (10**9)  # BDS B1I (RTKLIB freq index 0)
BDS_B2I_FREQ = 1.20714 * (10**9)  # BDS B2I/B2b (RTKLIB freq index 1)
BDS_B2a_FREQ = 1.17645 * (10**9)  # BDS B2a (RTKLIB freq index 2)
GLO_L1_FREQ = 1602.00 * (10**6)
GLO_L1_COEF = 0.5625 * (10**6)
GLO_L2_FREQ = 1246.00 * (10**6)
GLO_L2_COEF = 0.4375 * (10**6)
GLO_L3_FREQ = 1202.025 * (10**6)
C = 2.99792458 * (10**8)
PRN_LIST = [
    "G01",
    "G02",
    "G03",
    "G04",
    "G05",
    "G06",
    "G07",
    "G08",
    "G09",
    "G10",
    "G11",
    "G12",
    "G13",
    "G14",
    "G15",
    "G16",
    "G17",
    "G18",
    "G19",
    "G20",
    "G21",
    "G22",
    "G23",
    "G24",
    "G25",
    "G26",
    "G27",
    "G28",
    "G29",
    "G30",
    "G31",
    "G32",
    "R01",
    "R02",
    "R03",
    "R04",
    "R05",
    "R06",
    "R07",
    "R08",
    "R09",
    "R10",
    "R11",
    "R12",
    "R13",
    "R14",
    "R15",
    "R16",
    "R17",
    "R18",
    "R19",
    "R20",
    "R21",
    "R22",
    "R23",
    "R24",
    "E01",
    "E02",
    "E03",
    "E04",
    "E05",
    "E06",
    "E07",
    "E08",
    "E09",
    "E10",
    "E11",
    "E12",
    "E13",
    "E14",
    "E15",
    "E16",
    "E17",
    "E18",
    "E19",
    "E20",
    "E21",
    "E22",
    "E23",
    "E24",
    "E25",
    "E26",
    "E27",
    "E28",
    "E29",
    "E30",
    "E31",
    "E32",
    "E33",
    "E34",
    "E35",
    "E36",
    "J01",
    "J02",
    "J03",
    "J04",
    "J05",
    "J06",
    "J07",
]