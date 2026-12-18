"""
Generate a dummy MHM correction binary (OCB1) for verification, and a
canceling binary whose phase/range corrections are multiplied by -1.

    python create_dummy_mhm.py OUTPUT.bin [--cycle-amp 0.5] [--range-amp 0.5] [--seed N]

outputs:
    OUTPUT.bin        : dummy corrections, uniform random in [-amp, +amp]
    OUTPUT_dummy.bin  : canceling corrections (ph, pr multiplied by -1)

grid    : PRN_LIST (const.py) x band {1:L1, 2:L2} x el 0-90 x az 0-360, 5 deg step
units   : ph in cycle (written as is), pr in meter (same as obscorr.c)
"""
import argparse
import random
import sys
from pathlib import Path

from const import PRN_LIST
from mhm_csv2bin import (
    HEADER_SIZE,
    RECORD_SIZE,
    VERSION,
    build_binary,
    parse_prn,
)

GRID_STEP_DEG = 5.0
EL_RANGE_DEG = (0.0, 90.0)
AZ_RANGE_DEG = (0.0, 360.0)
BANDS = (1, 2)  # obscorr.c supports L1/L2 only (OBSCORR_NBAND=2)
DUMMY_COUNT = 1
DEFAULT_AMP = 0.5


def grid_bounds(lo: float, hi: float, step: float) -> list[tuple[float, float]]:
    """
    Return the (lower, upper) bounds of each grid cell between lo and hi.
    """
    n = int(round((hi - lo) / step))
    return [(lo + i * step, lo + (i + 1) * step) for i in range(n)]


def generate_records(cycle_amp: float, range_amp: float,
                     rng: random.Random) -> list[dict]:
    """
    Generate dummy correction records with uniformly distributed values.
    ph: [-cycle_amp, +cycle_amp] (cycle), pr: [-range_amp, +range_amp] (m)
    """
    el_cells = grid_bounds(*EL_RANGE_DEG, GRID_STEP_DEG)
    az_cells = grid_bounds(*AZ_RANGE_DEG, GRID_STEP_DEG)
    records = []

    for prn_text in PRN_LIST:
        sys_value, prn = parse_prn(prn_text)
        for band in BANDS:
            for el_lo, el_hi in el_cells:
                for az_lo, az_hi in az_cells:
                    records.append({
                        "sys": sys_value,
                        "prn": prn,
                        "band": band,
                        "el_lo": el_lo,
                        "el_hi": el_hi,
                        "az_lo": az_lo,
                        "az_hi": az_hi,
                        "ph": rng.uniform(-cycle_amp, cycle_amp),
                        "pr": rng.uniform(-range_amp, range_amp),
                        "count": DUMMY_COUNT,
                    })
    return records


def negate_records(records: list[dict]) -> list[dict]:
    """
    Return a copy of the records with ph and pr multiplied by -1.
    """
    return [{**record, "ph": -record["ph"], "pr": -record["pr"]}
            for record in records]


def dummy_path(bin_path: Path) -> Path:
    """
    out.bin -> out_dummy.bin
    """
    return bin_path.with_name(bin_path.stem + "_dummy.bin")


def write_binary(path: Path, records: list[dict]) -> int:
    binary = build_binary(records)
    with open(path, "wb") as f:
        f.write(binary)
    return len(binary)


def non_negative_float(value: str) -> float:
    try:
        x = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"invalid float value '{value}'")
    if x < 0.0:
        raise argparse.ArgumentTypeError(f"amplitude must be >= 0: {value}")
    return x


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Generate dummy MHM correction binary and its canceling binary")
    parser.add_argument("output", help="Path to output binary file (*.bin)")
    parser.add_argument("--cycle-amp", type=non_negative_float, default=DEFAULT_AMP,
                        help=f"amplitude of phase correction (cycle) (default {DEFAULT_AMP})")
    parser.add_argument("--range-amp", type=non_negative_float, default=DEFAULT_AMP,
                        help=f"amplitude of range correction (m) (default {DEFAULT_AMP})")
    parser.add_argument("--seed", type=int, default=None,
                        help="random seed (default: not fixed)")
    args = parser.parse_args()

    out_path = Path(args.output)
    if out_path.suffix.lower() != ".bin":
        print(f"Error: output file must be *.bin: {out_path}", file=sys.stderr)
        return 1
    cancel_path = dummy_path(out_path)

    try:
        rng = random.Random(args.seed)
        records = generate_records(args.cycle_amp, args.range_amp, rng)
        size = write_binary(out_path, records)
        cancel_size = write_binary(cancel_path, negate_records(records))
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1

    print("Generated successfully")
    print(f"  output      : {out_path} ({size} bytes)")
    print(f"  cancel      : {cancel_path} ({cancel_size} bytes)")
    print(f"  version     : {VERSION}")
    print(f"  record count: {len(records)}")
    print(f"  header size : {HEADER_SIZE}")
    print(f"  record size : {RECORD_SIZE}")
    print(f"  grid step   : {GRID_STEP_DEG} deg")
    print(f"  cycle amp   : {args.cycle_amp} cycle")
    print(f"  range amp   : {args.range_amp} m")
    print(f"  seed        : {args.seed}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
