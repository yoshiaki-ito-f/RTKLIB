import datetime as dt
from gps_tool import weekday2utc
import os
import glob
import traceback
import gzip


def convert_readable_duration(seconds):
    """
    seconds: int
    seconds < 60 - return '{seconds}'S
    60 <= seconds < 3600 - return '{minutes}M'
    3600 <= seconds < 86400 - return '{hours}H'
    86400 <= seconds - return '{days}D'
    Convert seconds to a human-readable format.
    """
    if seconds < 60:
        return f"{seconds:02d}S"
    elif seconds < 3600:
        minutes = seconds // 60
        return f"{minutes:02d}M"
    elif seconds < 86400:
        hours = seconds // 3600
        return f"{hours:02d}H"
    else:
        days = seconds // 86400
        return f"{days:02d}D"


def parse_rinex_v2(fn):
    """
    Parse RINEX file name in version 2
    CCCCDDDH.yy[o|n|g|l|q|d|p]
    """
    site_code = fn[0:4]
    doy = int(fn[4:7])
    h = fn[7]
    ext = fn.split(".")[-1]
    yy = ext[0:2]
    year = int("20{}".format(yy))
    data_datetime = dt.datetime(year, 1, 1) + dt.timedelta(days=doy - 1)
    return site_code, data_datetime


def parse_rinex_v3(fn):
    """
    Parse RINEX file name in version
    CCCC00III_S_YYYYDDDHHMM_01D_30S_MO.rnx
    012345678901234567890123456789012345
    """
    site_code = fn[0:4]
    data_type = fn[5:8]
    year = int(fn[12:16])
    doy = int(fn[16:19])
    hhmm = fn[19:23]
    data_datetime = (
        dt.datetime(year, 1, 1)
        + dt.timedelta(days=doy - 1)
        + dt.timedelta(hours=int(hhmm[0:2]), minutes=int(hhmm[2:4]))
    )
    return site_code, data_datetime


def parse_rinex_v3_all(fn):
    """
    Parse RINEX file name in version
    CCCC00III_S_YYYYDDDHHMM_01D_30S_MO.rnx
    012345678901234567890123456789012345
    """
    site_code = fn[0:4]
    data_type = fn[5:8]
    year = int(fn[12:16])
    doy = int(fn[16:19])
    hhmm = fn[19:23]
    duration_str = fn[24:27]
    interval_str = fn[28:31]
    data_datetime = (
        dt.datetime(year, 1, 1)
        + dt.timedelta(days=doy - 1)
        + dt.timedelta(hours=int(hhmm[0:2]), minutes=int(hhmm[2:4]))
    )
    return site_code, data_datetime, duration_str, interval_str


def parse_product_rinex_v3(fn):
    """
    COD0MGXFIN_YYYYDDD0000_01D_05M_ORB.sp3
    """
    datetime_str = fn.split("_")[1]
    yyyydoy = int(datetime_str[0:7])
    return yyyydoy


def parse_product_rinex_v2(fn):
    """
    COMwwwwd.[bia|clk|dcb|eph|erp|obx]
    CODwwwwd.[bia|clk|dcb|eph|erp|obx]
    """
    wwww = fn[3:7]
    d = fn[7]
    return weekday2utc(int(wwww), int(d))


def build_product_rinex_v3(yyyydoy, data_type):
    """
    clk: COD0MGXFIN_YYYYDDD0000_01D_30S_CLK.clk
    eph: COD0MGXFIN_YYYYDDD0000_01D_05M_ORB.sp3
    erp: COD0MGXFIN_YYYYDDD0000_01D_12H_ERP.erp
    obx: COD0MGXFIN_YYYYDDD0000_01D_30S_ATT.obx
    bia: COD0MGXFIN_YYYYDDD0000_01D_01D_OSB.bia
    dcb: COD0MGXFIN_YYYYDDD0000_01D_01D_DCB.dcb
    """
    year = str(yyyydoy)[:4]
    doy = str(yyyydoy)[4:]
    if data_type == "clk":
        return f"COD0MGXFIN_{year}{doy}0000_01D_30S_CLK.clk"
    elif data_type == "eph":
        return f"COD0MGXFIN_{year}{doy}0000_01D_05M_ORB.sp3"
    elif data_type == "erp":
        return f"COD0MGXFIN_{year}{doy}0000_01D_12H_ERP.erp"
    elif data_type == "obx":
        return f"COD0MGXFIN_{year}{doy}0000_01D_30S_ATT.obx"
    elif data_type == "bia":
        return f"COD0MGXFIN_{year}{doy}0000_01D_01D_OSB.bia"
    elif data_type == "dcb":
        return f"COD0MGXFIN_{year}{doy}0000_01D_01D_DCB.dcb"
    else:
        raise ValueError("Unknown data type")


