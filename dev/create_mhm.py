"""
Create MHM correction files (CSV and OCB1 binary) for each rover.

Required [mhm] keys in the configuration TOML:
    el_grid_size, az_grid_size, el_grid_extend, stacking_days,
    sat_system (satellite system string used in file name patterns)
Optional: az_grid_extend, congruent_flag
"""
import argparse
import csv
import datetime as dt
import glob
import os
import logging
import subprocess
import sys
from multiprocessing import Process
from pathlib import Path
import tomllib

LOGGER = logging.getLogger(__name__)

def exec_cmd(cmd, command_runner=None):
    """
    Run one external command (argument list, no shell) and raise an error if it fails.
    """
    cmd = [str(c) for c in cmd]
    LOGGER.info("Executing command: %s", " ".join(cmd))
    if command_runner is not None:
        return command_runner(cmd)
    return subprocess.run(cmd, check=True)
    
def configure_logging(level=logging.INFO) -> None:
    """
    Configure root logging to write to standard output.
    """
    logging.basicConfig(
        level=level,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        handlers=[logging.StreamHandler(sys.stdout)]
    )

def load_configuration(toml_path: str | Path) -> tuple[dict, Path]:
    """
    Load TOML settings and return the directory used for relative inputs.
    """
    path = Path(toml_path)
    with path.open("rb") as f:
        return tomllib.load(f), path.parent

def load_baseline_definitions(csv_path: str | Path) -> list[dict[str, str]]:
    """
    Read rover/base definitions as rows of strings.
    """

    with Path(csv_path).open("r", newline="", encoding="utf-8-sig") as csv_file:
        reader = csv.DictReader(csv_file)
        if reader.fieldnames is None:
            raise ValueError("CSV file has no header")
        required = { "rover", "base", "rover_file_pattern", "base_file_pattern" }
        missing = required.difference(reader.fieldnames)
        if missing:
            raise ValueError(f"CSV file is missing required columns: {missing}")
        rows = list(reader)
    if not rows:
        raise ValueError("Baseline CSV contains no rover/base rows")
    return rows


def calculate_stack_period(now: dt.datetime, stacking_days: int) -> tuple[dt.datetime, dt.datetime]:
    """
    Calculate the start and end of the stacking period based on the current time and stacking days.
    """
    end = now
    start = now - dt.timedelta(days=stacking_days)
    return start, end

def resolve_input_path(config_dir: str | Path, configured_path: str) -> str:
    """
    Resolve the input path relative to the configuration directory if it is not absolute.
    """
    path = Path(configured_path)
    if not path.is_absolute():
        path = Path(config_dir) / path
    return str(path)

def cleanup(work_dir: str, datetime_str: str) -> None:
    data_datetime = dt.datetime.strptime(datetime_str, "%Y%j")
    mhm_csv_file_pattern = os.path.join(
        work_dir,
        f"*00_{data_datetime.strftime('%Y%m%d')}*_mhm_stacked.csv"
    )
    pos_file_pattern = os.path.join(work_dir, "*.pos")
    stat_file_pattern = os.path.join(work_dir, "*.pos.stat")
    LOGGER.info("Cleaning up files matching patterns:")
    LOGGER.info("MHM CSV: %s", mhm_csv_file_pattern)
    LOGGER.info("POS: %s", pos_file_pattern)
    LOGGER.info("STAT: %s", stat_file_pattern)

    for pattern in [mhm_csv_file_pattern, pos_file_pattern, stat_file_pattern]:
        for file_path in glob.glob(pattern):
            try:
                os.remove(file_path)
                LOGGER.info("Deleted file: %s", file_path)
            except OSError as e:
                LOGGER.error("Error deleting file %s: %s", file_path, e)

def reduce_stat_file(stat_file: str) -> None:
    """
    pos.statファイルを衛星残差行のみをフィールドを限定して抽出する
    """
    stat_path = Path(stat_file)
    tmp_path = stat_path.with_name(stat_path.name + ".dat")

    with stat_path.open("r", encoding="utf-8") as f_in, tmp_path.open("w", encoding="utf-8") as f_out:

        for line in f_in:
            if "$SAT" not in line:
                continue
            
            line = line.replace(",", " ")
            fields = line.split()
            fields = fields[:12]  # 衛星残差行の最初の12フィールドのみを抽出
            fields += [""] * (12 - len(fields))  # 足りないフィールドを空文字で埋める
            f_out.write(",".join(fields) + "\n")
    os.replace(tmp_path, stat_path)
    LOGGER.debug("Reduced stat file: %s", stat_file)

