import os
import pandas as pd
import numpy as np
import datetime as dt
import matplotlib.pyplot as plt
from gps_tool import utc2gpsweek, xyz2dispENV, latlon2xyz, weekseconds2utc
import subprocess
import glob
import gzip
import traceback

C = 2.99792458 * (10**8)


class PositionData(object):
    def __init__(self, radius, flattening) -> None:
        self.radius = radius
        self.flattening = flattening
        self.posfile_name = None
        self.dataframe = None

    def get_dataframe(self):
        return self.dataframe

    def set_dataframe(self, posfile):
        self.posfile_name = posfile
        self.dataframe = posLoader(self.posfile_name)

    def set_gps_datatime(self):
        self.dataframe["gps_datetime"] = pd.to_datetime(
            self.dataframe["GPST"], format="%Y/%m/%d %H:%M:%S.%f"
        )
        self.dataframe["time_str"] = self.dataframe["gps_datetime"].dt.strftime(
            "%Y%m%d%H%M%S"
        )

    def add_xyz(self):
        lat = self.dataframe["latitude"]
        lon = self.dataframe["longitude"]
        h = self.dataframe["height"]
        x, y, z = latlon2xyz(lat, lon, h)
        self.dataframe["X"] = x
        self.dataframe["Y"] = y
        self.dataframe["Z"] = z

    def add_dxyz(self):
        ref_index = 0
        self.dataframe["dX"] = (
            self.dataframe["X"].values - self.dataframe["X"].values[ref_index]
        )
        self.dataframe["dY"] = (
            self.dataframe["Y"].values - self.dataframe["Y"].values[ref_index]
        )
        self.dataframe["dZ"] = (
            self.dataframe["Z"].values - self.dataframe["Z"].values[ref_index]
        )

    def add_dispENV(self):
        lat = self.dataframe["latitude"]
        lon = self.dataframe["longitude"]
        x = self.dataframe["dX"]
        y = self.dataframe["dY"]
        z = self.dataframe["dZ"]
        dE, dN, dV = xyz2dispENV(lat, lon, x, y, z)
        self.dataframe["dE"] = dE
        self.dataframe["dN"] = dN
        self.dataframe["dV"] = dV

    def add_dispH(self):
        self.dataframe["dH"] = np.sqrt(
            self.dataframe["dE"] ** 2 + self.dataframe["dN"] ** 2
        )


def posLoader(posfile):
    data_list = []
    for line in open(posfile).readlines():
        row_list = []
        if line[0] != "%":
            date_str = ""
            for i, data in enumerate(line[:-1].split(" ")):
                if data != "":
                    if i == 0:
                        date_str = data
                    elif i == 1:
                        time_str = data
                        data = date_str + " " + time_str
                    if i > 0:
                        row_list.append(data)
            # row_list = [
            #     line[0:23],
            #     space_remove(line[23:39]),
            #     space_remove(line[39:54]),
            #     space_remove(line[54:65]),
            #     space_remove(line[65:69]),
            #     space_remove(line[69:73]),
            #     space_remove(line[73:82]),
            #     space_remove(line[82:91]),
            #     space_remove(line[91:100]),
            #     space_remove(line[100:109]),
            #     space_remove(line[109:118]),
            #     space_remove(line[118:127]),
            #     space_remove(line[127:134]),
            #     space_remove(line[134:140]),
            # ]
            data_list.append(row_list)
    df_types = {
        "GPST": str,
        "latitude": float,
        "longitude": float,
        "height": float,
        "Q": int,
        "ns": int,
        "sde": float,
        "sdn": float,
        "sdu": float,
        "sdne": float,
        "sdeu": float,
        "sdun": float,
        "age": float,
        "ratio": float,
    }
    df = pd.DataFrame(np.array(data_list))
    # print(data_list)
    df.columns = df_types.keys()
    parse_df = df.astype(df_types)
    return parse_df


