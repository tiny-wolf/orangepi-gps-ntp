#!/usr/bin/env python3
import base64
import concurrent.futures
import fcntl
import glob
import hashlib
import hmac
import ipaddress
import json
import math
import os
import pty
import re
import secrets
import select
import signal
import socket
import struct
import subprocess
import termios
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from zoneinfo import ZoneInfo

os.environ['PATH'] = '/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin'

BASE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(BASE, 'static')
VERSION = '1.1.0'
AP_CONF = '/etc/create_ap.conf'
TZ_MODE_FILE = os.path.join(BASE, 'tz_mode')
TZ_CACHE_FILE = os.path.join(BASE, 'tz_cache.json')
GEO_CACHE_FILE = os.path.join(BASE, 'geo_cache.json')
NTP_SOURCE_FILE = os.path.join(BASE, 'ntp_sources.json')
TIME_SOURCE_FILE = os.path.join(BASE, 'time_source.json')
REFCLOCK_CONF = '/etc/chrony/conf.d/ntpbox-refclocks.conf'
WIFI_RESET_FILE = os.path.join(BASE, 'wifi_reset.json')
WIFI_TIMER_FILE = '/etc/systemd/system/wifi-restart.timer'
SOURCES_DIR = '/etc/chrony/sources.d'
NTP_SERVERS = [
    ('ntp.aliyun.com', '阿里云 NTP', '中国大陆'),
    ('ntp.tencent.com', '腾讯云 NTP', '中国大陆'),
    ('ntp.ntsc.ac.cn', '国家授时中心', '中国大陆'),
    ('ntp.sjtu.edu.cn', '上海交通大学', '中国大陆'),
    ('cn.pool.ntp.org', '中国 NTP 池', '中国大陆'),
    ('time.cloudflare.com', 'Cloudflare', '全球 Anycast'),
    ('time.google.com', 'Google Public NTP', '全球 Anycast'),
    ('time.apple.com', 'Apple', '全球 Anycast'),
    ('time.windows.com', 'Microsoft', '全球 Anycast'),
    ('pool.ntp.org', 'NTP Pool', '全球'),
    ('hk.pool.ntp.org', '香港 NTP 池', '亚太'),
    ('tw.pool.ntp.org', '台湾 NTP 池', '亚太'),
    ('jp.pool.ntp.org', '日本 NTP 池', '亚太'),
    ('kr.pool.ntp.org', '韩国 NTP 池', '亚太'),
    ('sg.pool.ntp.org', '新加坡 NTP 池', '亚太'),
    ('au.pool.ntp.org', '澳大利亚 NTP 池', '亚太'),
    ('asia.pool.ntp.org', '亚洲 NTP 池', '亚太'),
    ('us.pool.ntp.org', '美国 NTP 池', '欧洲/美洲'),
    ('europe.pool.ntp.org', '欧洲 NTP 池', '欧洲/美洲'),
    ('uk.pool.ntp.org', '英国 NTP 池', '欧洲/美洲'),
    ('de.pool.ntp.org', '德国 NTP 池', '欧洲/美洲'),
    ('fr.pool.ntp.org', '法国 NTP 池', '欧洲/美洲'),
    ('ca.pool.ntp.org', '加拿大 NTP 池', '欧洲/美洲'),
]
NTP_HOST_IDS = {h for h, _, _ in NTP_SERVERS}
AUTH_FILE = os.path.join(BASE, 'auth.json')
KEY_FILE = os.path.join(BASE, 'secret.key')
COOKIE_NAME = 'ntpbox_auth'
SESSION_DAYS = 30


def read_file(path, default=''):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return default


def run(cmd, timeout=3):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout, p.stderr
    except Exception as e:
        return -1, '', str(e)


def _parse_iso6709(s):
    m = re.match(r'^([+-])(\d{2})(\d{2})(\d{2})?([+-])(\d{3})(\d{2})(\d{2})?$', s.strip())
    if not m:
        return None
    lat = int(m.group(2)) + int(m.group(3)) / 60.0 + (int(m.group(4)) / 3600.0 if m.group(4) else 0)
    lon = int(m.group(6)) + int(m.group(7)) / 60.0 + (int(m.group(8)) / 3600.0 if m.group(8) else 0)
    if m.group(1) == '-':
        lat = -lat
    if m.group(5) == '-':
        lon = -lon
    return lat, lon


def _load_zones():
    zones = []
    seen = set()
    lines = read_file('/usr/share/zoneinfo/zone.tab').splitlines()
    for line in lines:
        if not line or line.startswith('#'):
            continue
        p = line.split('\t')
        if len(p) < 3:
            continue
        tz = p[2].strip()
        comment = p[3].strip() if len(p) > 3 else ''
        coords = _parse_iso6709(p[1]) if len(p) > 1 else None
        if coords:
            ZONE_COORDS.append((tz, coords[0], coords[1]))
        if tz in seen:
            continue
        seen.add(tz)
        zones.append((tz, comment))
    for tz in ('Asia/Shanghai', 'UTC'):
        if tz not in seen:
            seen.add(tz)
            zones.append((tz, '中国标准时间' if tz == 'Asia/Shanghai' else '协调世界时'))
    out = []
    for tz, comment in zones:
        try:
            off = datetime.now(ZoneInfo(tz)).strftime('%z')
            off = 'UTC' + off[:3] + ':' + off[3:] if off else ''
        except Exception:
            off = ''
        out.append({'id': tz, 'comment': comment, 'offset': off})
    return out


ZONE_COORDS = []
ZONES = _load_zones()
ZONE_IDS = {z['id'] for z in ZONES}

_TZ_FINDER = [None]


def tz_from_coords(lat, lon):
    try:
        if _TZ_FINDER[0] is None:
            from timezonefinder import TimezoneFinder
            _TZ_FINDER[0] = TimezoneFinder()
        tz = _TZ_FINDER[0].timezone_at(lng=lon, lat=lat)
        if tz and tz in ZONE_IDS:
            return tz
    except Exception:
        pass
    key = f'{round(lat, 1)},{round(lon, 1)}'
    cache = {}
    try:
        cache = json.loads(read_file(TZ_CACHE_FILE, '{}') or '{}')
    except ValueError:
        cache = {}
    if cache.get(key) in ZONE_IDS:
        return cache[key]
    try:
        url = (f'https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}'
               f'&timezone=auto&forecast_days=1')
        rc, out, _ = run(['curl', '-sS', '-m', '5', url], timeout=8)
        if rc == 0 and out:
            tz = json.loads(out).get('timezone')
            if tz in ZONE_IDS:
                cache[key] = tz
                try:
                    with open(TZ_CACHE_FILE, 'w') as f:
                        json.dump(cache, f)
                except OSError:
                    pass
                return tz
    except Exception:
        pass
    best = None
    for tz, zlat, zlon in ZONE_COORDS:
        d = (lat - zlat) ** 2 + ((lon - zlon) * math.cos(math.radians(lat))) ** 2
        if best is None or d < best[0]:
            best = (d, tz)
    return best[1] if best else None


_GEO_INFLIGHT = [False]


def _geo_load():
    try:
        return json.loads(read_file(GEO_CACHE_FILE, '{}') or '{}')
    except ValueError:
        return {}


