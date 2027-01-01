#!/usr/bin/env python3
import shutil

p = '/usr/bin/create_ap'
s = open(p).read()
orig = s

if 'DHCP_RANGE_START' not in s:
    s = s.replace('USE_PSK=0\n', 'USE_PSK=0\nDHCP_RANGE_START=\nDHCP_RANGE_END=\nDHCP_LEASE=\n', 1)
    s = s.replace('SSID PASSPHRASE USE_PSK)',
                  'SSID PASSPHRASE USE_PSK DHCP_RANGE_START DHCP_RANGE_END DHCP_LEASE)', 1)
    s = s.replace('dhcp-range=${GATEWAY%.*}.1,${GATEWAY%.*}.254,255.255.255.0,24h',
                  'dhcp-range=${DHCP_RANGE_START:-${GATEWAY%.*}.1},${DHCP_RANGE_END:-${GATEWAY%.*}.254},255.255.255.0,${DHCP_LEASE:-24h}')


# 兼容新版 iw 输出 "2412.0 MHz [1]"（小数频率）
if '24[0-9][0-9](\\.0)?' not in s:
    s = s.replace('grep " 24[0-9][0-9] MHz \\[${CHANNEL_NUM}\\]"',
                  'grep -E " 24[0-9][0-9](\\.0)? MHz \\[${CHANNEL_NUM}\\]"')
    s = s.replace('grep " \\(49[0-9][0-9]\\|5[0-9]\\{3\\}\\) MHz \\[${CHANNEL_NUM}\\]"',
                  'grep -E " (49[0-9][0-9]|5[0-9]{3})(\\.0)? MHz \\[${CHANNEL_NUM}\\]"')

if s != orig:
    shutil.copy2(p, p + '.bak')
    open(p, 'w').write(s)
    print('patched')
else:
    print('no change')