def read_sat(statfile, combined_flag=False):
    sat_list = []
    stat_type = "$SAT"
    if os.path.exists(statfile):
        with open(statfile, "r") as f:
            lines = f.readlines()
            line_cnt = len(lines)
            half_index = int(line_cnt / 2) - 1
            cnt = -1
            for line in lines:
                cnt += 1
                if combined_flag and cnt < half_index:
                    continue
                data = line[:-1].split(",")
                # if data[0] == stat_type and float(data[2])%360==0:
                try:
                    if data[0] == stat_type:
                        week = data[1]
                        tow = data[2]
                        sat_id = data[3]
                        frq_id = data[4]
                        az = data[5]
                        el = data[6]
                        resp = data[7]
                        resc = data[8]
                        vsat = data[9]
                        snr = data[10]
                        fix = data[11]  # 0: nodata, 1:fix, 2:float, 3:hold,
                        # slip = data[12]
                        # lock = data[13]
                        # outc = data[14]
                        # slipc = data[15]
                        # rejc = data[16]
                        time = weekseconds2utc(int(week), float(tow))
                        d = {
                            "time": time.split(".")[0],
                            "sat": sat_id,
                            "frq": frq_id,
                            "azimuth": float(az),
                            "elevation": float(el),
                            "valid": vsat,
                            "fix": int(fix),
                            "snr": float(snr),
                            "resp": float(resp),
                            "resc": float(resc),
                            # "slip" :  slip,
                            # "lock" :  lock,
                            # "outc" :  outc,
                            # "slipc" : slipc,
                            # "rejc" :  rejc,
                        }
                        sat_list.append(d)
                except:
                    print(traceback.format_exc())
                    print(line)
                    continue
    if len(sat_list) > 0:
        return pd.DataFrame(sat_list).sort_values(["time", "sat"])
    else:
        return None


def read_refsat(statfile, combined_flag=False):
    sat_list = []
    stat_type = "$REFSAT"
    if os.path.exists(statfile):
        with open(statfile, "r") as f:
            lines = f.readlines()
            line_cnt = len(lines)
            half_index = int(line_cnt / 2) - 1
            cnt = -1
            for line in lines:
                cnt += 1
                if combined_flag and cnt < half_index:
                    continue
                data = line[:-1].split(",")
                # if data[0] == stat_type and float(data[2])%360==0:
                try:
                    if data[0] == stat_type:
                        week = data[1]
                        tow = data[2]
                        frq_id = data[4]
                        sat_id = data[5]
                        az = data[6]
                        el = data[7]
                        time = weekseconds2utc(int(week), float(tow))
                        d = {
                            "time": time.split(".")[0],
                            "sat": sat_id,
                            "frq": frq_id,
                            "azimuth": float(az),
                            "elevation": float(el),
                        }
                        sat_list.append(d)
                except:
                    print(traceback.format_exc())
                    print(line)
                    continue
    if len(sat_list) > 0:
        return pd.DataFrame(sat_list).sort_values(["time", "sat"])
    else:
        return None


def read_ion(statfile, combined_flag=False):
    sat_list = []
    stat_type = "$ION"
    if os.path.exists(statfile):
        with open(statfile, "r") as f:
            lines = f.readlines()
            line_cnt = len(lines)
            half_index = int(line_cnt / 2) - 1
            cnt = -1
            for line in lines:
                cnt += 1
                if cnt < half_index:
                    continue
                data = line[:-1].split(",")
                if data[0] == stat_type:
                    week = data[1]
                    tow = data[2]
                    stat = data[3]
                    sat_id = data[4]
                    az = data[5]
                    el = data[6]
                    ion = data[7]
                    ion_fixed = data[8]
                    time = weekseconds2utc(int(week), float(tow))
                    d = {
                        "time": time.split(".")[0],
                        "sat": sat_id,
                        "stat": stat,
                        "azimuth": float(az),
                        "elevation": float(el),
                        "ion": float(ion),
                        "ion_fixed": float(ion_fixed),
                    }
                    sat_list.append(d)
    if len(sat_list) > 0:
        return pd.DataFrame(sat_list).sort_values(["time", "sat"])
    else:
        return None