def _geo_worker(lat, lon, key):
    name = ''
    try:
        rc, out, _ = run(['curl', '-sS', '-m', '6',
                          f'https://api.bigdatacloud.net/data/reverse-geocode-client?latitude={lat}&longitude={lon}&localityLanguage=zh'],
                         timeout=9)
        if rc == 0 and out:
            j = json.loads(out)
            parts = []
            for k in ('countryName', 'principalSubdivision', 'city', 'locality'):
                v = (j.get(k) or '').strip()
                if v and v not in parts:
                    parts.append(v)
            name = ' · '.join(parts)
    except Exception:
        name = ''
    if not name:
        try:
            rc, out, _ = run(['curl', '-sS', '-m', '6', '-A', 'orangepi-gps-ntp/1.0',
                              f'https://nominatim.openstreetmap.org/reverse?format=jsonv2&zoom=14&accept-language=zh-CN&lat={lat}&lon={lon}'],
                             timeout=9)
            if rc == 0 and out:
                name = (json.loads(out).get('display_name') or '').strip()
        except Exception:
            name = ''
    if name:
        cache = _geo_load()
        cache[key] = {'name': name, 'ts': time.time()}
        try:
            with open(GEO_CACHE_FILE, 'w') as f:
                json.dump(cache, f, ensure_ascii=False)
        except OSError:
            pass
    _GEO_INFLIGHT[0] = False


def geo_place(lat, lon):
    if lat is None or lon is None:
        return ''
    key = f'{lat:.3f},{lon:.3f}'
    cache = _geo_load()
    ent = cache.get(key)
    now = time.time()
    if ((not ent) or now - ent.get('ts', 0) > 7200) and not _GEO_INFLIGHT[0]:
        _GEO_INFLIGHT[0] = True
        threading.Thread(target=_geo_worker, args=(lat, lon, key), daemon=True).start()
    return ent.get('name', '') if ent else ''


def get_tz_mode():
    return read_file(TZ_MODE_FILE) or 'manual'


def set_tz_mode(mode):
    try:
        with open(TZ_MODE_FILE, 'w') as f:
            f.write(mode)
    except OSError:
        pass


def apply_timezone(tz):
    if tz not in ZONE_IDS:
        return False
    rc, _, _ = run(['timedatectl', 'set-timezone', tz], timeout=10)
    return rc == 0


_LAST_AUTO_CHECK = [0.0]


def maybe_auto_tz(gps):
    if get_tz_mode() != 'auto':
        return
    now = time.time()
    if now - _LAST_AUTO_CHECK[0] < 30:
        return
    _LAST_AUTO_CHECK[0] = now
    lat, lon = gps.get('lat'), gps.get('lon')
    if not gps.get('fix') or lat is None or lon is None:
        return
    tz = tz_from_coords(lat, lon)
    if tz and tz != current_tz():
        apply_timezone(tz)


def current_tz():
    tz = read_file('/etc/timezone')
    if tz:
        return tz
    rc, out, _ = run(['timedatectl', 'show', '-p', 'Timezone', '--value'])
    return out.strip() or 'UTC'


def _hash_pw(password, salt=None):
    salt = salt or secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), 120000).hex()
    return salt, h


def save_auth(a):
    tmp = AUTH_FILE + '.new'
    with open(tmp, 'w') as f:
        json.dump(a, f)
    os.chmod(tmp, 0o600)
    os.replace(tmp, AUTH_FILE)


def load_auth():
    try:
        a = json.loads(read_file(AUTH_FILE, '') or '')
        if a.get('username') and a.get('salt') and a.get('hash'):
            return a
    except ValueError:
        pass
    a = {'username': 'admin'}
    a['salt'], a['hash'] = _hash_pw('admin')
    save_auth(a)
    return a


def check_credentials(username, password):
    a = load_auth()
    _, h = _hash_pw(password, a['salt'])
    return username == a['username'] and hmac.compare_digest(h, a['hash'])


def _secret():
    key = read_file(KEY_FILE)
    if not key:
        key = secrets.token_hex(32)
        with open(KEY_FILE, 'w') as f:
            f.write(key)
        os.chmod(KEY_FILE, 0o600)
    return key


def _rotate_secret():
    key = secrets.token_hex(32)
    with open(KEY_FILE, 'w') as f:
        f.write(key)
    os.chmod(KEY_FILE, 0o600)


def make_token(username):
    exp = int(time.time()) + SESSION_DAYS * 86400
    payload = f'{username}|{exp}'
    sig = hmac.new(_secret().encode(), payload.encode(), hashlib.sha256).hexdigest()[:32]
    return f'{payload}|{sig}'


def verify_token(token):
    try:
        username, exp, sig = token.split('|')
        exp = int(exp)
    except Exception:
        return None
    if exp < time.time():
        return None
    want = hmac.new(_secret().encode(), f'{username}|{exp}'.encode(), hashlib.sha256).hexdigest()[:32]
    if not hmac.compare_digest(sig, want):
        return None
    if username != load_auth()['username']:
        return None
    return username


def system_info():
    k = os.uname()
    try:
        uptime = int(float(read_file('/proc/uptime', '0').split()[0]))
    except (ValueError, IndexError):
        uptime = 0
    now = time.localtime()
    now_ms = int(time.time() * 1000)
    off = time.strftime('%z', now)
    if re.match(r'^[+-]\d{4}$', off):
        off = 'UTC' + off[:3] + ':' + off[3:]
    try:
        tz_offset_sec = int(now.tm_gmtoff)
    except AttributeError:
        tz_offset_sec = 0
    return {
        'hostname': socket.gethostname(),
        'kernel': f'{k.release} {k.machine}',
        'version': VERSION,
        'uptime_s': uptime,
        'now_unix_ms': now_ms,
        'tz_offset_sec': tz_offset_sec,
        'now_utc': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        'now_local': time.strftime('%Y-%m-%d %H:%M:%S', now),
        'tz': current_tz(),
        'tz_mode': get_tz_mode(),
        'tz_abbr': time.strftime('%Z', now),
        'tz_offset': off,
    }


def chrony_tracking():
    rc, out, _ = run(['chronyc', '-n', 'tracking'])
    raw = {}
    if rc == 0:
        for line in out.splitlines():
            if ':' in line:
                k, v = line.split(':', 1)
                raw[k.strip()] = v.strip()
    return {
        'ok': rc == 0,
        'reference_id': raw.get('Reference ID', ''),
        'stratum': raw.get('Stratum', ''),
        'ref_time': raw.get('Ref time (UTC)', ''),
        'system_time': raw.get('System time', ''),
        'last_offset': raw.get('Last offset', ''),
        'rms_offset': raw.get('RMS offset', ''),
        'frequency': raw.get('Frequency', ''),
        'residual_freq': raw.get('Residual freq', ''),
        'skew': raw.get('Skew', ''),
        'update_interval': raw.get('Update interval', ''),
        'leap_status': raw.get('Leap status', ''),
    }