def build_rtklib_cmd_duration(
    rover_file_pattern: str,
    base_file_pattern: str,
    navfile_pattern: str,
    clk_file_pattern: str,
    sp3_file_pattern: str,
    st_dt: dt.datetime,
    ed_dt: dt.datetime,
    work_dir: str,
    config,
    program: str = "rnx2rtkp",
    file_exists=os.path.exists,
    logger=LOGGER,
):
    """
    Build RTKLIB commands for available rover files in the date interval
    """
    ref_dt = st_dt
    cmd_list = []
    while ref_dt <= ed_dt:
        yyyy = ref_dt.strftime("%Y")
        doy = ref_dt.strftime("%j")
        yy = ref_dt.strftime("%y")

        rover_file = rover_file_pattern.replace("YYYY", yyyy).replace("DDD", doy).replace("yy", yy)
        base_file = base_file_pattern.replace("YYYY", yyyy).replace("DDD", doy).replace("yy", yy)
        nav_file = navfile_pattern.replace("YYYY", yyyy).replace("DDD", doy).replace("yy", yy)
        clk_file = clk_file_pattern.replace("YYYY", yyyy).replace("DDD", doy).replace("yy", yy)
        sp3_file = sp3_file_pattern.replace("YYYY", yyyy).replace("DDD", doy).replace("yy", yy)
        logger.info("Processing files for date: %s, rover_file: %s, base_file: %s", ref_dt, rover_file, base_file)

        if not file_exists(rover_file):
            logger.error("Rover file does not exist: %s, skipping", rover_file)
            ref_dt += dt.timedelta(days=1)
            continue
        
        base = os.path.basename(base_file)[:4]
        rover = os.path.basename(rover_file)[:4]
        posfile = os.path.join(
            work_dir,
            "{yyyy}{doy}_b{base}_r{rover}.pos".format(
                yyyy=yyyy,
                doy=doy,
                base=base,
                rover=rover
            )
        ) 
        cmd = [
            program,
            "-k",
            config,
            "-o",
            posfile,
            rover_file,
            base_file,
            nav_file,
            clk_file,
            sp3_file
        ]
        cmd_list.append(cmd)
        ref_dt += dt.timedelta(days=1)
    return cmd_list
        
def create_file_manager(**kwargs):

    from resc_tool import MHMModFileManager
    return MHMModFileManager(**kwargs)


