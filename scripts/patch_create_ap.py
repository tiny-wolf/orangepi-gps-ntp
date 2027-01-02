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

# 自定义子网掩码：NETMASK = 前缀长度（默认 24），替换所有写死的 /24 与 255.255.255.0
if 'NETMASK' not in s:
    s = s.replace('DHCP_RANGE_START=\nDHCP_RANGE_END=\nDHCP_LEASE=\n',
                  'DHCP_RANGE_START=\nDHCP_RANGE_END=\nDHCP_LEASE=\nNETMASK=24\n', 1)
    s = s.replace('SSID PASSPHRASE USE_PSK DHCP_RANGE_START DHCP_RANGE_END DHCP_LEASE)',
                  'SSID PASSPHRASE USE_PSK DHCP_RANGE_START DHCP_RANGE_END DHCP_LEASE NETMASK)', 1)
    calc = '''# ntpbox: 计算网络地址/广播地址/点分掩码（支持自定义 NETMASK 前缀，默认 24）
_ntpbox_ip2int() { local IFS=.; read -r _a _b _c _d <<< "$1"; echo $(( (_a << 24) + (_b << 16) + (_c << 8) + _d )); }
_ntpbox_int2ip() { echo "$(( ($1 >> 24) & 255 )).$(( ($1 >> 16) & 255 )).$(( ($1 >> 8) & 255 )).$(( $1 & 255 ))"; }
if ! [[ "$NETMASK" =~ ^[0-9]+$ ]] || (( NETMASK < 8 || NETMASK > 30 )); then NETMASK=24; fi
_ntpbox_mask=$(( (0xffffffff << (32 - NETMASK)) & 0xffffffff ))
NETADDR=$(_ntpbox_int2ip $(( $(_ntpbox_ip2int "$GATEWAY") & _ntpbox_mask )))
BROADCAST=$(_ntpbox_int2ip $(( $(_ntpbox_ip2int "$NETADDR") | (~_ntpbox_mask & 0xffffffff) )))
NETMASK_DOTTED=$(_ntpbox_int2ip ${_ntpbox_mask})
'''
    s = s.replace('trap "cleanup_lock" EXIT', calc + 'trap "cleanup_lock" EXIT', 1)
    s = s.replace('${GATEWAY%.*}.0/24', '${NETADDR}/${NETMASK}')
    s = s.replace('ip addr add ${GATEWAY}/24 broadcast ${GATEWAY%.*}.255 dev ${WIFI_IFACE}',
                  'ip addr add ${GATEWAY}/${NETMASK} broadcast ${BROADCAST} dev ${WIFI_IFACE}')
    s = s.replace('254},255.255.255.0,${DHCP_LEASE:-24h}',
                  '254},${NETMASK_DOTTED},${DHCP_LEASE:-24h}')

if s != orig:
    shutil.copy2(p, p + '.bak')
    open(p, 'w').write(s)
    print('patched')
else:
    print('no change')
