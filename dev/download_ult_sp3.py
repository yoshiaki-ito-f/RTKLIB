#!/usr/bin/env python3
"""Download the latest ultra-rapid SP3 and copy it to a fixed path for rtkrcv.

The original file is kept in the archive directory with its original name. The fixed file
(inpstr3-path of rtkrcv) is replaced atomically and only if its contents change, because rtkrcv
reads it again whenever it is updated.

crontab example:
  */10 * * * * python3 /path/to/download_ult_sp3.py --product igs >> /path/to/igs_ult.log 2>&1
  */10 * * * * python3 /path/to/download_ult_sp3.py --product wum >> /path/to/wum_nrt.log 2>&1
"""
import argparse
import datetime as dt
import fcntl
import filecmp
import gzip
import os
import re
import shutil
import sys
import urllib.error
import urllib.request

DEFAULT_DIR = "/home/itoys/work/data/sp3"
GPS_EPOCH = dt.datetime(1980, 1, 6)
ARC = dt.timedelta(hours=48)  # observed 24 h + predicted 24 h
OBSERVED = dt.timedelta(hours=24)
TIMEOUT = 60  # timeout of a socket operation (s)

# The time in the file name is the first epoch of the data (= start of the prediction - 24 h).
PRODUCTS = {
    "igs": {  # GPS only
        "url": "https://igs.bkg.bund.de/root_ftp/IGS/products/{week}/",
        "name": "IGS0OPSULT_{time}_02D_15M_ORB.SP3",
        "step": 6,
        "output": "igs_ult.sp3",
    },
    "wum": {  # GPS, GLONASS, Galileo and BeiDou
        "url": "ftp://igs.gnsswhu.cn/pub/gps/products/mgex/{week}/",
        "name": "WUM0MGXNRT_{time}_02D_05M_ORB.SP3",
        "step": 1,
        "output": "wum_nrt.sp3",
    },
}


def log(msg):
    print(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} {msg}", flush=True)


def candidates(product, now):
    """Start times of the files whose prediction covers the current time, latest first."""
    step = dt.timedelta(hours=product["step"])
    start = now - OBSERVED
    start -= dt.timedelta(
        hours=start.hour % product["step"],
        minutes=start.minute,
        seconds=start.second,
        microseconds=start.microsecond,
    )
    while start + ARC > now:
        yield start
        start -= step


def file_name(product, start):
    return product["name"].format(time=start.strftime("%Y%j%H%M"))


def is_missing(err):
    """True if the file is not published yet (HTTP 404 or FTP 550)."""
    if isinstance(err, urllib.error.HTTPError):
        return err.code == 404
    return "550" in str(err)


def check_sp3(path):
    """Raise an error if the file is not a complete SP3 file."""
    with open(path, "rb") as f:
        head = f.read(2)
        f.seek(0, os.SEEK_END)
        f.seek(max(0, f.tell() - 100))
        tail = f.read()
    if head not in (b"#c", b"#d") or not tail.rstrip().endswith(b"EOF"):
        raise ValueError("incomplete SP3 file")


def download(product, start, path):
    """Download and uncompress a file. The path appears only after it is completed."""
    week = (start - GPS_EPOCH).days // 7
    url = product["url"].format(week=week) + os.path.basename(path) + ".gz"
    tmp = os.path.join(os.path.dirname(path), f".{os.path.basename(path)}.tmp")
    try:
        with urllib.request.urlopen(url, timeout=TIMEOUT) as res, open(tmp, "wb") as f:
            with gzip.GzipFile(fileobj=res) as gz:
                shutil.copyfileobj(gz, f)
        check_sp3(tmp)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    log(f"downloaded: {url}")


def find_latest(product, archive_dir, now):
    """Return the path of the latest file, downloading it if necessary, and the error if any."""
    error = None
    for start in candidates(product, now):
        path = os.path.join(archive_dir, file_name(product, start))
        if os.path.exists(path):
            return path, error
        if error:
            continue  # server unavailable: look for a file in the archive only
        try:
            download(product, start, path)
            return path, None
        except (OSError, EOFError, ValueError) as err:  # URLError is a subclass of OSError
            if not is_missing(err):
                error = f"{os.path.basename(path)}: {err}"
    return None, error or "no file covering the current time"


def update_output(src, output):
    """Replace the fixed file atomically if the contents differ."""
    if os.path.exists(output) and filecmp.cmp(src, output, shallow=False):
        return False
    tmp = os.path.join(os.path.dirname(output), f".{os.path.basename(output)}.tmp")
    shutil.copyfile(src, tmp)
    os.replace(tmp, output)
    return True


def purge(product, archive_dir, keep_days, now, latest):
    """Delete the archived files of the product older than keep_days."""
    pattern = re.compile(re.escape(product["name"]).replace(re.escape("{time}"), r"(\d{11})") + "$")
    for name in os.listdir(archive_dir):
        m = pattern.match(name)
        if not m or name == os.path.basename(latest):
            continue
        if now - dt.datetime.strptime(m.group(1), "%Y%j%H%M") > dt.timedelta(days=keep_days) + ARC:
            os.remove(os.path.join(archive_dir, name))
            log(f"deleted: {name}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--product", choices=PRODUCTS, default="igs",
                        help="igs: IGS combined (GPS only), wum: Wuhan Univ. (G,R,E,C) [igs]")
    parser.add_argument("--archive-dir", default=os.path.join(DEFAULT_DIR, "archive"),
                        help="directory to keep the original files [%(default)s]")
    parser.add_argument("--output", help="fixed file path read by rtkrcv "
                        f"[{DEFAULT_DIR}/igs_ult.sp3 or wum_nrt.sp3]")
    parser.add_argument("--keep-days", type=int,
                        help="delete the archived files older than the days [keep all]")
    args = parser.parse_args(argv)

    product = PRODUCTS[args.product]
    output = os.path.abspath(args.output or os.path.join(DEFAULT_DIR, product["output"]))
    archive_dir = os.path.abspath(args.archive_dir)
    os.makedirs(archive_dir, exist_ok=True)
    os.makedirs(os.path.dirname(output), exist_ok=True)

    with open(os.path.join(archive_dir, f".{args.product}.lock"), "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            log("another process is running")
            return 0

        now = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
        latest, error = find_latest(product, archive_dir, now)
        if error:
            log(f"download error: {error}")
        if latest:
            if update_output(latest, output):
                log(f"updated: {output} <- {os.path.basename(latest)}")
            if args.keep_days is not None:
                purge(product, archive_dir, args.keep_days, now, latest)
        return 1 if error else 0


if __name__ == "__main__":
    sys.exit(main())
