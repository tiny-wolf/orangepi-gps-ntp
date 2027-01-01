#!/usr/bin/env python3
"""SSD1306 128x64 OLED status display for OrangePi GPS NTP server (I2C bus 1, addr 0x3C/0x3D)."""
import glob
import json
import os
import socket
import subprocess
import time

I2C_BUS = 1
I2C_ADDRS = (0x3C, 0x3D)

FONT = {
    ' ': [0x00, 0x00, 0x00, 0x00, 0x00],
    '!': [0x00, 0x00, 0x5F, 0x00, 0x00],
    '#': [0x14, 0x7F, 0x14, 0x7F, 0x14],
    '%': [0x23, 0x13, 0x08, 0x64, 0x62],
    '(': [0x00, 0x1C, 0x22, 0x41, 0x00],
    ')': [0x00, 0x41, 0x22, 0x1C, 0x00],
    '+': [0x08, 0x08, 0x3E, 0x08, 0x08],
    ',': [0x00, 0x50, 0x30, 0x00, 0x00],
    '-': [0x08, 0x08, 0x08, 0x08, 0x08],
    '.': [0x00, 0x60, 0x60, 0x00, 0x00],
    '/': [0x20, 0x10, 0x08, 0x04, 0x02],
    ':': [0x00, 0x36, 0x36, 0x00, 0x00],
    '<': [0x08, 0x14, 0x22, 0x41, 0x00],
    '=': [0x14, 0x14, 0x14, 0x14, 0x14],
    '>': [0x00, 0x41, 0x22, 0x14, 0x08],
    '?': [0x02, 0x01, 0x51, 0x09, 0x06],
    '[': [0x00, 0x7F, 0x41, 0x41, 0x00],
    ']': [0x00, 0x41, 0x41, 0x7F, 0x00],
    '_': [0x40, 0x40, 0x40, 0x40, 0x40],
    '0': [0x3E, 0x51, 0x49, 0x45, 0x3E],
    '1': [0x00, 0x42, 0x7F, 0x40, 0x00],
    '2': [0x42, 0x61, 0x51, 0x49, 0x46],
    '3': [0x21, 0x41, 0x45, 0x4B, 0x31],
    '4': [0x18, 0x14, 0x12, 0x7F, 0x10],
    '5': [0x27, 0x45, 0x45, 0x45, 0x39],
    '6': [0x3C, 0x4A, 0x49, 0x49, 0x30],
    '7': [0x01, 0x71, 0x09, 0x05, 0x03],
    '8': [0x36, 0x49, 0x49, 0x49, 0x36],
    '9': [0x06, 0x49, 0x49, 0x29, 0x1E],
    'A': [0x7E, 0x11, 0x11, 0x11, 0x7E],
    'B': [0x7F, 0x49, 0x49, 0x49, 0x36],
    'C': [0x3E, 0x41, 0x41, 0x41, 0x22],
    'D': [0x7F, 0x41, 0x41, 0x22, 0x1C],
    'E': [0x7F, 0x49, 0x49, 0x49, 0x41],
    'F': [0x7F, 0x09, 0x09, 0x09, 0x01],
    'G': [0x3E, 0x41, 0x49, 0x49, 0x7A],
    'H': [0x7F, 0x08, 0x08, 0x08, 0x7F],
    'I': [0x00, 0x41, 0x7F, 0x41, 0x00],
    'J': [0x20, 0x40, 0x41, 0x3F, 0x01],
    'K': [0x7F, 0x08, 0x14, 0x22, 0x41],
    'L': [0x7F, 0x40, 0x40, 0x40, 0x40],
    'M': [0x7F, 0x02, 0x0C, 0x02, 0x7F],
    'N': [0x7F, 0x04, 0x08, 0x10, 0x7F],
    'O': [0x3E, 0x41, 0x41, 0x41, 0x3E],
    'P': [0x7F, 0x09, 0x09, 0x09, 0x06],
    'Q': [0x3E, 0x41, 0x51, 0x21, 0x5E],
    'R': [0x7F, 0x09, 0x19, 0x29, 0x46],
    'S': [0x46, 0x49, 0x49, 0x49, 0x31],
    'T': [0x01, 0x01, 0x7F, 0x01, 0x01],
    'U': [0x3F, 0x40, 0x40, 0x40, 0x3F],
    'V': [0x1F, 0x20, 0x40, 0x20, 0x1F],
    'W': [0x3F, 0x40, 0x38, 0x40, 0x3F],
    'X': [0x63, 0x14, 0x08, 0x14, 0x63],
    'Y': [0x07, 0x08, 0x70, 0x08, 0x07],
    'Z': [0x61, 0x51, 0x49, 0x45, 0x43],
}