def chrony_sources():
    rc, out, _ = run(['chronyc', '-n', 'sources'])
    rows = []
    for line in out.splitlines():
        t = line.split()
        if len(t) < 7:
            continue
        if len(t[0]) != 2 or t[0][0] not in '^=#' or t[0][1] not in '*+-x~?':
            continue
        rows.append({
            'mode': t[0][0], 'state': t[0][1], 'name': t[1],
            'stratum': t[2], 'poll': t[3], 'reach': t[4], 'lastrx': t[5],
            'sample': ' '.join(t[6:]),
        })
    return rows


def _gps_fetch():
    info = {'gpsd': False, 'fix': False}
    tpv = sky = None
    try:
        s = socket.create_connection(('127.0.0.1', 2947), timeout=1.0)
        s.sendall(b'?WATCH={"enable":true,"json":true};\n?POLL;\n')
        s.settimeout(0.2)
        buf = b''
        t0 = time.time()

        def better(cur, cand):
            if cand is None:
                return cur
            if cur is None:
                return cand
            return cand if len(cand.get('satellites') or []) >= len(cur.get('satellites') or []) else cur

        while time.time() - t0 < 0.9:
            try:
                chunk = s.recv(65536)
            except socket.timeout:
                chunk = b''
            if chunk:
                buf += chunk
            lines = buf.split(b'\n')
            buf = lines.pop()
            for raw in lines:
                try:
                    j = json.loads(raw.decode('utf-8', 'ignore'))
                except ValueError:
                    continue
                c = j.get('class')
                if c == 'POLL':
                    if j.get('tpv'):
                        tpv = j['tpv'][-1]
                    if j.get('sky'):
                        sky = better(sky, j['sky'][-1])
                elif c == 'TPV':
                    tpv = j
                elif c == 'SKY':
                    sky = better(sky, j)
            if tpv is not None and sky and (sky.get('satellites') or []):
                break
        s.close()
        info['gpsd'] = True
    except Exception as e:
        info['error'] = str(e)
        return info
    if sky:
        sats = sky.get('satellites') or []
        info['sats'] = [{
            'prn': x.get('PRN'), 'el': x.get('el'), 'az': x.get('az'),
            'ss': x.get('ss'), 'used': bool(x.get('used')),
            'gnssid': x.get('gnssid'),
        } for x in sats]
        info['sats_used'] = sum(1 for x in sats if x.get('used'))
        info['sats_total'] = len(sats)
        info['sats_signal'] = sum(1 for x in sats if (x.get('ss') or 0) > 0)
    if tpv:
        info['time'] = tpv.get('time')
        info['mode'] = tpv.get('mode')
        info['lat'] = tpv.get('lat')
        info['lon'] = tpv.get('lon')
        info['alt'] = tpv.get('alt')
        info['speed'] = tpv.get('speed')
        info['track'] = tpv.get('track')
        info['fix'] = (tpv.get('mode') or 0) >= 2
        info['place'] = geo_place(info.get('lat'), info.get('lon')) if info['fix'] else ''
    return info


_GPS_CACHE = {'info': {'gpsd': False, 'fix': False}, 'ts': 0.0}
_GPS_LOCK = threading.Lock()
_GPS_THREAD_STARTED = [False]


def _gps_worker():
    while True:
        try:
            info = _gps_fetch()
            with _GPS_LOCK:
                _GPS_CACHE['info'] = info
                _GPS_CACHE['ts'] = time.time()
        except Exception:
            pass
        time.sleep(0.05)


def gps_info():
    if not _GPS_THREAD_STARTED[0]:
        _GPS_THREAD_STARTED[0] = True
        threading.Thread(target=_gps_worker, daemon=True).start()
        time.sleep(0.3)
    with _GPS_LOCK:
        return dict(_GPS_CACHE['info'])

def pps_info():
    a = read_file('/sys/class/pps/pps0/assert')
    if '#' not in a:
        return {'ok': False}
    sf, seq = a.split('#', 1)
    try:
        t = float(sf)
        seq = int(seq)
    except ValueError:
        return {'ok': False}
    return {'ok': True, 'timestamp': t, 'seq': seq, 'age': round(time.time() - t, 3)}


def rtc_info():
    out = {}
    for r in sorted(glob.glob('/sys/class/rtc/rtc*')):
        n = os.path.basename(r)
        epoch = read_file(r + '/since_epoch')
        local = ''
        if epoch.isdigit():
            local = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(int(epoch)))
        out[n] = {
            'name': read_file(r + '/name'),
            'time': read_file(r + '/time'),
            'date': read_file(r + '/date'),
            'epoch': epoch,
            'local': local,
        }
    return out


def sensors():
    out = []
    for d in sorted(glob.glob('/sys/class/hwmon/hwmon*')):
        name = read_file(d + '/name')
        if not name:
            continue
        item = {'name': name}
        try:
            item['temp_c'] = round(int(read_file(d + '/temp1_input')) / 1000.0, 2)
        except ValueError:
            pass
        try:
            item['humidity'] = round(int(read_file(d + '/humidity1_input')) / 1000.0, 1)
        except ValueError:
            pass
        if len(item) > 1:
            out.append(item)
    return out


def net_info():
    res = {'ifaces': {}}
    rc, out, _ = run(['ip', '-4', '-o', 'addr', 'show'])
    for line in out.splitlines():
        p = line.split()
        if len(p) >= 4:
            res['ifaces'].setdefault(p[1], {})['ipv4'] = p[3].split('/')[0]
    rc, out, _ = run(['iw', 'dev', 'wlan0', 'info'])
    m = re.search(r'ssid\s+(\S+)', out)
    if m:
        res['ssid'] = m.group(1)
    if re.search(r'type\s+AP', out):
        res['wlan_type'] = 'AP'
    elif 'managed' in out:
        res['wlan_type'] = 'station'
    else:
        res['wlan_type'] = 'unknown'
    return res


def ap_clients():
    leases = {}
    for f in glob.glob('/tmp/create_ap.wlan0.conf.*/dnsmasq.leases'):
        for line in read_file(f).splitlines():
            p = line.split()
            if len(p) >= 4:
                leases[p[1].lower()] = {'ip': p[2], 'hostname': '' if p[3] == '*' else p[3]}
    stations = {}
    rc, out, _ = run(['iw', 'dev', 'wlan0', 'station', 'dump'])
    cur = None
    for line in out.splitlines():
        if line.startswith('Station '):
            mac = line.split()[1].lower()
            cur = {'mac': mac}
            stations[mac] = cur
        elif cur is not None and ':' in line:
            k, v = line.split(':', 1)
            k = k.strip()
            v = v.strip()
            if k == 'signal':
                try:
                    cur['signal_dbm'] = int(v.split()[0])
                except (ValueError, IndexError):
                    pass
            elif k == 'tx bitrate':
                cur['tx_rate'] = ' '.join(v.split()[:2])
            elif k == 'connected time':
                try:
                    cur['connected_s'] = int(v.split()[0])
                except (ValueError, IndexError):
                    pass
    ctrls = glob.glob('/tmp/create_ap.wlan0.conf.*/hostapd_ctrl')
    if ctrls:
        rc, out, _ = run(['hostapd_cli', '-p', ctrls[0], 'all_sta'])
        macs = [l.strip().lower() for l in out.splitlines()
                if re.match(r'^([0-9a-f]{2}:){5}[0-9a-f]{2}$', l.strip(), re.I)]
        for mac in macs:
            st = stations.setdefault(mac, {'mac': mac})
            rc2, out2, _ = run(['hostapd_cli', '-p', ctrls[0], 'sta', mac])
            for line in out2.splitlines():
                if '=' not in line:
                    continue
                k, v = line.split('=', 1)
                k = k.strip()
                v = v.strip()
                if k == 'flags':
                    st['state'] = '已认证' if 'AUTHORIZED' in v else ('已关联' if 'ASSOC' in v else ('已认证中' if 'AUTH' in v else '连接中'))
                elif k in ('connected_time', 'signal', 'rx_bytes', 'tx_bytes'):
                    try:
                        n = int(v)
                    except ValueError:
                        continue
                    if k == 'connected_time':
                        st['connected_s'] = n
                    elif k == 'signal' and n != 0 and 'signal_dbm' not in st:
                        st['signal_dbm'] = n
                    elif k == 'rx_bytes':
                        st['rx_bytes'] = n
                    elif k == 'tx_bytes':
                        st['tx_bytes'] = n
    for mac in leases:
        stations.setdefault(mac, {'mac': mac})
    result = []
    for mac, st in stations.items():
        l = leases.get(mac, {})
        st['ip'] = l.get('ip', '')
        st['hostname'] = l.get('hostname', '')
        result.append(st)
    return result