def build_rinex_v2(site_code, data_datetime, ext="o"):
    """
    Build RINEX file name in version 2
    CCCCDDDH.yy[o|n|g|l|q|d]
    """
    doy = data_datetime.timetuple().tm_yday
    year = data_datetime.year
    yy = str(year)[2:4]
    return "{}{:03d}0.{}{}".format(site_code, doy, yy, ext)


def build_rinex_v3(site_code, data_datetime, data_type, interval):
    """
    Build RINEX file name in version 3
    CCCC00III_S_YYYYDDDHHMM_01D_30S_MO.rnx
    """
    doy = data_datetime.timetuple().tm_yday
    year = data_datetime.year
    yy = str(year)[2:4]
    hhmm = data_datetime.strftime("%H%M")
    return "{}00{}_S_{}{:03d}{}_01D_{}S_MO.rnx".format(
        site_code, data_type, year, doy, hhmm, interval
    )


def build_rinex_duration_v3(
    site_code, data_datetime, data_type, interval_str, duration_str
):
    """
    Build RINEX file name in version 3
    CCCC00III_S_YYYYDDDHHMM_DUR_01S_MO.rnx
    """
    doy = data_datetime.timetuple().tm_yday
    year = data_datetime.year
    yy = str(year)[2:4]
    hhmm = data_datetime.strftime("%H%M")
    return "{}00{}_S_{}{:03d}{}_{}_{}_MO.rnx".format(
        site_code, data_type, year, doy, hhmm, duration_str, interval_str
    )


def extract_obs_start_end(rnxfile):
    """
    Extract observation start and end time from RINEX file.
    """
    start_time, end_time = None, None
    if rnxfile.endswith(".gz"):
        with gzip.open(rnxfile, "rt") as f:
            for line in f.readlines():
                if "TIME OF FIRST OBS" in line:
                    data = line.split()
                    start_time = dt.datetime(
                        int(data[0]),
                        int(data[1]),
                        int(data[2]),
                        int(data[3]),
                        int(data[4]),
                        int(float(data[5])),
                    )
                elif "TIME OF LAST OBS" in line:
                    data = line.split()
                    end_time = dt.datetime(
                        int(data[0]),
                        int(data[1]),
                        int(data[2]),
                        int(data[3]),
                        int(data[4]),
                        int(float(data[5])),
                    )
                    break
    else:
        with open(rnxfile, "r") as f:
            for line in f.readlines():
                if "TIME OF FIRST OBS" in line:
                    data = line.split()
                    start_time = dt.datetime(
                        int(data[0]),
                        int(data[1]),
                        int(data[2]),
                        int(data[3]),
                        int(data[4]),
                        int(float(data[5])),
                    )
                elif "TIME OF LAST OBS" in line:
                    data = line.split()
                    end_time = dt.datetime(
                        int(data[0]),
                        int(data[1]),
                        int(data[2]),
                        int(data[3]),
                        int(data[4]),
                        int(float(data[5])),
                    )
                    break
    return start_time, end_time


def extract_interval_seconds(rnxfile):
    """
    Extract observation interval from RINEX file.
    """
    interval = None
    if rnxfile.endswith(".gz"):
        with gzip.open(rnxfile, "rt") as f:
            for line in f.readlines():
                if "INTERVAL" in line:
                    data = line.split()
                    interval = int(float(data[0]))
                    break
    else:
        with open(rnxfile, "r") as f:
            for line in f.readlines():
                if "INTERVAL" in line:
                    data = line.split()
                    interval = int(float(data[0]))
                    break
    if interval is None:
        try:
            site_code, data_datetime, duration_str, interval_str = parse_rinex_v3_all(
                os.path.basename(rnxfile)
            )
            if interval_str.endswith("S"):
                interval = int(interval_str[:-1])
            elif interval_str.endswith("M"):
                interval = int(interval_str[:-1]) * 60
            elif interval_str.endswith("H"):
                interval = int(interval_str[:-1]) * 3600
        except:
            print(traceback.format_exc())
            interval = 30  # default
            pass
    return interval


def extract_rinex(pattern, st_dt, ed_dt):
    """
    rinexファイル名をパースして、日時を取り出し、
    指定された期間内のファイルをリストアップする。

    """
    lower_limit = st_dt - dt.timedelta(days=1)
    upper_limit = ed_dt + dt.timedelta(days=1)
    files = []
    for file in sorted(glob.glob(pattern)):
        base_fn = os.path.basename(file)
        try:
            _, data_datetime = parse_rinex_v3(base_fn)
        except Exception as e:
            try:
                _, data_datetime = parse_rinex_v2(base_fn)
            except Exception as e:
                print(f"Cannot parse file name: {base_fn}")
                raise e
        if lower_limit <= data_datetime <= upper_limit:
            files.append(file)
    return files


def get_nav_ext(sat):
    if sat == "G":
        return "n"
    elif sat == "R":
        return "g"
    elif sat == "E":
        return "l"
    elif sat == "C":
        return "c"
    elif sat == "J":
        return "q"
    else:
        return "p"