def read_trop(statfile, combined_flag=False):
    stat_type = "$TROP"
    if not os.path.exists(statfile):
        return None
    sat_list = []
    with open(statfile, "r") as f:
        lines = f.readlines()
        half_index = len(lines) // 2

        for cnt, line in enumerate(lines):
            if combined_flag and cnt < half_index:
                continue
            data = line.strip().split(",")
            if data[0] == stat_type:
                week, tow, stat, rcv, ztd, ztdf = data[1:7]
                time = weekseconds2utc(int(week), float(tow))
                sat_list.append(
                    {
                        "time": time.split(".")[0],
                        "stat": stat,
                        "rcv": int(rcv),
                        "ztd": float(ztd),
                        "ztd_fixed": float(ztdf),
                    }
                )

    return pd.DataFrame(sat_list).sort_values(["time"]) if sat_list else None


def read_trop_forward(statfile):
    stat_type = "$TROP"
    if not os.path.exists(statfile):
        return None
    sat_list = []
    with open(statfile, "r") as f:
        lines = f.readlines()
        half_index = len(lines) // 2

        for cnt, line in enumerate(lines):
            if cnt >= half_index:
                break
            data = line.strip().split(",")
            if data[0] == stat_type:
                week, tow, stat, rcv, ztd, ztdf = data[1:7]
                time = weekseconds2utc(int(week), float(tow))
                sat_list.append(
                    {
                        "time": time.split(".")[0],
                        "stat": stat,
                        "rcv": int(rcv),
                        "ztd": float(ztd),
                        "ztd_fixed": float(ztdf),
                    }
                )

    return pd.DataFrame(sat_list).sort_values(["time"]) if sat_list else None


def read_trpg(statfile, combined_flag=False):
    sat_list = []
    stat_type = "$TRPG"
    if os.path.exists(statfile):
        with open(statfile, "r") as f:
            lines = f.readlines()
            line_cnt = len(lines)
            half_index = int(line_cnt / 2) - 1
            cnt = -1
            for line in lines:
                cnt += 1
                if combined_flag and cnt < half_index:
                    continue
                data = line[:-1].split(",")
                if data[0] == stat_type:
                    week = data[1]
                    tow = data[2]
                    stat = data[3]
                    rcv = data[4]  # 1:rover, 2:base
                    grad_n = data[5]
                    grad_e = data[6]
                    sd_grad_n = data[7]
                    sd_grad_e = data[8]
                    time = weekseconds2utc(int(week), float(tow))
                    d = {
                        "time": time.split(".")[0],
                        "stat": stat,
                        "grad_e": float(grad_e),
                        "grad_n": float(grad_n),
                        "sd_grad_e": float(sd_grad_e),
                        "sd_grad_n": float(sd_grad_n),
                    }
                    sat_list.append(d)
    if len(sat_list) > 0:
        return pd.DataFrame(sat_list).sort_values(["time"])
    else:
        return None


def read_clk(statfile, combined_flag=False):
    sat_list = []
    stat_type = "$CLK"
    if os.path.exists(statfile):
        with open(statfile, "r") as f:
            lines = f.readlines()
            line_cnt = len(lines)
            half_index = int(line_cnt / 2) - 1
            cnt = -1
            for line in lines:
                cnt += 1
                if cnt < half_index:
                    continue
                data = line[:-1].split(",")
                if data[0] == stat_type:
                    week = data[1]
                    tow = data[2]
                    stat = data[3]
                    rcv = data[4]  # 1:rover, 2:base
                    clk1 = data[5]
                    clk2 = data[6]
                    clk3 = data[7]
                    clk4 = data[8]
                    time = weekseconds2utc(int(week), float(tow))
                    d = {
                        "time": time.split(".")[0],
                        "stat": stat,
                        "rcv": int(rcv),
                        "clk1": float(clk1),
                        "clk2": float(clk2),
                        "clk3": float(clk3),
                        "clk4": float(clk4),
                    }
                    sat_list.append(d)
    if len(sat_list) > 0:
        return pd.DataFrame(sat_list).sort_values(["time"])
    else:
        return None


