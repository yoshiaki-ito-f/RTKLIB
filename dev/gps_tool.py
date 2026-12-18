import datetime as dt
import numpy as np


def weekseconds2utc(gpsweek, gpsseconds):
    datetime_format = "%Y/%m/%d %H:%M:%S.%f"
    epoch = dt.datetime.strptime("1980/01/06 00:00:00.000", datetime_format)
    raw_elapsed = dt.timedelta(days=(gpsweek * 7), seconds=gpsseconds)
    raw_datetime = epoch + raw_elapsed
    leapseconds = 0
    elapsed = dt.timedelta(days=(gpsweek * 7), seconds=(gpsseconds - leapseconds))
    return dt.datetime.strftime(epoch + elapsed, datetime_format)[:-3]


def weekday2utc(gpsweek, gpsday):
    datetime_format = "%Y/%m/%d %H:%M:%S.%f"
    epoch = dt.datetime.strptime("1980/01/06 00:00:00.000", datetime_format)
    raw_elapsed = dt.timedelta(days=(gpsweek * 7) + gpsday)
    raw_datetime = epoch + raw_elapsed
    return raw_datetime


def utc2gpsweek(utc):
    """
    utc: datetime
    return int gpsweek
    """
    datetime_format = "%Y/%m/%d %H:%M:%S.%f"
    epoch = dt.datetime.strptime("1980/01/06 00:00:00.000", datetime_format)
    elapsed = utc - epoch
    gpsweek = elapsed.days // 7
    return gpsweek


def datetime_to_gpsweek_and_dow(data_dt):
    # GPS開始基準日時
    gps_epoch = dt.datetime(1980, 1, 6)

    # 経過日数
    delta_days = (data_dt - gps_epoch).days

    # GPS week と 曜日
    gps_week = delta_days // 7
    day_of_week = delta_days % 7

    return gps_week, day_of_week


def latlon2xyz(lat, lon, height, a=6378137, f=1 / 298.257222101):
    lat_rad = np.deg2rad(lat)
    lon_rad = np.deg2rad(lon)

    e = np.sqrt(2 * f - f * f)

    N = a / np.sqrt(1 - (e * e) * np.sin(lat_rad) * np.sin(lat_rad))

    X = (N + height) * np.cos(lat_rad) * np.cos(lon_rad)
    Y = (N + height) * np.cos(lat_rad) * np.sin(lon_rad)
    Z = (N * (1 - e * e) + height) * np.sin(lat_rad)
    return X, Y, Z


def xyz2dispENV(lat, lon, X, Y, Z):
    lat_rad = np.deg2rad(lat)
    lon_rad = np.deg2rad(lon)

    dE = -X * np.sin(lon_rad) + Y * np.cos(lon_rad)
    dN = (
        -X * np.sin(lat_rad) * np.cos(lon_rad)
        - Y * np.sin(lat_rad) * np.sin(lon_rad)
        + Z * np.cos(lat_rad)
    )
    dV = (
        X * np.cos(lat_rad) * np.cos(lon_rad)
        + Y * np.cos(lat_rad) * np.sin(lon_rad)
        + Z * np.sin(lat_rad)
    )
    return dE, dN, dV


def enu_rotation_matrix(lat, lon):
    """ECEF->ENU 回転行列 (N,3,3)。xyz2dispENV と同じ定義。"""
    lat_rad = np.deg2rad(np.atleast_1d(np.asarray(lat, dtype=float)))
    lon_rad = np.deg2rad(np.atleast_1d(np.asarray(lon, dtype=float)))
    sl, cl = np.sin(lat_rad), np.cos(lat_rad)
    so, co = np.sin(lon_rad), np.cos(lon_rad)
    R = np.zeros((lat_rad.size, 3, 3))
    R[:, 0, 0], R[:, 0, 1] = -so, co
    R[:, 1, 0], R[:, 1, 1], R[:, 1, 2] = -sl * co, -sl * so, cl
    R[:, 2, 0], R[:, 2, 1], R[:, 2, 2] = cl * co, cl * so, sl
    return R


