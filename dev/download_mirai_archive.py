import subprocess
import sys
import datetime as dt
from dotenv import load_dotenv
import os
import traceback

BASE_OBS_CMD = "wget --http-user={user} --http-passwd={passwd} --auth-no-challenge https://go.gnss.go.jp/rinex/daily/{year}/{doy}/{yy}d/{site_country}_S_{year}{doy}0000_01D_30S_MO.crx.gz"
BASE_NAV_CMD = "wget --http-user={user} --http-passwd={passwd} --auth-no-challenge https://go.gnss.go.jp/rinex/daily/{year}/{doy}/{yy}p/{site_country}_S_{year}{doy}0000_01D_MN.rnx.gz"

if __name__ == "__main__":
    site_country = sys.argv[1]
    st_dt_str = sys.argv[2]
    ed_dt_str = sys.argv[3]
    nav_flag = sys.argv[4] == "nav"
    if len(sys.argv) > 5:
        export_dir = sys.argv[5]
    else:
        export_dir = None
    st_dt = dt.datetime.strptime(st_dt_str, "%Y%m%d")
    ed_dt = dt.datetime.strptime(ed_dt_str, "%Y%m%d")

    load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))

    USER = os.getenv("MIRAI_WEB_USER")
    PASS = os.getenv("MIRAI_WEB_PASS")

    ref_date = st_dt
    while ref_date <= ed_dt:
        try:
            yyyy = ref_date.strftime("%Y")
            doy = ref_date.strftime("%j")
            yy = ref_date.strftime("%y")
            obs_cmd = BASE_OBS_CMD.format(
                user=USER,
                passwd=PASS,
                year=yyyy,
                doy=doy,
                yy=yy,
                site_country=site_country
            )
            base_fn = obs_cmd.split("/")[-1]
            print(obs_cmd, base_fn)
            subprocess.run(obs_cmd, shell=True, check=True)
            if export_dir is not None:
                mv_cmd = "mv -v {} {}".format(
                    base_fn,
                    export_dir
                )
                print(mv_cmd)
                subprocess.run(mv_cmd, shell=True, check=True)
            if nav_flag:
                obs_cmd = BASE_NAV_CMD.format(
                    user=USER,
                    passwd=PASS,
                    year=yyyy,
                    doy=doy,
                    yy=yy,
                    site_country=site_country
                )
                base_fn = obs_cmd.split("/")[-1]
                print(obs_cmd, base_fn)
                subprocess.run(obs_cmd, shell=True, check=True)
                if export_dir is not None:
                    mv_cmd = "mv -v {} {}".format(
                        base_fn,
                        export_dir
                    )
                    print(mv_cmd)
                    subprocess.run(mv_cmd, shell=True, check=True)
        except:
            print(traceback.format_exc())
        finally:
            ref_date += dt.timedelta(days=1)
        