def services():
    res = {}
    for s in ('chrony', 'gpsd', 'create_ap', 'ntpbox-web'):
        rc, out, _ = run(['systemctl', 'is-active', s])
        res[s] = out.strip() or 'unknown'
    return res


def status():
    gps = gps_info()
    maybe_auto_tz(gps)
    res = {
        'chrony': chrony_tracking(),
        'sources': chrony_sources(),
        'gps': gps,
        'pps': pps_info(),
        'rtc': rtc_info(),
        'sensors': sensors(),
        'net': net_info(),
        'clients': ap_clients(),
        'services': services(),
    }
    # 时间戳放在所有数据采集之后，尽量贴近响应发出的时刻
    res['system'] = system_info()
    return res


def _ntp_query(host, timeout=1.5):
    t0 = time.time()
    res = {'host': host, 'ok': False, 'rtt_ms': None, 'offset_ms': None, 'stratum': None, 'ts': int(t0)}
    try:
        infos = socket.getaddrinfo(host, 123, socket.AF_INET, socket.SOCK_DGRAM)
        if not infos:
            res['error'] = 'DNS 失败'
            return res
        ip = infos[0][4][0]
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(timeout)
        pkt = b'\x1b' + 47 * b'\x00'
        t1 = time.time()
        s.sendto(pkt, (ip, 123))
        data, _ = s.recvfrom(512)
        t4 = time.time()
        s.close()
        if len(data) < 48:
            res['error'] = '响应过短'
            return res
        li = (data[0] >> 6) & 3
        ver = (data[0] >> 3) & 7
        mode = data[0] & 7
        stratum = data[1]
        if mode != 4 or stratum == 0 or stratum >= 16 or li == 3:
            res['error'] = 'KoD/未同步'
            res['stratum'] = stratum
            return res

        def ts(b):
            sec = int.from_bytes(b[0:4], 'big') - 2208988800
            frac = int.from_bytes(b[4:8], 'big') / 4294967296.0
            return sec + frac

        t2 = ts(data[32:40])
        t3 = ts(data[40:48])
        rtt = t4 - t1
        delay = rtt - (t3 - t2)
        offset = ((t2 - t1) + (t3 - t4)) / 2.0
        res.update({'ok': True, 'rtt_ms': round(rtt * 1000, 1), 'offset_ms': round(offset * 1000, 2),
                    'delay_ms': round(delay * 1000, 1), 'stratum': stratum, 'ip': ip})
    except Exception as e:
        res['error'] = str(e) or e.__class__.__name__
    return res


def _measure_hosts(hosts):
    hosts = [h for h in hosts if h in NTP_HOST_IDS]
    out = {}
    if not hosts:
        return out
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(16, len(hosts))) as ex:
        for r in ex.map(_ntp_query, hosts):
            out[r['host']] = r
    return out


def _load_ntp_state():
    try:
        st = json.loads(read_file(NTP_SOURCE_FILE, '{}') or '{}')
    except ValueError:
        st = {}
    if not isinstance(st, dict):
        st = {}
    st.setdefault('mode', 'auto')
    st.setdefault('selected', [])
    st.setdefault('results', {})
    st.setdefault('updated', 0)
    return st


def _save_ntp_state(st):
    tmp = NTP_SOURCE_FILE + '.new'
    with open(tmp, 'w') as f:
        json.dump(st, f, ensure_ascii=False)
    os.replace(tmp, NTP_SOURCE_FILE)


def _apply_ntp_sources(hosts):
    try:
        os.makedirs(SOURCES_DIR, exist_ok=True)
        legacy = os.path.join(SOURCES_DIR, 'domestic.sources')
        if os.path.exists(legacy):
            os.remove(legacy)
        lines = ['# managed by ntpbox web ui (网络 NTP 源)'] + [f'server {h} iburst' for h in hosts]
        with open(os.path.join(SOURCES_DIR, 'network.sources'), 'w') as f:
            f.write('\n'.join(lines) + '\n')
        run(['chronyc', 'reload', 'sources'], timeout=5)
    except Exception:
        pass


def _ntp_payload(st):
    servers = []
    best = None
    for host, name, region in NTP_SERVERS:
        r = st.get('results', {}).get(host, {})
        item = {'host': host, 'name': name, 'region': region,
                'ok': bool(r.get('ok')), 'rtt_ms': r.get('rtt_ms'), 'offset_ms': r.get('offset_ms'),
                'stratum': r.get('stratum'), 'error': r.get('error')}
        servers.append(item)
        if item['ok'] and item['rtt_ms'] is not None:
            if best is None or item['rtt_ms'] < best[0]:
                best = (item['rtt_ms'], host)
    return {'mode': st.get('mode', 'auto'), 'selected': st.get('selected', []),
            'best': best[1] if best else None, 'updated': st.get('updated', 0), 'servers': servers}


def ntp_sources_info():
    st = _load_ntp_state()
    if not st.get('selected'):
        res = _measure_hosts(list(NTP_HOST_IDS))
        st['results'] = res
        oks = [(r['rtt_ms'], h) for h, r in res.items() if r.get('ok')]
        if oks:
            best = min(oks)[1]
            st['mode'] = 'auto'
            st['selected'] = [best]
            st['updated'] = int(time.time())
            _apply_ntp_sources([best])
            _save_ntp_state(st)
    return _ntp_payload(st)


def ntp_measure(hosts):
    st = _load_ntp_state()
    if hosts:
        targets = [h for h in hosts if h in NTP_HOST_IDS]
    else:
        targets = list(NTP_HOST_IDS)
    res = _measure_hosts(targets)
    st.setdefault('results', {}).update(res)
    st['updated'] = int(time.time())
    _save_ntp_state(st)
    payload = _ntp_payload(st)
    payload['results'] = res
    return payload