def xyz_cov2enu_cov(lat, lon, cov_xyz):
    """Σ_ENU = R Σ_XYZ R^T   cov_xyz: (N,3,3)"""
    R = enu_rotation_matrix(lat, lon)
    return np.einsum("nij,njk,nlk->nil", R, cov_xyz, R)


def xyz_std2enu_std(lat, lon, sx, sy, sz, cxy=None, cxz=None, cyz=None):
    """XYZ の σ（と共分散の非対角成分）から ENU の σ と相関係数を返す。
    非対角成分が None のときは 0（無相関）とする近似になる。
    return: sde, sdn, sdu, corr_en, corr_nu, corr_ue
    """
    sx, sy, sz = (np.atleast_1d(np.asarray(v, dtype=float)) for v in (sx, sy, sz))
    n = sx.size
    lat = np.broadcast_to(np.asarray(lat, dtype=float), (n,))
    lon = np.broadcast_to(np.asarray(lon, dtype=float), (n,))
    off = [
        np.zeros(n) if c is None else np.asarray(c, dtype=float)
        for c in (cxy, cxz, cyz)
    ]
    S = np.zeros((n, 3, 3))
    S[:, 0, 0], S[:, 1, 1], S[:, 2, 2] = sx**2, sy**2, sz**2
    S[:, 0, 1] = S[:, 1, 0] = off[0]
    S[:, 0, 2] = S[:, 2, 0] = off[1]
    S[:, 1, 2] = S[:, 2, 1] = off[2]
    C = xyz_cov2enu_cov(lat, lon, S)
    sde, sdn, sdu = (np.sqrt(C[:, k, k]) for k in range(3))
    corr_en = C[:, 0, 1] / (sde * sdn)
    corr_nu = C[:, 1, 2] / (sdn * sdu)
    corr_ue = C[:, 2, 0] / (sdu * sde)
    return sde, sdn, sdu, corr_en, corr_nu, corr_ue


def xyz2latlonheight(X, Y, Z, a=6378137, f=1 / 298.257222101):
    e = np.sqrt(2 * f - f * f)
    b = a * (1 - f)
    p = np.sqrt(X**2 + Y**2)
    theta = np.arctan2(Z * a, p * b)
    lat = np.arctan2(
        Z + (e**2) * b * (np.sin(theta) ** 3), p - (e**2) * a * (np.cos(theta) ** 3)
    )
    lon = np.arctan2(Y, X)
    N = a / np.sqrt(1 - (e**2) * (np.sin(lat) ** 2))
    height = p / np.cos(lat) - N
    return np.rad2deg(lat), np.rad2deg(lon), height


def svn_to_prn(svn):
    """GPS衛星のSVNをPRNに変換する関数（テーブル参照）

    Args:
      svn: 2桁のSVN（文字列型）

    Returns:
      "G"にPRN（2桁の文字列、0埋め）を付加した文字列
      変換できない場合はNoneを返す
    """
    svn_prn_map = {
        "43": 13,
        "51": 20,
        "44": 22,
        "56": 16,
        "45": 21,
        "59": 19,
        "61": 2,
        "53": 17,
        "52": 31,
        "58": 12,
        "55": 15,
        "57": 29,
        "48": 7,
        "50": 5,
        "62": 25,
        "65": 24,
        "66": 27,
        "64": 30,
        "67": 6,
        "68": 9,
        "69": 3,
        "71": 26,
        "72": 8,
        "73": 10,
        "70": 32,
        "74": 4,
        "75": 18,
        "76": 23,
        "77": 14,
        "78": 11,
        "79": 28,
        "80": 1,
    }
    if svn in svn_prn_map:
        prn = svn_prn_map[svn]
        return f"G{prn:02d}"
    else:
        return None