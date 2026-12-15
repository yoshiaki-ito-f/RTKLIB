import argparse
import csv
import struct
from pathlib import Path
from const import (
    C,
    GAL_E5_FREQ,
    GAL_E5b_FREQ,
    GLO_L1_FREQ,
    GLO_L2_FREQ,
    GLO_L1_COEF,
    GLO_L2_COEF,
    L1_FREQ,
    L2_FREQ,
    L5_FREQ
)

# バイナリフォーマット定義
MAGIC = b"OCB1"
VERSION = 1
ENDIAN_TAG = 0x1234

HEADER_FMT = "<4sHHI16s"
RECORD_FMT = "<4B6fi"

HEADER_SIZE =  struct.calcsize(HEADER_FMT)
RECORD_SIZE = struct.calcsize(RECORD_FMT)

assert HEADER_SIZE == 28
assert RECORD_SIZE == 32

REQUIRED_COLUMNS = [
    "prn",
    "freq",
    "az_min",
    "az_max",
    "el_min",
    "el_max",
    "median",
    "code_median",
    "count"
]

# 周波数からバイナリのband値への変換
#  1: L1
#  2: L2
#  3: L5

FREQ_TO_BAND = {
    "1": 1,
    "L1": 1,

    "2": 2,
    "L2":2,
    "E5b":2,
    "B2": 2,

    "3": 3,
    "5": 3,
    "L5": 3,
}

SUPPORTED_SYSTEMS = {
    "G",
    "R",
    "E",
    "J",
    "C"
}

GLO_PRN_CHANNEL_COEFFICIENTS = {
    1: 1,
    2: -4,
    3: 5,
    4: 6,
    5: 1,
    6: -4,
    7: 5,
    8: 6,
    9: -2,
    10: -7,
    11: 0,
    12: -1,
    13: -2,
    14: -7,
    15: 0,
    16: -1,
    17: 4,
    18: -3,
    19: 3,
    20: 2,
    21: 4,
    22: -3,
    23: 3,
    24: 2
}

def get_glonass_channel_coefficient(prn: int) -> int:
    """
    Return the GLONASS channel offset for the given PRN
    """

    if prn not in GLO_PRN_CHANNEL_COEFFICIENTS:
        raise ValueError(f"Unsupported GLONASS PRN: {prn}")
    return GLO_PRN_CHANNEL_COEFFICIENTS[prn]

def lookup_signal_frequency(system: str, band: int, prn: int | None) -> float:
    """
    Return the carrier frequency (Hz) associated with the signal definition. 
    """

    if system in {"G", "J", "C"}:
        if band == 1:
            return L1_FREQ
        elif band == 2:
            return L2_FREQ
        elif band == 3:
            return L5_FREQ
        else:
            raise ValueError(f"Unsupported band {band} for system {system}")
    elif system == "E":
        if band == 1:
            return L1_FREQ
        elif band == 2:
            return GAL_E5b_FREQ
        elif band == 3:
            return GAL_E5_FREQ
        else:
            raise ValueError(f"Unsupported band {band} for system {system}")
    elif system == "R":
        if prn is None:
            raise ValueError("PRN must be specified for GLONASS signals")
        channel = get_glonass_channel_coefficient(prn)
        if band == 1:
            return GLO_L1_FREQ + channel * GLO_L1_COEF
        elif band == 2:
            return GLO_L2_FREQ + channel * GLO_L2_COEF
        else:
            raise ValueError(f"Unsupported band {band} for system {system}")
    else:
        raise ValueError(f"Unsupported system {system}")