import argparse
import csv
import struct
import sys
from pathlib import Path
from const import (
    C,
    BDS_B1I_FREQ,
    BDS_B2I_FREQ,
    BDS_B2a_FREQ,
    GAL_E5a_FREQ,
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
    "E5B":2,  # keys are upper case: parse_band() upper-cases the input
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

# carrier frequency (Hz) per system and band
# band n corresponds to RTKLIB frequency index n-1 (see code2freq_*() in rtkcmn.c)
SIGNAL_FREQUENCIES = {
    "G": {1: L1_FREQ, 2: L2_FREQ, 3: L5_FREQ},                 # L1, L2, L5
    "J": {1: L1_FREQ, 2: L2_FREQ, 3: L5_FREQ},                 # L1, L2, L5
    "E": {1: L1_FREQ, 2: GAL_E5b_FREQ, 3: GAL_E5a_FREQ},       # E1, E5b, E5a
    "C": {1: BDS_B1I_FREQ, 2: BDS_B2I_FREQ, 3: BDS_B2a_FREQ},  # B1I, B2I/B2b, B2a
}

def lookup_signal_frequency(system: str, band: int, prn: int | None) -> float:
    """
    Return the carrier frequency (Hz) associated with the signal definition. 
    """

    if system in SIGNAL_FREQUENCIES:
        table = SIGNAL_FREQUENCIES[system]
        if band not in table:
            raise ValueError(f"Unsupported band {band} for system {system}")
        return table[band]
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

def median_to_cycles(median: float, frequency: float) -> float:
    """
    Convert a median value (in meters) to cycles given the signal frequency (Hz).
    """
    return median * frequency / C

def convert_phase_values_to_cycles(records: list[dict]) -> list[dict]:
    """
    Transform the phase value from meters to cycles for each record in the list.
    """

    for record in records:
        system = chr(record["sys"])
        frequency = lookup_signal_frequency(system, record["band"], record.get("prn"))
        record["ph"] = median_to_cycles(record["ph"], frequency)
    return records

def pack_header(record_count: int) -> bytes:
    """
    Create the binary header for the MHM correction table
    """

    return struct.pack(
        HEADER_FMT,
        MAGIC,
        VERSION,
        ENDIAN_TAG,
        record_count,
        b"\x00" * 16
    )

def pack_record(record: dict) -> bytes:
    """
    pack a single record into its binary representation
    """

    return struct.pack(
        RECORD_FMT,
        record["sys"],
        record["prn"],
        record["band"],
        0,
        record["el_lo"],
        record["el_hi"],
        record["az_lo"],
        record["az_hi"],
        record["ph"],
        record["pr"],
        record["count"]
    )

# CSV値のパース
def get_required(row: dict, name: str, line_no: int) -> str:
    """
    Get a required field from a CSV row.

    Args:
        row (dict): The CSV row as a dictionary.
        name (str): The name of the required field.
        line_no (int): The line number in the CSV file for error reporting.

    Returns:
        str: The value of the required field.

    Raises:
        ValueError: If the field is missing or empty.
    """
    if name not in row:
        raise ValueError(f"Missing required field '{name}' at line {line_no}")
    
    value = row[name]
    if value is None:
        raise ValueError(f"Required field '{name}' is empty at line {line_no}")
    
    value = value.strip()
    if value == "":
        raise ValueError(f"Required field '{name}' is empty at line {line_no}")

    return value

def parse_float(row: dict, name: str, line_no: int) -> float:
    """
    Parse a float value from a CSV row.

    Args:
        row (dict): The CSV row as a dictionary.
        name (str): The name of the field to parse.
        line_no (int): The line number in the CSV file for error reporting.

    Returns:
        float: The parsed float value.

    Raises:
        ValueError: If the field is missing, empty, or cannot be converted to float.
    """
    value_str = get_required(row, name, line_no)
    try:
        return float(value_str)
    except ValueError:
        raise ValueError(f"Invalid float value for field '{name}' at line {line_no}")
    

def parse_int(row: dict, name: str, line_no: int) -> int:
    """
    Parse an integer value from a CSV row.

    Args:
        row (dict): The CSV row as a dictionary.
        name (str): The name of the field to parse.
        line_no (int): The line number in the CSV file for error reporting.

    Returns:
        int: The parsed integer value.

    Raises:
        ValueError: If the field is missing, empty, or cannot be converted to int.
    """
    value_str = get_required(row, name, line_no)
    try:
        return int(float(value_str))
    except ValueError:
        raise ValueError(f"Invalid integer value for field '{name}' at line {line_no}")

def round_coordinate(value: float, precision: int = 4) -> float:
    """
    Round a coordinate value to the specified precision.

    Args:
        value (float): The coordinate value to round.
        precision (int, optional): The number of decimal places to round to. Defaults to 4.

    Returns:
        float: The rounded coordinate value.
    """
    return round(value, precision)

def parse_prn(value: str) -> tuple[int, int]:
    """
    Parse a PRN (Pseudo-Random Noise) identifier from a string.

    G13 -> (ord("G"), 13)
    R02 -> (ord("R"), 2)

    Args:
        value (str): The PRN string in the format "SYS-PRN" (e.g., "G13").
    Returns:
        tuple[int, int]: A tuple containing the system identifier and PRN number.

    Raises:
        ValueError: If the PRN string is not in the correct format.
    """
    text = value.strip().upper()
    if len(text) < 2:
        raise ValueError(f"Invalid PRN value '{value}'")
    system = text[0]

    if system not in SUPPORTED_SYSTEMS:
        raise ValueError(f"Unsupported system '{system}' in PRN value '{value}'")
    satellite_text = text[1:]

    try:
        prn = int(satellite_text)
    except ValueError:
        raise ValueError(f"Invalid PRN value '{value}'")
    if not 1 <= prn <= 255:
        raise ValueError(f"Invalid PRN value '{value}'")
    return ord(system), prn

def parse_band(value) -> int:
    """
    Parse a frequency band identifier from a string.

    Args:
        value (str): The band string (e.g., "L1", "E5b", "B2").

    Returns:
        int: The corresponding band number.

    Raises:
        ValueError: If the band string is not recognized.
    1, L1 -> 1
    2, L2 -> 2
    E5b -> 2
    B2 -> 2,
    3,5,L3 -> 3
    """
    text = str(value).strip().upper()
    if text not in FREQ_TO_BAND:
        raise ValueError(f"Unrecognized frequency band '{value}'")
    return FREQ_TO_BAND[text]

# read CSV
def read_csv_records(csv_path: str | Path) -> list[dict]:
    """
    Read CSV records from a file.

    Args:
        csv_path (str | Path): The path to the CSV file.

    Returns:
        list[dict]: A list of dictionaries representing the CSV records.
    cols = [
        prn,
        freq,
        az_min,
        az_max,
        el_min,
        el_max,
        median,
        code_median,
        count
    ]
    """
    records = []
    csv_path = Path(csv_path)

    with csv_path.open("r", newline='', encoding='utf-8-sig') as csvfile:
        reader = csv.DictReader(csvfile)
        if reader.fieldnames is None:
            raise RuntimeError(f"No fieldnames found in CSV file '{csv_path}'")
        
        # normalize headers
        norimalized_filenames = [
            fieldname.strip().lower() for fieldname in reader.fieldnames if fieldname is not None
        ]
        for column in REQUIRED_COLUMNS:
            if column not in norimalized_filenames:
                raise RuntimeError(f"Missing required column '{column}' in CSV file '{csv_path}'")
        for line_no, raw_row in enumerate(reader, start=2):  # start=2 to account for header line
            row = {
                key.strip().lower(): (
                    value.strip() if value is not None else ""
                )
                for key, value in raw_row.items()
                if key is not None
            }
            try:
                sys_value, prn = parse_prn(
                    get_required(row, "prn", line_no)
                )
                band = parse_band(
                    get_required(row, "freq", line_no)
                )

                az_lo = round_coordinate(
                    parse_float(row, "az_min", line_no)
                )
                az_hi = round_coordinate(
                    parse_float(row, "az_max", line_no)
                )
                el_lo = round_coordinate(
                    parse_float(row, "el_min", line_no)
                )
                el_hi = round_coordinate(
                    parse_float(row, "el_max", line_no)
                )
                # not convert unit or sign
                ph = parse_float(row, "median", line_no)
                pr = parse_float(row, "code_median", line_no)
                
                count = parse_int(row, "count", line_no)

                records.append({
                    "sys": sys_value,
                    "prn": prn,
                    "band": band,
                    "az_lo": az_lo,
                    "az_hi": az_hi,
                    "el_lo": el_lo,
                    "el_hi": el_hi,
                    "ph": ph,  # meter here, converted to cycle in convert()
                    "pr": pr,
                    "count": count
                })
            except Exception as e:
                raise RuntimeError(f"Error parsing line {line_no} in CSV file '{csv_path}': {e}")
    return records

# create binary file

def build_binary(records: list[dict]) -> bytes:
    """
    create an MHM correlation binary from the given records
    
    Header: 28 bytes
    Record: 32 x number of records (nrec)
    """
    nrec = len(records)

    header = pack_header(nrec)

    record_data = bytearray()

    for record in records:
        record_data.extend(pack_record(record))
    
    binary = header + bytes(record_data)
    expected_size = HEADER_SIZE + RECORD_SIZE * nrec

    if len(binary) != expected_size:
        raise RuntimeError(f"Binary size mismatch: expected {expected_size}, got {len(binary)}")
    
    return binary

def convert(csv_path: str | Path, bin_path: str | Path) ->dict:
    records = read_csv_records(csv_path)

    if not records:
        raise RuntimeError(f"No records found in CSV file '{csv_path}'")

    # str2str subtracts ph from L in cycles: convert phase medians from meters
    convert_phase_values_to_cycles(records)

    binary = build_binary(records)

    with open(bin_path, "wb") as f:
        f.write(binary)
    info = {
        "input": str(csv_path),
        "output": str(bin_path),
        "version": VERSION,
        "record_count": len(records),
        "header_size": HEADER_SIZE,
        "record_size": RECORD_SIZE,
        "file_size": len(binary)
    }

    print("Converted successfully")
    print(f"  input       : {info['input']}")
    print(f"  output      : {info['output']}")
    print(f"  version     : {info['version']}")
    print(f"  record count: {info['record_count']}")
    print(f"  header size : {info['header_size']}")
    print(f"  record size : {info['record_size']}")
    print(f"  file size   : {info['file_size']}")
    return info

def main():
    parser = argparse.ArgumentParser(description="Convert MHM CSV to binary")
    parser.add_argument("csv_path", help="Path to input CSV file")
    parser.add_argument("bin_path", help="Path to output binary file")
    args = parser.parse_args()

    try:
        convert(args.csv_path, args.bin_path)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    return 0

if __name__ == "__main__":
    sys.exit(main())
