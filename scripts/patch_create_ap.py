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

if s != orig:
    shutil.copy2(p, p + '.bak')
    open(p, 'w').write(s)
    print('patched')
else:
    print('no change')