def ntp_select(req):
    st = _load_ntp_state()
    mode = str(req.get('mode', ''))
    if mode == 'auto':
        res = _measure_hosts(list(NTP_HOST_IDS))
        st['results'] = res
        oks = [(r['rtt_ms'], h) for h, r in res.items() if r.get('ok')]
        if not oks:
            _save_ntp_state(st)
            return {'ok': False, 'error': '所有 NTP 服务器测速失败', 'state': _ntp_payload(st)}
        best = min(oks)[1]
        st['mode'] = 'auto'
        st['selected'] = [best]
        st['updated'] = int(time.time())
        _apply_ntp_sources([best])
        _save_ntp_state(st)
        payload = _ntp_payload(st)
        payload.update({'ok': True, 'message': f'已自动选择最低延迟服务器：{best}（{res[best]["rtt_ms"]} ms）'})
        return payload
    if mode == 'manual':
        hosts = []
        for h in req.get('hosts', []):
            h = str(h)
            if h in NTP_HOST_IDS and h not in hosts:
                hosts.append(h)
        if not hosts:
            return {'ok': False, 'error': '请至少选择一个 NTP 服务器', 'state': _ntp_payload(st)}
        st['mode'] = 'manual'
        st['selected'] = hosts
        st['updated'] = int(time.time())
        _apply_ntp_sources(hosts)
        _save_ntp_state(st)
        payload = _ntp_payload(st)
        payload.update({'ok': True, 'message': '已应用手动选择：' + '、'.join(hosts)})
        return payload
    return {'ok': False, 'error': '参数错误'}


def _load_wifi_reset():
    st = {}
    try:
        st = json.loads(read_file(WIFI_RESET_FILE, '{}') or '{}')
    except ValueError:
        st = {}
    if not isinstance(st, dict):
        st = {}
    if 'enabled' not in st or 'time' not in st:
        t = read_file(WIFI_TIMER_FILE)
        m = re.search(r'OnCalendar=\*-\*-\* (\d{2}:\d{2}):00', t)
        st.setdefault('time', m.group(1) if m else '04:30')
        rc, out, _ = run(['systemctl', 'is-enabled', 'wifi-restart.timer'])
        st.setdefault('enabled', out.strip() == 'enabled')
    return {'enabled': bool(st.get('enabled')), 'time': st.get('time', '04:30')}


def _next_run(time_str):
    try:
        hh, mm = [int(x) for x in time_str.split(':')[:2]]
    except (ValueError, IndexError):
        return ''
    now = time.localtime()
    tgt = time.mktime((now.tm_year, now.tm_mon, now.tm_mday, hh, mm, 0, 0, 0, -1))
    if tgt <= time.time():
        tgt += 86400
    return time.strftime('%Y-%m-%d %H:%M', time.localtime(tgt))


def wifi_reset_info():
    st = _load_wifi_reset()
    st['next'] = _next_run(st['time']) if st['enabled'] else ''
    return st


def save_wifi_reset(enabled, time_str):
    time_str = str(time_str or '').strip()
    if not re.match(r'^([01]\d|2[0-3]):[0-5]\d$', time_str):
        return {'ok': False, 'error': '时间格式需为 HH:MM（00:00~23:59）'}
    timer = '[Unit]\n' \
            'Description=Daily WiFi AP restart\n\n' \
            '[Timer]\n' \
            f'OnCalendar=*-*-* {time_str}:00\n' \
            'Persistent=true\n\n' \
            '[Install]\n' \
            'WantedBy=timers.target\n'
    tmp = WIFI_TIMER_FILE + '.new'
    with open(tmp, 'w') as f:
        f.write(timer)
    os.replace(tmp, WIFI_TIMER_FILE)
    run(['systemctl', 'daemon-reload'])
    if enabled:
        run(['systemctl', 'enable', 'wifi-restart.timer'])
        run(['systemctl', 'restart', 'wifi-restart.timer'])
        msg = f'已启用 WiFi 每日定时重启：{time_str}'
    else:
        run(['systemctl', 'disable', '--now', 'wifi-restart.timer'])
        msg = '已关闭 WiFi 定时重启'
    try:
        with open(WIFI_RESET_FILE, 'w') as f:
            json.dump({'enabled': bool(enabled), 'time': time_str}, f)
    except OSError:
        pass
    return {'ok': True, 'message': msg, 'state': wifi_reset_info()}


def parse_ap_conf():
    conf = {}
    for line in read_file(AP_CONF).splitlines():
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        k, v = line.split('=', 1)
        conf[k.strip()] = v.strip()
    return conf


def phy_channels():
    chans = {'2.4': [], '5': []}
    rc, out, _ = run(['iw', 'phy', 'phy0', 'info'])
    band = None
    for line in out.splitlines():
        if 'Band 1:' in line:
            band = '2.4'
        elif 'Band 2:' in line:
            band = '5'
        elif band:
            m = re.search(r'\*\s*([\d.]+)\s*MHz\s*\[(\d+)\]', line)
            if m:
                freq = int(float(m.group(1)))
                ch = int(m.group(2))
                if band == '2.4' and 1 <= ch <= 13:
                    chans[band].append(ch)
                elif band == '5' and ch in (149, 153, 157, 161, 165):
                    chans[band].append(ch)
    for b in chans:
        chans[b] = sorted(set(chans[b]))
    return chans


def ap_runtime():
    res = {'running': False, 'clients': ap_clients()}
    rc, out, _ = run(['iw', 'dev', 'wlan0', 'info'])
    if re.search(r'type\s+AP', out):
        res['running'] = True
        m = re.search(r'ssid\s+(\S+)', out)
        if m:
            res['ssid'] = m.group(1)
    ctrls = glob.glob('/tmp/create_ap.wlan0.conf.*/hostapd_ctrl')
    if ctrls:
        rc, out2, _ = run(['hostapd_cli', '-p', ctrls[0], 'status'])
        m = re.search(r'state=(\S+)', out2)
        res['state'] = m.group(1) if m else ''
        m = re.search(r'freq=(\d+)', out2)
        if m:
            freq = int(m.group(1))
            res['freq'] = freq
            res['band'] = '2.4' if freq < 3000 else '5'
            res['channel'] = (freq - 2407) // 5 if freq < 3000 else (freq - 5000) // 5
        m = re.search(r'ssid\[0\]=(\S+)', out2)
        if m and 'ssid' not in res:
            res['ssid'] = m.group(1)
    rc, out3, _ = run(['ip', '-4', '-o', 'addr', 'show', 'wlan0'])
    m = re.search(r'inet\s+(\d+\.\d+\.\d+\.\d+)', out3)
    res['ip'] = m.group(1) if m else ''
    return res


def ap_info():
    conf = parse_ap_conf()
    chans = phy_channels()
    gw = conf.get('GATEWAY', '192.168.12.1')
    prefix = gw.rsplit('.', 1)[0] if gw.count('.') == 3 else '192.168.12'
    ch = conf.get('CHANNEL', '')
    try:
        channel = int(ch)
    except ValueError:
        channel = chans['2.4'][0] if chans['2.4'] else 1
    try:
        lease = int(conf.get('DHCP_LEASE', '24h').rstrip('h'))
    except ValueError:
        lease = 24
    try:
        netmask = int(conf.get('NETMASK', 24))
    except ValueError:
        netmask = 24
    return {
        'config': {
            'ssid': conf.get('SSID', 'OrangePi-NTP'),
            'passphrase': conf.get('PASSPHRASE', ''),
            'band': conf.get('FREQ_BAND', '2.4'),
            'channel': channel,
            'gateway': gw,
            'dhcp_start': conf.get('DHCP_RANGE_START') or prefix + '.10',
            'dhcp_end': conf.get('DHCP_RANGE_END') or prefix + '.250',
            'lease_h': lease,
            'netmask': netmask,
        },
        'channels': chans,
        'runtime': ap_runtime(),
    }


