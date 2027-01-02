#!/usr/bin/env python3
"""用 gpsd 的 GPS 时间兜底：系统时钟与 GPS 偏差超过阈值时直接步进系统时钟并写入 DS3231。

chrony 对 refclock(SHM) 样本有 age 限制（系统时间落后 GPS 时样本会被丢弃），
因此当 RTC 失效/时钟错得离谱时 chrony 无法自愈，需要本脚本先把时钟拉回大致正确。
"""
import json
import os
import socket
import subprocess
import time
from datetime import datetime, timezone

THRESHOLD = 5.0
RTC_DEV = '/dev/rtc1'


def gps_time():
    try:
        s = socket.create_connection(('127.0.0.1', 2947), timeout=2)
    except OSError:
        return None
    try:
        s.sendall(b'?WATCH={"enable":true,"json":true}\n')
        f = s.makefile('r')
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            try:
                line = f.readline()
            except OSError:
                break
            if not line:
                break
            try:
                j = json.loads(line)
            except ValueError:
                continue
            if j.get('class') != 'TPV':
                continue
            if int(j.get('mode', 0)) < 2 or not j.get('time'):
                continue
            try:
                dt = datetime.strptime(j['time'][:19], '%Y-%m-%dT%H:%M:%S')
            except ValueError:
                continue
            return dt.replace(tzinfo=timezone.utc).timestamp()
        return None
    finally:
        s.close()


def main():
    gt = gps_time()
    if gt is None:
        return
    gt = round(gt)
    diff = time.time() - gt
    if abs(diff) <= THRESHOLD:
        return
    print('gps-time-sync: system clock off by %+.1fs, stepping to %s' % (
        diff, datetime.fromtimestamp(gt, timezone.utc).isoformat()), flush=True)
    subprocess.run(['date', '-u', '-s', '@%d' % int(gt)],
                   check=True, stdout=subprocess.DEVNULL)
    if os.path.exists(RTC_DEV):
        subprocess.run(['hwclock', '-w', '-f', RTC_DEV],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


if __name__ == '__main__':
    main()