class SSD1306:
    def __init__(self, bus_num=I2C_BUS):
        import smbus
        self.bus = smbus.SMBus(bus_num)
        self.addr = None
        for a in I2C_ADDRS:
            try:
                self.bus.read_byte(a)
                self.addr = a
                break
            except OSError:
                continue
        if self.addr is None:
            raise OSError('SSD1306 not found on i2c-%d' % bus_num)
        self._cmd(0xAE, 0xD5, 0x80, 0xA8, 0x3F, 0xD3, 0x00, 0x40, 0xA1, 0xC8,
                  0xDA, 0x12, 0x81, 0xCF, 0xD9, 0xF1, 0xDB, 0x40, 0x20, 0x00,
                  0xA4, 0xA6, 0x8D, 0x14, 0xAF)

    def _cmd(self, *cmds):
        self.bus.write_i2c_block_data(self.addr, 0x00, list(cmds))

    def show(self, pages):
        for i in range(8):
            self._cmd(0xB0 + i, 0x00, 0x10)
            data = list(pages[i])
            for off in range(0, 128, 16):
                self.bus.write_i2c_block_data(self.addr, 0x40, data[off:off + 16])


class Canvas:
    def __init__(self):
        self.pages = [bytearray(128) for _ in range(8)]

    def pixel(self, x, y, on=True):
        if 0 <= x < 128 and 0 <= y < 64:
            if on:
                self.pages[y >> 3][x] |= 1 << (y & 7)
            else:
                self.pages[y >> 3][x] &= ~(1 << (y & 7)) & 0xFF

    def text(self, x, y, s, scale=1):
        for ch in s.upper():
            glyph = FONT.get(ch, FONT['?'])
            for col in range(5):
                bits = glyph[col]
                for row in range(8):
                    if bits & (1 << row):
                        for dx in range(scale):
                            for dy in range(scale):
                                self.pixel(x + col * scale + dx, y + row * scale + dy)
            x += 6 * scale
        return x


def read_pps():
    try:
        a = open('/sys/class/pps/pps0/assert').read().strip()
        sf, seq = a.split('#', 1)
        age = time.time() - float(sf)
        return age < 2.5, age
    except Exception:
        return False, None


def gps_info():
    tpv = sky = None
    try:
        s = socket.create_connection(('127.0.0.1', 2947), timeout=0.3)
        s.sendall(b'?WATCH={"enable":true,"json":true};\n?POLL;\n')
        s.settimeout(0.15)
        buf = b''
        t0 = time.time()
        while time.time() - t0 < 0.4:
            try:
                d = s.recv(65536)
            except socket.timeout:
                continue
            if not d:
                break
            buf += d
            if b'"class":"POLL"' in buf:
                break
        s.close()
        for line in buf.decode('utf-8', 'ignore').splitlines():
            try:
                j = json.loads(line)
            except ValueError:
                continue
            if j.get('class') == 'POLL':
                if j.get('tpv'):
                    tpv = j['tpv'][-1]
                if j.get('sky'):
                    sky = j['sky'][-1]
            elif j.get('class') == 'TPV':
                tpv = j
            elif j.get('class') == 'SKY':
                if sky is None or len(j.get('satellites') or []) >= len(sky.get('satellites') or []):
                    sky = j
    except Exception:
        pass
    fix = bool(tpv and (tpv.get('mode') or 0) >= 2)
    used = 0
    if sky:
        used = sum(1 for x in (sky.get('satellites') or []) if x.get('used'))
    return fix, used