TIME_SOURCE_MODES = [
    ('auto', '自动（按精度选最准的，默认）'),
    ('pps', 'GPS PPS 秒脉冲（强制）'),
    ('nmea', 'GPS 串口时间 NMEA（强制，精度约 0.1 秒）'),
    ('network', '网络 NTP 服务器（强制，需联网）'),
]
TIME_SOURCE_IDS = [m for m, _ in TIME_SOURCE_MODES]


def _load_time_source():
    try:
        st = json.loads(read_file(TIME_SOURCE_FILE, '{}') or '{}')
        mode = st.get('mode', 'auto')
    except ValueError:
        mode = 'auto'
    return mode if mode in TIME_SOURCE_IDS else 'auto'


def _apply_time_source(mode):
    # auto：全部源可选，chrony 按精度自动选最准的（PPS 用 prefer 作平局优先）；
    # pps/nmea/network：强制只用指定源（其余加 noselect 屏蔽）
    nmea_sel = mode in ('auto', 'nmea')
    pps_sel = mode in ('auto', 'pps')
    lines = ['# managed by ntpbox web ui (优先时间源)',
             'refclock SHM 0 offset 0.212 delay 0.2 refid NMEA' + ('' if nmea_sel else ' noselect'),
             'refclock PPS /dev/pps0 refid PPS' + (' prefer' if pps_sel else '') + ' lock NMEA' + ('' if pps_sel else ' noselect')]
    try:
        os.makedirs(os.path.dirname(REFCLOCK_CONF), exist_ok=True)
        tmp = REFCLOCK_CONF + '.new'
        with open(tmp, 'w') as f:
            f.write('\n'.join(lines) + '\n')
        os.replace(tmp, REFCLOCK_CONF)
    except OSError as e:
        return str(e)
    run(['systemctl', 'restart', 'chrony'], timeout=15)
    return None


def time_source_info():
    mode = _load_time_source()
    return {'mode': mode,
            'modes': [{'id': m, 'label': l} for m, l in TIME_SOURCE_MODES],
            'sources': chrony_sources()}


def set_time_source(req):
    mode = str(req.get('mode', ''))
    if mode not in TIME_SOURCE_IDS:
        return {'ok': False, 'error': '未知时间源'}
    try:
        tmp = TIME_SOURCE_FILE + '.new'
        with open(tmp, 'w') as f:
            json.dump({'mode': mode}, f)
        os.replace(tmp, TIME_SOURCE_FILE)
    except OSError as e:
        return {'ok': False, 'error': str(e)}
    err = _apply_time_source(mode)
    if err:
        return {'ok': False, 'error': '写入 chrony 配置失败：' + err}
    label = dict(TIME_SOURCE_MODES)[mode]
    return {'ok': True, 'mode': mode,
            'message': f'已切换优先时间源：{label}（校准服务已重启，约 1 分钟内重新锁定）'}


def sync_chrony_allow(gw, prefix=24):
    try:
        net = str(ipaddress.IPv4Network(f'{gw}/{prefix}', strict=False))
    except ValueError:
        return
    conf = '/etc/chrony/chrony.conf'
    text = read_file(conf)
    if not text:
        return
    lines = [l for l in text.splitlines() if not l.strip().startswith('allow ')]
    lines.append('allow ' + net)
    try:
        with open(conf, 'w') as f:
            f.write('\n'.join(lines) + '\n')
    except OSError:
        return
    run(['chronyc', 'allow', net])


def save_ap_settings(p):
    errs = []
    ssid = str(p.get('ssid', '')).strip()
    if not 1 <= len(ssid) <= 32:
        errs.append('WiFi 名称需要 1~32 个字符')
    pw = str(p.get('passphrase', ''))
    if not 8 <= len(pw) <= 63:
        errs.append('WiFi 密码需要 8~63 位（WPA2 要求）')
    band = str(p.get('band', '2.4'))
    chans = phy_channels()
    if band not in chans or not chans[band]:
        errs.append('不支持的频段')
    try:
        channel = int(p.get('channel'))
    except (TypeError, ValueError):
        channel = -1
    if band in chans and channel not in chans[band]:
        errs.append(f'{band}GHz 不支持信道 {p.get("channel")}')
    gw = str(p.get('gateway', '')).strip()
    dstart = str(p.get('dhcp_start', '')).strip()
    dend = str(p.get('dhcp_end', '')).strip()
    try:
        netmask = int(p.get('netmask', 24))
    except (TypeError, ValueError):
        netmask = -1
    if not 16 <= netmask <= 30:
        errs.append('子网掩码需在 /16 ~ /30 之间')
    try:
        ip_gw = ipaddress.IPv4Address(gw)
        ip_s = ipaddress.IPv4Address(dstart)
        ip_e = ipaddress.IPv4Address(dend)
    except ValueError:
        errs.append('IP 地址格式不正确')
    else:
        if 16 <= netmask <= 30:
            net = ipaddress.IPv4Network(f'{gw}/{netmask}', strict=False)
            for ip_, label in ((ip_gw, '网关 IP'), (ip_s, 'DHCP 起始 IP'), (ip_e, 'DHCP 结束 IP')):
                if ip_ not in net:
                    errs.append(f'{label} 不在 {net} 网段内')
                elif ip_ in (net.network_address, net.broadcast_address):
                    errs.append(f'{label} 不能是网络地址或广播地址')
            if int(ip_s) > int(ip_e):
                errs.append('DHCP 起始 IP 不能大于结束 IP')
            if ip_s <= ip_gw <= ip_e:
                errs.append('网关 IP 不能在 DHCP 分配范围内')
    try:
        lease = int(p.get('lease_h', 24))
    except (TypeError, ValueError):
        lease = 0
    if not 1 <= lease <= 720:
        errs.append('租期需在 1~720 小时之间')
    if errs:
        return {'ok': False, 'error': '；'.join(errs)}
    old_conf = parse_ap_conf()
    try:
        with open(AP_CONF) as f:
            old_text = f.read()
    except OSError:
        old_text = ''
    wifi_if = old_conf.get('WIFI_IFACE', 'wlan0')
    inet_if = old_conf.get('INTERNET_IFACE', 'eth0')
    ht = 1 if band == '5' else 0
    ac = 1 if band == '5' else 0
    vht = '[RXLDPC][SHORT-GI-80][MAX-A-MPDU-LEN-EXP3]' if band == '5' else ''
    seclines = [
        f'CHANNEL={channel}',
        f'GATEWAY={gw}',
        'WPA_VERSION=2',
        'ETC_HOSTS=0',
        'DHCP_DNS=gateway',
        'NO_DNS=0',
        'NO_DNSMASQ=0',
        'HIDDEN=0',
        'MAC_FILTER=0',
        'MAC_FILTER_ACCEPT=/etc/hostapd/hostapd.accept',
        'ISOLATE_CLIENTS=0',
        'SHARE_METHOD=nat',
        f'IEEE80211N={ht}',
        f'IEEE80211AC={ac}',
        'HT_CAPAB=[HT40+]',
        f'VHT_CAPAB={vht}',
        'DRIVER=nl80211',
        'NO_VIRT=1',
        'COUNTRY=',
        f'FREQ_BAND={band}',
        'NEW_MACADDR=',
        'DAEMONIZE=0',
        'NO_HAVEGED=0',
        f'WIFI_IFACE={wifi_if}',
        f'INTERNET_IFACE={inet_if}',
        f'SSID={ssid}',
        f'PASSPHRASE={pw}',
        'USE_PSK=0',
        f'DHCP_RANGE_START={dstart}',
        f'DHCP_RANGE_END={dend}',
        f'DHCP_LEASE={lease}h',
        f'NETMASK={netmask}',
    ]
    tmp = AP_CONF + '.new'
    with open(tmp, 'w') as f:
        f.write('\n'.join(seclines) + '\n')
    os.replace(tmp, AP_CONF)
    run(['systemctl', 'restart', 'create_ap'], timeout=15)
    ok = False
    for _ in range(18):
        time.sleep(1)
        rt = ap_runtime()
        if rt.get('running') and rt.get('state') == 'ENABLED' and rt.get('ssid') == ssid:
            ok = True
            break
    if ok:
        sync_chrony_allow(gw, netmask)
        return {'ok': True, 'message': f'已应用：SSID {ssid} · {band}GHz 信道 {channel} · 网关 {gw}/{netmask} · DHCP {dstart}~{dend}（租期 {lease} 小时）'}
    if old_text:
        try:
            with open(AP_CONF, 'w') as f:
                f.write(old_text)
        except OSError:
            pass
        run(['systemctl', 'restart', 'create_ap'], timeout=15)
    log = run(['journalctl', '-u', 'create_ap', '-o', 'cat', '-n', '8', '--no-pager'])[1]
    return {'ok': False, 'error': '热点启动失败（已尝试 18 秒，已恢复原配置）', 'log': log[-500:]}


