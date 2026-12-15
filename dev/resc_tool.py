import numpy as np
from rtklib_pos_tools import read_sat
import sys
import os
import glob
import pandas as pd
import datetime as dt
from rinex_tool import build_rinex_duration_v3


class MHMModFileManager:
    def __init__(
        self,
        work_dir,
        rover,
        base_list,
        sat_system,
        casename,
        el_grid_size,
        az_grid_size,
        el_grid_extend,
        az_grid_extend,
    ):
        self.work_dir = os.path.join(work_dir, casename)
        self.rover = rover
        self.bases = base_list
        self.sat_system = sat_system
        self.casename = casename
        self.el = el_grid_size
        self.az = az_grid_size
        self.el_grid_extend = el_grid_extend
        self.az_grid_extend = az_grid_extend
        self.mod_duration_st = None
        self.mod_duration_ed = None
        self.stat_stack_st = None
        self.stat_stack_ed = None
        self.number_of_bases = len(self.bases)
        self.sampling_rate = 30

        self.sitelist = [rover]
        for base in self.bases:
            self.sitelist.append(base)
        self.sitelist = list(set(self.sitelist))

        os.makedirs(self.work_dir, exist_ok=True)

    def add_casename(self):
        self.casename += "_el{}_az{}".format(self.el, self.az)
        self.casename += "_rol{}".format(len(self.bases))
        stack_duration_days = (self.stat_stack_ed - self.stat_stack_st).days + 1
        print(
            "stack_duration_days",
            stack_duration_days,
            self.stat_stack_st,
            self.stat_stack_ed,
        )
        self.casename += "_d{}".format(stack_duration_days)
        self.casename += "_ex{}".format(self.el_grid_extend)

    def get_casename(self):
        return self.casename

    def get_work_dir(self):
        return self.work_dir

    def set_duration(
        self,
        mod_duration_st_str,
        mod_duration_ed_str,
        stat_stack_st_str,
        stat_stack_ed_str,
    ):
        """
        期間指定文字列を受け取り、datetime型でセット
        """
        self.mod_duration_st = dt.datetime.strptime(
            mod_duration_st_str, "%Y-%m-%d %H:%M:%S"
        )
        self.mod_duration_ed = dt.datetime.strptime(
            mod_duration_ed_str, "%Y-%m-%d %H:%M:%S"
        )
        self.stat_stack_st = dt.datetime.strptime(
            stat_stack_st_str, "%Y-%m-%d %H:%M:%S"
        )
        self.stat_stack_ed = dt.datetime.strptime(
            stat_stack_ed_str, "%Y-%m-%d %H:%M:%S"
        )

    def get_rinex_obs_v3_filepaths(self):
        """
        解析に必要なRINEXファイルリストを取得する
        """
        file_list = []
        ref_datetime = self.stat_stack_st
        while ref_datetime <= self.stat_stack_ed:
            for site in self.sitelist:
                fn = build_rinex_duration_v3(
                    site, ref_datetime, "JPN", str(self.sampling_rate), "01D"
                )
                file_list.append(os.path.join(self.work_dir, fn))

            ref_datetime += dt.timedelta(days=1)
        ref_datetime = self.mod_duration_st
        while ref_datetime <= self.mod_duration_ed:
            for site in self.sitelist:
                fn = build_rinex_duration_v3(
                    site, ref_datetime, "JPN", str(self.sampling_rate) + "S", "01D"
                )
                file_list.append(os.path.join(self.work_dir, fn))

            ref_datetime += dt.timedelta(days=1)
        return file_list

    def build_rinex_obs_v3_filepath(self, site, ref_datetime):
        fn = build_rinex_duration_v3(
            site, ref_datetime, "JPN", str(self.sampling_rate) + "S", "01D"
        )
        return os.path.join(self.work_dir, fn)

    def get_stat_filepatterns(self):
        filepattern_list = []
        ref_datetime = self.stat_stack_st
        while ref_datetime <= self.stat_stack_ed:
            st_yyyyddd = ref_datetime.strftime("%Y%j")
            ed_yyyyddd = (ref_datetime + dt.timedelta(days=1)).strftime("%Y%j")
            for site in self.bases:
                fn_pattern = rf"{st_yyyyddd}_{ed_yyyyddd}.*STATIC_b{site}_r{self.rover}_{self.sat_system}_.*\.pos\.stat"
                filepattern_list.append(os.path.join(self.work_dir, fn_pattern))

            ref_datetime += dt.timedelta(days=1)
        return filepattern_list

    def build_stat_filepatern(self, rover, base, st_dt_str, ed_dt_str):
        st_dt = dt.datetime.strptime(st_dt_str, "%Y-%m-%d %H:%M:%S")
        ed_dt = dt.datetime.strptime(ed_dt_str, "%Y-%m-%d %H:%M:%S")
        st_yyyyddd = st_dt.strftime("%Y%j")
        ed_yyyyddd = ed_dt.strftime("%Y%j")
        fn = f"{st_yyyyddd}_{ed_yyyyddd}*STATIC_b{base}_r{rover}_{self.sat_system}_*.pos.stat"
        return os.path.join(self.work_dir, fn)

    def build_mhm_filepath(self, posfix):
        st_stack_dt_str = self.stat_stack_st.strftime("%Y%m%d%H%M%S")
        ed_stack_dt_str = self.stat_stack_ed.strftime("%Y%m%d%H%M%S")
        fn = f"{st_stack_dt_str}_{ed_stack_dt_str}_{self.casename}_{posfix}.csv"
        return os.path.join(self.work_dir, fn)