def read_trace(statfile, combined_flag=False):
    sat_list = []
    stat_type = "1 zdres_sat"
    if os.path.exists(statfile):
        with open(statfile, "r") as f:
            lines = f.readlines()
            line_cnt = len(lines)
            half_index = int(line_cnt / 2) - 1
            cnt = -1
            for line in lines:
                cnt += 1
                if cnt < half_index:
                    continue
                data = line[:-1].split(",")
                if data[0] == stat_type:
                    unixtime = int(data[2])
                    time = dt.datetime.utcfromtimestamp(unixtime)
                    sat = "G{}".format(data[3].zfill(2))
                    resc = float(data[4].split("=")[1])  # m
                    freq = float(data[5].split("=")[1])
                    res_cycle = resc * freq / C
                    index = int(data[6])
                    #     week = data[1]
                    #     tow = data[2]
                    #     stat = data[3]
                    #     rcv = data[4] # 1:rover, 2:base
                    #     clk1 = data[5]
                    #     clk2 = data[6]
                    #     clk3 = data[7]
                    #     clk4 = data[8]
                    #     time = weekseconds2utc(int(week), float(tow))
                    d = {
                        "time": time.strftime("%Y/%m/%d %H:%M:%S"),
                        "sat": sat,
                        "resc": resc,
                        "res_cycle": res_cycle,
                        "freq": freq,
                        "index": index,
                    }
                    sat_list.append(d)
    if len(sat_list) > 0:
        return pd.DataFrame(sat_list).sort_values(["time"])
    else:
        return None


def merge_pos_df(df1, df2, overlap_start, overlap_end):
    overlap_df = df1[
        (df1["gps_datetime"] >= overlap_start) & (df1["gps_datetime"] <= overlap_end)
    ]
    for col in ["dE", "dN", "dV", "dH", "X", "Y", "Z", "dX", "dY", "dZ"]:
        mean_val = overlap_df[col].mean()
        df2[col] += mean_val
    merged_df = pd.concat(
        [
            df1[df1["gps_datetime"] < overlap_start],
            df2[df2["gps_datetime"] >= overlap_start],
        ]
    )
    return merged_df


def posfile2df(posfile):
    pos = PositionData(6378137, 1 / 298.257222101)
    pos.set_dataframe(posfile)
    pos.set_gps_datatime()
    pos.add_xyz()
    pos.add_dxyz()
    pos.add_dispENV()
    pos.add_dispH()
    df = pos.get_dataframe()
    df["datetime"] = df["gps_datetime"]
    return df


def get_site_pos(sitefile, sitecode):
    df = pd.read_csv(sitefile)
    df["site"] = df["site"].apply(lambda x: str(x).zfill(4))
    match_df = df[df["site"] == sitecode]
    return {
        "sitename": sitecode,
        "x": match_df["x"].values[0],
        "y": match_df["y"].values[0],
        "z": match_df["z"].values[0],
    }


