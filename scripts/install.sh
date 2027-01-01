#!/bin/bash
# OrangePi GPS NTP 服务器一键安装（Debian 系：供应商 Debian 11/12、Armbian）
# 用法：sudo bash scripts/install.sh [串口设备=/dev/ttyS5] [i2c总线号=3] [SSID=OrangePi-NTP] [PASSWORD=ntpbox12345]
set -e
REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"
SERIAL="${1:-/dev/ttyS5}"
I2C_BUS="${2:-3}"
SSID="${3:-OrangePi-NTP}"
PASS="${4:-ntpbox12345}"
GW="${5:-192.168.12.1}"

apt-get update -qq
apt-get install -y chrony gpsd gpsd-clients i2c-tools hostapd dnsmasq iw curl unzip

# create_ap
if [ ! -x /usr/bin/create_ap ]; then
  curl -sSL -o /tmp/create_ap.zip https://codeload.github.com/oblique/create_ap/zip/refs/heads/master
  rm -rf /tmp/create_ap-master && unzip -q -o /tmp/create_ap.zip -d /tmp
  rm -rf /opt/create_ap && cp -r /tmp/create_ap-master /opt/create_ap
  cp /opt/create_ap/create_ap /usr/bin/create_ap && chmod +x /usr/bin/create_ap
fi
python3 "$REPO_DIR/scripts/patch_create_ap.py"

# Web UI
mkdir -p /opt/ntpbox/static
cp "$REPO_DIR/webui.py" /opt/ntpbox/webui.py
cp "$REPO_DIR/static/index.html" /opt/ntpbox/static/index.html
cp "$REPO_DIR/services/ntpbox-web.service" /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now ntpbox-web.service

# gpsd
cp "$REPO_DIR/config/gpsd.default" /etc/default/gpsd
sed -i "s#/dev/ttyS5#${SERIAL}#" /etc/default/gpsd
systemctl unmask gpsd.socket gpsd.service 2>/dev/null || true
systemctl enable gpsd.socket gpsd.service
systemctl restart gpsd.socket gpsd.service || true

# chrony
if ! grep -q 'refclock PPS' /etc/chrony/chrony.conf; then
  cat "$REPO_DIR/config/chrony-gps-pps.conf" >> /etc/chrony/chrony.conf
fi
systemctl restart chrony || true

# WiFi AP
cp -n "$REPO_DIR/config/create_ap.conf" /etc/create_ap.conf 2>/dev/null || true
sed -i "s/^SSID=.*/SSID=${SSID}/; s/^PASSPHRASE=.*/PASSPHRASE=${PASS}/; s/^GATEWAY=.*/GATEWAY=${GW}/" /etc/create_ap.conf
cp "$REPO_DIR/services/create_ap.service" /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now create_ap.service

# RTC + SHT30（仅 OrangePi 供应商 Debian；Armbian 请用设备树 overlay 或调整后启用）
if [ -e "/dev/i2c-${I2C_BUS}" ]; then
  sed "s/i2c-3/i2c-${I2C_BUS}/g; s/3-0068/${I2C_BUS}-0068/; s/3-0044/${I2C_BUS}-0044/" \
    "$REPO_DIR/services/i2c-modules.service" > /etc/systemd/system/i2c-modules.service
  cp "$REPO_DIR/services/rtc1-sync.service" "$REPO_DIR/services/rtc1-sync.timer" /etc/systemd/system/
  systemctl daemon-reload
  systemctl enable --now i2c-modules.service
  systemctl enable --now rtc1-sync.timer
fi

echo "安装完成：Web http://<设备IP>/ ，热点 ${SSID} 网关 ${GW}"