class MHMWorkflow:
    """
    Orchestrate positioning and MHM export independently for each rover
    """
    def __init__(self, config, config_dir, logger=LOGGER, clock=dt.datetime.now, command_runner=None, process_factory=Process, manager_factory=create_file_manager, file_exists=os.path.exists, globber=glob.glob, stat_reducer=reduce_stat_file):
        self.config = config
        self.config_dir = config_dir
        self.logger = logger
        self.clock = clock
        self.command_runner = command_runner
        self.process_factory = process_factory
        self.manager_factory = manager_factory
        self.file_exists = file_exists
        self.globber = globber
        self.stat_reducer = stat_reducer
    
    def _create_manager(self, rover, bases, stack_start, stack_end):
        mhm_config = self.config["mhm"]
        manager = self.manager_factory(
            work_dir=self.config["processing"]["work_dir"],
            rover=rover,
            base_list=bases,
            sat_system=mhm_config["sat_system"],
            casename=f"{rover}_el{mhm_config['el_grid_size']}_az{mhm_config['az_grid_size']}_ex{mhm_config['el_grid_extend']}_d{mhm_config['stacking_days']}",
            el_grid_size=mhm_config['el_grid_size'],
            az_grid_size=mhm_config['az_grid_size'],
            el_grid_extend=mhm_config['el_grid_extend'],
            az_grid_extend=mhm_config.get('az_grid_extend', mhm_config['az_grid_size']),
        )
        start_text = stack_start.strftime("%Y-%m-%d %H:%M:%S")
        end_text = stack_end.strftime("%Y-%m-%d %H:%M:%S")
        manager.set_duration(start_text, end_text, start_text, end_text)
        return manager

    def _join_processes(self, processes):
        for p in processes:
            p.join()
        for p in processes:
            if p.exitcode != 0:
                raise RuntimeError(f"Process {p.name} exited with code {p.exitcode}")

    def _run_positioning_commands(self, cmd_list):
        worker_limit = int(self.config["processing"]["workers"])
        if worker_limit < 1:
            raise ValueError("processing.workers must be greater than zero")
        processes = []
        for cmd in cmd_list:
            process = self.process_factory(
                target=exec_cmd,
                args=(cmd, self.command_runner)
            )
            process.start()
            processes.append(process)
            if len(processes) == worker_limit:
                self._join_processes(processes)
                processes = []
        if processes:
            self._join_processes(processes)
    
    def _positioning_commands(self, rows, manager, stack_start, stack_end):
        positioning = self.config["positioning"]
        work_dir = manager.get_work_dir()
        shared_patterns = {
            key: resolve_input_path(self.config_dir, positioning[key])
            for key in ("navfile_path", "clk_path", "sp3_path")
        }
        config_path = resolve_input_path(self.config_dir, positioning["conf_path"])
        commands = []

        for row in rows:
            commands.extend(build_rtklib_cmd_duration(
                resolve_input_path(self.config_dir, row["rover_file_pattern"]),
                resolve_input_path(self.config_dir, row["base_file_pattern"]),
                shared_patterns["navfile_path"],
                shared_patterns["clk_path"],
                shared_patterns["sp3_path"],
                stack_start,
                stack_end,
                work_dir,
                config_path,
                program=positioning["program"],
                file_exists=self.file_exists,
                logger=self.logger
            ))
        return commands
    
    def _export_rover(self, manager, rover):
        work_dir = manager.get_work_dir()
        stat_pattern = os.path.join(work_dir, "*.pos.stat")
        stat_files = self.globber(stat_pattern)
        if len(stat_files) == 0:
            raise FileNotFoundError("No .pos.stat files found in work directory")
        for stat_file in stat_files:
            self.stat_reducer(stat_file)
            self.logger.info(f"Reduced stat file: {stat_file}")
        
        mhm_path = manager.build_mhm_filepath("mhm_stacked")
        mhm_config = self.config["mhm"]
        mhm_program = "mstat2mhm"
        if mhm_config.get("congruent_flag"):
            mhm_program = "mstat2congruentmhm"
        mhm_command = [
            mhm_program,
            "-azGridSize",
            mhm_config["az_grid_size"],
            "-elGridSize",
            mhm_config["el_grid_size"],
            "-elGridExtend",
            mhm_config["el_grid_extend"],
            "-outputPath",
            mhm_path,
            "-statPath",
            stat_pattern  # expanded by the MHM tool itself (no shell)
        ]
        self.logger.info("Running MHM command for rover %s", rover)
        exec_cmd(mhm_command, self.command_runner)

        if not self.file_exists(mhm_path):
            raise FileNotFoundError(f"MHM file was not generated: {mhm_path}")
        
        bin_path = str(Path(mhm_path).with_suffix(".bin"))
        converter = Path(__file__).with_name("mhm_csv2bin.py")
        bin_command = [
            sys.executable,
            converter,
            mhm_path,
            bin_path
        ]
        self.logger.info("Converting MHM CSV to binary: %s", mhm_path)
        exec_cmd(bin_command, self.command_runner)

        if not self.file_exists(bin_path):
            raise FileNotFoundError(f"MHM binary file was not generated: {bin_path}")
        return {
            "csv": mhm_path,
            "bin": bin_path,
            "stat_count": len(stat_files)
        }
    
    def run(self, baseline_rows, target_date_str=None):
        if target_date_str:
            # an invalid format raises ValueError instead of silently using today
            target_dt = dt.datetime.strptime(target_date_str, "%Y-%m-%d")
        else:
            target_dt = self.clock()
        stack_start, stack_end = calculate_stack_period(target_dt, self.config["mhm"]["stacking_days"])
        self.logger.info("Stacking from %s to %s", stack_start, stack_end)

        rover_names = dict.fromkeys([row["rover"] for row in baseline_rows])
        results = {}
        for rover in rover_names:
            rover_rows = [row for row in baseline_rows if row["rover"] == rover]
            bases = list(dict.fromkeys([row["base"] for row in rover_rows]))
            self.logger.info("Processing rover %s with bases: %s", rover, ", ".join(bases))
            manager = self._create_manager(rover, bases, stack_start, stack_end)
            commands = self._positioning_commands(rover_rows, manager, stack_start, stack_end)
            self._run_positioning_commands(commands)
            results[rover] = self._export_rover(manager, rover)
            rover_work_dir = os.path.join(self.config["processing"]["work_dir"], manager.casename)
            cleanup(rover_work_dir, target_dt.strftime("%Y%j"))
        return results
    
def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="Create MHM files")
    parser.add_argument("config_toml", help="Path to the configuration TOML file")
    parser.add_argument("--log-level", type=str.upper, choices=["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"], default="INFO", help="Set the logging level")
    parser.add_argument("--target-date", type=str, help="Target date in YYYY-MM-DD format", default=None)
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    configure_logging(args.log_level)
    try:
        config, config_dir = load_configuration(args.config_toml)
        baseline_path = resolve_input_path(config_dir, config["positioning"]["baseline_file"])
        baseline_rows = load_baseline_definitions(baseline_path)
        workflow = MHMWorkflow(config, config_dir)
        workflow.run(baseline_rows, args.target_date)
    except Exception as e:
        logging.error("An error occurred: %s", e)
        sys.exit(1)

if __name__ == "__main__":
    raise SystemExit(main())