def regenerate_conf(
    conf_file, pos1, pos2, rover_antname, base_antname, data_datetime, rover=None
):
    """
    相対測位fix用のconfファイルを生成する
    conf_file: file RTKLIB設定ファイル
    pos1, pos2: dict {
        sitename: str
        x: float
        y: float
        z: float
    }
    """
    lines = []
    with open(conf_file, "r") as f:
        for line in f.readlines():
            if "ant1-pos1" in line:
                lines.append("ant1-pos1={}\n".format(pos1["x"]))
            elif "ant1-pos2" in line:
                lines.append("ant1-pos2={}\n".format(pos1["y"]))
            elif "ant1-pos3" in line:
                lines.append("ant1-pos3={}\n".format(pos1["z"]))
            elif "ant2-pos1" in line:
                lines.append("ant2-pos1={}\n".format(pos2["x"]))
            elif "ant2-pos2" in line:
                lines.append("ant2-pos2={}\n".format(pos2["y"]))
            elif "ant2-pos3" in line:
                lines.append("ant2-pos3={}\n".format(pos2["z"]))
            elif "ant1-anttype" in line:
                lines.append("ant1-anttype={}\n".format(rover_antname))
            elif "ant2-anttype" in line:
                lines.append("ant2-anttype={}\n".format(base_antname))
            elif "ant1-postype" in line:
                lines.append("ant1-postype=xyz\n".format(rover_antname))
            elif "ant2-postype" in line:
                lines.append("ant2-postype=xyz\n".format(base_antname))
            elif "file-satantfile" in line:
                lines.append(
                    "file-satantfile=data/ant/I20.atx\n".format(base_antname)
                    # "file-satantfile=data/ant/igs08.atx\n".format(base_antname)
                )
            elif "file-rcvantfile" in line:
                lines.append(
                    "file-rcvantfile=data/ant/I20.atx\n".format(base_antname)
                    # "file-rcvantfile=data/ant/igs08.atx\n".format(base_antname)
                )
            elif "file-blqfile" in line:
                lines.append(
                    "file-blqfile=/home/itoys/work/data/gipsyx/blq/ocnld_coeffs_NAO99\n"
                )
            # elif "stats-prntrop" in line:
            #     zwd_proc = 0.0001
            #     if rover is not None:
            #         zwd_proc, _, __ = calc_trop_proc_from_era5_single_level(
            #             rover, data_datetime
            #         )
            #         if isinstance(zwd_proc, (int, float)) and np.isnan(zwd_proc):
            #             zwd_proc = 0.0001

            # try:
            #     lat, lon, h = xyz2latlonheight(pos1["x"], pos1["y"], pos1["z"])
            #     # zwd_proc, _, __ = calc_trop_proc_from_amedas(lat, lon, data_datetime)
            #     zwd_proc, _, __ = calc_trop_proc_from_mesh(lat, lon, data_datetime)
            #     if isinstance(zwd_proc, (int, float)) and np.isnan(zwd_proc):
            #         zwd_proc, _, __ = calc_trop_proc_from_mesh_single_levels(
            #             lat, lon, data_datetime
            #         )
            #     if isinstance(zwd_proc, (int, float)) and np.isnan(zwd_proc):
            #         zwd_proc = 0.0001
            # except:
            #     print(traceback.format_exc())
            #     zwd_proc = 0.0001
            #     lines.append("stats-prntrop={}\n".format(zwd_proc))
            else:
                lines.append(line)
    if "ppp" in conf_file:
        export_filepath = conf_file.replace(
            ".conf", "_{}.conf".format(pos1["sitename"])
        )
    else:
        export_filepath = conf_file.replace(
            ".conf", "_b{}_r{}.conf".format(pos2["sitename"], pos1["sitename"])
        )
    with open(export_filepath, "w") as wf:
        wf.writelines(lines)
    return Path(export_filepath).resolve()


def get_ant_name(sitecode, obsfile_pattern):
    sb_files = []
    gsi_files = []
    if "rnx" in obsfile_pattern:
        sb_files = glob.glob(obsfile_pattern.replace("%n", "*"))
    else:
        gsi_files = glob.glob(obsfile_pattern.replace("%n", "*"))
    ant_name = ""
    if len(gsi_files) > 0:
        with open(gsi_files[0], "r") as f:
            for line in f.readlines():
                if "ANT # / TYPE" in line:
                    item_list = split_space_list(line[:-1])
                    ant_name = item_list[0]
    if len(sb_files) > 0:
        if sb_files[0].endswith(".gz"):
            with gzip.open(sb_files[0], "rt") as f:
                for line in f.readlines():
                    if "ANT # / TYPE" in line:
                        item_list = split_space_list(line[:-1])
                        ant_name = item_list[1]
        else:
            with open(sb_files[0], "r") as f:
                for line in f.readlines():
                    if "ANT # / TYPE" in line:
                        item_list = split_space_list(line[:-1])
                        ant_name = item_list[1]
    return ant_name
