#!/bin/bash
# OrangePi GPS NTP 服务器一键安装（Debian 系：供应商 Debian 11/12、Armbian）
# 用法：sudo bash scripts/install.sh [串口设备=/dev/ttyS5] [SSID=OrangePi-NTP] [PASSWORD=ntpbox12345] [网关=192.168.12.1]
# 注：旧版第 2 个参数（i2c 总线号）已弃用，I2C 总线自动探测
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

# chrony：refclock 段落由 /etc/chrony/conf.d/ntpbox-refclocks.conf 管理（Web 面板可切换优先时间源）
sed -i '/^refclock /d' /etc/chrony/chrony.conf
mkdir -p /etc/chrony/conf.d
cp "$REPO_DIR/config/chrony-gps-pps.conf" /etc/chrony/conf.d/ntpbox-refclocks.conf
sed -i '/^allow /d' /etc/chrony/chrony.conf
echo "allow ${GW%.*}.0/24" >> /etc/chrony/chrony.conf
# 离线/GPS 授时场景：时钟偏差超过阈值时允许随时步进（默认仅启动期前 3 次）
sed -i 's/^makestep 1 3$/makestep 10 -1/' /etc/chrony/chrony.conf
systemctl restart chrony || true

# GPS 时间兜底：RTC 失效/系统时钟错得离谱时 chrony 会拒收 refclock 样本，由该定时任务步进时钟
install -m 755 "$REPO_DIR/scripts/gps-time-sync.py" /usr/local/sbin/ntpbox-gps-time-sync.py
cp "$REPO_DIR/services/gps-time-sync.service" "$REPO_DIR/services/gps-time-sync.timer" /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now gps-time-sync.timer

# WiFi AP
cp -n "$REPO_DIR/config/create_ap.conf" /etc/create_ap.conf 2>/dev/null || true
sed -i "s/^SSID=.*/SSID=${SSID}/; s/^PASSPHRASE=.*/PASSPHRASE=${PASS}/; s/^GATEWAY=.*/GATEWAY=${GW}/" /etc/create_ap.conf
cp "$REPO_DIR/services/create_ap.service" /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now create_ap.service

# RTC + SHT30（I2C 总线号自动探测，兼容内核升级后总线编号漂移/HDMI 占用）
install -m 755 "$REPO_DIR/scripts/i2c-init.sh" /usr/local/sbin/ntpbox-i2c-init.sh
cp "$REPO_DIR/services/i2c-modules.service" /etc/systemd/system/
cp "$REPO_DIR/services/ds3231-load-time.service" /etc/systemd/system/
cp "$REPO_DIR/services/rtc1-sync.service" "$REPO_DIR/services/rtc1-sync.timer" /etc/systemd/system/
cp "$REPO_DIR/config/60-rtc-ds3231.rules" /etc/udev/rules.d/
udevadm control --reload && udevadm trigger --subsystem-match=rtc || true
systemctl daemon-reload
systemctl enable i2c-modules.service ds3231-load-time.service rtc1-sync.timer
systemctl start i2c-modules.service || true

echo "安装完成：Web http://<设备IP>/ ，热点 ${SSID} 网关 ${GW}"