ACTIONS = {
    'sync_rtc': ['hwclock', '-w', '-f', '/dev/rtc1'],
    'restart_chrony': ['systemctl', 'restart', 'chrony'],
    'restart_gpsd': ['systemctl', 'restart', 'gpsd'],
    'restart_ap': ['systemctl', 'restart', 'create_ap'],
}


WS_GUID = '258EAFA5-E914-47DA-95CA-C5AB0DC85B11'


def _ws_send(sock, data, opcode=2):
    n = len(data)
    hdr = bytearray([0x80 | opcode])
    if n < 126:
        hdr.append(n)
    elif n < 65536:
        hdr.append(126)
        hdr += struct.pack('>H', n)
    else:
        hdr.append(127)
        hdr += struct.pack('>Q', n)
    sock.sendall(bytes(hdr) + data)


def _ws_parse(buf):
    if len(buf) < 2:
        return None
    b0, b1 = buf[0], buf[1]
    opcode = b0 & 0x0F
    masked = b1 & 0x80
    ln = b1 & 0x7F
    idx = 2
    if ln == 126:
        if len(buf) < 4:
            return None
        ln = struct.unpack('>H', bytes(buf[2:4]))[0]
        idx = 4
    elif ln == 127:
        if len(buf) < 10:
            return None
        ln = struct.unpack('>Q', bytes(buf[2:10]))[0]
        idx = 10
    maskkey = None
    if masked:
        if len(buf) < idx + 4:
            return None
        maskkey = bytes(buf[idx:idx + 4])
        idx += 4
    if len(buf) < idx + ln:
        return None
    payload = bytes(buf[idx:idx + ln])
    if maskkey:
        payload = bytes(x ^ maskkey[i & 3] for i, x in enumerate(payload))
    return opcode, payload, idx + ln