def ntp_info(cache):
    now = time.time()
    if now - cache.get('ts', 0) < 5:
        return cache.get('text', 'NTP ?')
    text = 'NTP ?'
    try:
        out = subprocess.run(['chronyc', '-n', 'tracking'], capture_output=True, text=True, timeout=3).stdout
        ref = ''
        strat = ''
        for line in out.splitlines():
            if line.startswith('Reference ID'):
                ref = line.split(':', 1)[1].strip()
            elif line.startswith('Stratum'):
                strat = line.split(':', 1)[1].strip()
        if 'PPS' in ref:
            text = 'NTP PPS LOCK S%s' % strat
        elif ref:
            text = 'NTP NET FALLBACK S%s' % strat
    except Exception:
        pass
    cache['ts'] = now
    cache['text'] = text
    return text


def local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(('192.168.50.1', 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return '?.?.?.?'


def ap_info():
    try:
        ssid = ''
        band = '?'
        for line in open('/etc/create_ap.conf'):
            line = line.strip()
            if line.startswith('SSID='):
                ssid = line.split('=', 1)[1]
            elif line.startswith('FREQ_BAND='):
                band = line.split('=', 1)[1]
        return 'AP %sG %s' % (band, ssid)
    except Exception:
        return 'AP ?'


def temp_info():
    try:
        t = h = cpu = None
        for d in glob.glob('/sys/class/hwmon/hwmon*'):
            try:
                name = open(d + '/name').read().strip()
            except OSError:
                continue
            if name == 'sht3x':
                try:
                    t = int(open(d + '/temp1_input').read()) / 1000.0
                    h = int(open(d + '/humidity1_input').read()) / 1000.0
                except Exception:
                    pass
            elif name == 'cpu_thermal':
                try:
                    cpu = int(open(d + '/temp1_input').read()) / 1000.0
                except Exception:
                    pass
        parts = []
        if t is not None:
            parts.append('T%.1fC' % t)
        if h is not None:
            parts.append('H%.0f%%' % h)
        if cpu is not None:
            parts.append('CPU%.0fC' % cpu)
        return ' '.join(parts) if parts else 'TEMP --'
    except Exception:
        return 'TEMP --'


def main():
    oled = None
    ntp_cache = {}
    while True:
        if oled is None:
            try:
                oled = SSD1306()
                print('OLED found at 0x%02X' % oled.addr, flush=True)
            except Exception as e:
                print('OLED not available: %s' % e, flush=True)
                time.sleep(5)
                continue
        try:
            c = Canvas()
            now = time.localtime()
            c.text((128 - 8 * 12) // 2, 0, time.strftime('%H:%M:%S', now), scale=2)
            c.text(0, 16, time.strftime('%Y-%m-%d %a', now))
            fix, used = gps_info()
            pps_ok, _ = read_pps()
            c.text(0, 24, ('GPS FIX %02dSAT' % used) if fix else 'GPS NO FIX')
            c.text(78, 24, 'PPS OK' if pps_ok else 'PPS --')
            c.text(0, 32, ntp_info(ntp_cache))
            c.text(0, 40, 'IP ' + local_ip())
            c.text(0, 48, ap_info())
            c.text(0, 56, temp_info())
            oled.show(c.pages)
        except Exception as e:
            print('display error: %s' % e, flush=True)
            oled = None
            time.sleep(3)
            continue
        time.sleep(1)


if __name__ == '__main__':
    main()