def ws_terminal(sock):
    master = slave = None
    proc = None
    try:
        master, slave = pty.openpty()
        fcntl.ioctl(master, termios.TIOCSWINSZ, struct.pack('HHHH', 30, 100, 0, 0))
        env = dict(os.environ)
        env.update({'TERM': 'xterm-256color', 'LANG': 'C.UTF-8', 'HOME': '/root', 'USER': 'root',
                    'PATH': '/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin',
                    'PS1': '\\u@\\h:\\w\\$ '})
        proc = subprocess.Popen(['/bin/bash', '-l'], stdin=slave, stdout=slave, stderr=slave,
                                preexec_fn=os.setsid, cwd='/root', env=env, close_fds=True)
        os.close(slave)
        slave = None
        buf = bytearray()
        while True:
            try:
                r, _, _ = select.select([sock, master], [], [], 1.0)
            except (OSError, ValueError):
                break
            if master in r:
                try:
                    data = os.read(master, 4096)
                except OSError:
                    data = b''
                if not data:
                    break
                try:
                    _ws_send(sock, data, 2)
                except OSError:
                    break
            if sock in r:
                try:
                    chunk = sock.recv(65536)
                except OSError:
                    break
                if not chunk:
                    break
                buf += chunk
                while True:
                    fr = _ws_parse(buf)
                    if fr is None:
                        break
                    opcode, payload, used = fr
                    del buf[:used]
                    if opcode == 8:
                        try:
                            _ws_send(sock, b'', 8)
                        except OSError:
                            pass
                        return
                    if opcode == 9:
                        try:
                            _ws_send(sock, payload, 10)
                        except OSError:
                            pass
                    elif opcode in (1, 2):
                        if payload[:1] == b'\x00':
                            try:
                                j = json.loads(payload[1:].decode('utf-8', 'ignore'))
                                rows = int(j.get('rows', 30))
                                cols = int(j.get('cols', 100))
                                rows = max(2, min(200, rows))
                                cols = max(10, min(400, cols))
                                fcntl.ioctl(master, termios.TIOCSWINSZ, struct.pack('HHHH', rows, cols, 0, 0))
                            except Exception:
                                pass
                        else:
                            try:
                                os.write(master, payload)
                            except OSError:
                                pass
    except Exception:
        pass
    finally:
        if proc is not None:
            try:
                os.killpg(proc.pid, signal.SIGHUP)
            except Exception:
                pass
            try:
                proc.terminate()
            except Exception:
                pass
        if master is not None:
            try:
                os.close(master)
            except OSError:
                pass
        if slave is not None:
            try:
                os.close(slave)
            except OSError:
                pass


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body, ctype='application/json; charset=utf-8', extra=None):
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code=200, extra=None):
        self._send(code, json.dumps(obj).encode(), extra=extra)

    def _cookie_token(self):
        for part in (self.headers.get('Cookie') or '').split(';'):
            if '=' in part:
                k, v = part.split('=', 1)
                if k.strip() == COOKIE_NAME:
                    return v.strip()
        return ''

    def _auth_user(self):
        tok = self._cookie_token()
        return verify_token(tok) if tok else None

    def _unauth(self):
        self._json({'ok': False, 'error': '未登录或登录已过期', 'auth': False}, 401)

    def do_GET(self):
        if self.path in ('/', '/index.html'):
            try:
                with open(os.path.join(STATIC, 'index.html'), 'rb') as f:
                    body = f.read()
            except OSError:
                self.send_error(404)
                return
            self._send(200, body, 'text/html; charset=utf-8')
        elif self.path.startswith('/ws/term'):
            if not self._auth_user():
                self._json({'ok': False, 'error': '未登录', 'auth': False}, 401)
                return
            key = self.headers.get('Sec-WebSocket-Key', '')
            if not key:
                self.send_error(400)
                return
            accept = base64.b64encode(hashlib.sha1((key + WS_GUID).encode()).digest()).decode()
            resp = ('HTTP/1.1 101 Switching Protocols\r\n'
                    'Upgrade: websocket\r\n'
                    'Connection: Upgrade\r\n'
                    'Sec-WebSocket-Accept: ' + accept + '\r\n\r\n')
            try:
                self.connection.sendall(resp.encode())
            except OSError:
                return
            self.close_connection = True
            ws_terminal(self.connection)
            return
        elif self.path.startswith('/vendor/') or self.path.startswith('/icons/'):
            if self.path.startswith('/icons/'):
                sub = 'icons'
                name = self.path[len('/icons/'):].split('?')[0]
            else:
                sub = 'vendor'
                name = self.path[len('/vendor/'):].split('?')[0]
            if '/' in name or '\\' in name or '..' in name:
                self.send_error(404)
                return
            try:
                with open(os.path.join(STATIC, sub, name), 'rb') as f:
                    body = f.read()
            except OSError:
                self.send_error(404)
                return
            if name.endswith('.css'):
                ctype = 'text/css; charset=utf-8'
            elif name.endswith('.png'):
                ctype = 'image/png'
            else:
                ctype = 'application/javascript; charset=utf-8'
            self._send(200, body, ctype)
        elif self.path.startswith('/api/me'):
            u = self._auth_user()
            self._json({'authenticated': bool(u), 'username': u or ''})
        elif self.path.startswith('/api/'):
            if not self._auth_user():
                self._unauth()
                return
            if self.path.startswith('/api/status'):
                self._json(status())
            elif self.path.startswith('/api/timezones'):
                self._json(ZONES)
            elif self.path.startswith('/api/ap'):
                self._json(ap_info())
            elif self.path.startswith('/api/ntp_sources'):
                self._json(ntp_sources_info())
            elif self.path.startswith('/api/time_source'):
                self._json(time_source_info())
            elif self.path.startswith('/api/wifi_reset'):
                self._json(wifi_reset_info())
            else:
                self.send_error(404)
        else:
            self.send_error(404)

    def do_POST(self):
        try:
            ln = int(self.headers.get('Content-Length', '0'))
            req = json.loads(self.rfile.read(ln) or b'{}')
        except Exception:
            self._json({'ok': False, 'error': '请求格式错误'}, 400)
            return
        if self.path.startswith('/api/login'):
            user = str(req.get('username', ''))
            pw = str(req.get('password', ''))
            if check_credentials(user, pw):
                tok = make_token(user)
                cookie = f'{COOKIE_NAME}={tok}; Path=/; HttpOnly; SameSite=Lax; Max-Age={SESSION_DAYS * 86400}'
                self._json({'ok': True, 'username': user}, extra={'Set-Cookie': cookie})
            else:
                time.sleep(0.5)
                self._json({'ok': False, 'error': '用户名或密码错误'}, 401)
            return
        if self.path.startswith('/api/logout'):
            cookie = f'{COOKIE_NAME}=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0'
            self._json({'ok': True}, extra={'Set-Cookie': cookie})
            return
        if not self.path.startswith('/api/'):
            self.send_error(404)
            return
        auth_user = self._auth_user()
        if not auth_user:
            self._unauth()
            return
        if self.path.startswith('/api/account'):
            cur = str(req.get('current_password', ''))
            if not check_credentials(auth_user, cur):
                self._json({'ok': False, 'error': '当前密码不正确'})
                return
            new_user = str(req.get('username', '')).strip()
            new_pw = str(req.get('new_password', ''))
            if not 1 <= len(new_user) <= 32 or '|' in new_user or '\n' in new_user:
                self._json({'ok': False, 'error': '用户名需 1~32 个字符且不能包含 | 或换行'})
                return
            if not 4 <= len(new_pw) <= 64:
                self._json({'ok': False, 'error': '新密码需 4~64 位'})
                return
            a = load_auth()
            a['username'] = new_user
            a['salt'], a['hash'] = _hash_pw(new_pw)
            save_auth(a)
            _rotate_secret()
            self._json({'ok': True, 'message': '账户已更新，请重新登录'})
            return
        if self.path.startswith('/api/ntp_measure'):
            hosts = req.get('hosts') or []
            if not isinstance(hosts, list):
                hosts = []
            self._json(ntp_measure([str(h) for h in hosts]))
            return
        if self.path.startswith('/api/ntp_select'):
            self._json(ntp_select(req))
            return
        if self.path.startswith('/api/time_source'):
            self._json(set_time_source(req))
            return
        if self.path.startswith('/api/wifi_reset'):
            self._json(save_wifi_reset(bool(req.get('enabled')), str(req.get('time', ''))))
            return
        if self.path.startswith('/api/ap_settings'):
            self._json(save_ap_settings(req))
            return
        if self.path.startswith('/api/action'):
            name = req.get('action')
            if name == 'set_timezone':
                tz = str(req.get('tz', ''))
                if tz == 'auto':
                    set_tz_mode('auto')
                    _LAST_AUTO_CHECK[0] = 0.0
                    g = gps_info()
                    lat, lon = g.get('lat'), g.get('lon')
                    if g.get('fix') and lat is not None and lon is not None:
                        found = tz_from_coords(lat, lon)
                        if found and apply_timezone(found):
                            self._json({'ok': True, 'message': f'已启用自动时区（依据 GPS 定位 {lat:.2f}, {lon:.2f}）→ {found}'})
                            return
                        self._json({'ok': False, 'error': '已启用自动时区，但无法解析该坐标对应的时区'})
                        return
                    self._json({'ok': True, 'message': '已启用自动时区；当前 GPS 未定位，定位成功后会自动设置'})
                    return
                if tz not in ZONE_IDS:
                    self._json({'ok': False, 'error': '未知时区'})
                    return
                set_tz_mode('manual')
                rc, out, err = run(['timedatectl', 'set-timezone', tz], timeout=10)
                self._json({'ok': rc == 0, 'message': f'时区已设为 {tz}' if rc == 0 else (out + err).strip()})
                return
            cmd = ACTIONS.get(name)
            if not cmd:
                self._json({'ok': False, 'error': '未知操作'}, 400)
                return
            rc, out, err = run(cmd, timeout=20)
            self._json({'ok': rc == 0, 'rc': rc, 'output': (out + err).strip()})
            return
        self.send_error(404)


if __name__ == '__main__':
    load_auth()
    ThreadingHTTPServer(('0.0.0.0', 80), Handler).serve_forever()
