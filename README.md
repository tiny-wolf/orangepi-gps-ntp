# OrangePi GPS NTP 授时服务器

OrangePi Zero 3（H618）上的 GPS+PPS 高精度 NTP 服务器，带 Web 管理界面和 WiFi 热点。

## 功能

- **GPS 授时**：ATGM336H GPS 模块（UART + PPS）→ gpsd → chrony，PPS 直接锁定，Stratum 1，微秒级精度
- **本地时间源**：DS3231 RTC（I2C 0x68，/dev/rtc1）+ SHT30 温湿度（0x44）+ INA226 电流监测（可选）
- **Web 管理面板**（Python 标准库，端口 80，手机友好，每 2 秒刷新、时钟每秒走字）：
  - 时间校准状态（大白话显示授时来源、偏差、走时速度；高级数据折叠）
  - GPS 定位（经纬度、海拔、卫星分组明细、PPS 状态）
  - WiFi 热点设置：SSID / 密码 / 信道 / 网关 IP / DHCP 起止 IP / 租期，保存后自动重启热点
  - 已连接设备列表（dnsmasq 租约 + hostapd_cli）
  - 时区：手动时区下拉（400+ 时区）或 **自动（根据 GPS 定位）**
  - 硬件传感器（SHT30 温湿度、DS3231 温度、CPU/GPU/VE/DDR 温度，中文标签）
  - 维护操作：同步 RTC、重启 gpsd / chrony / WiFi 热点
- **WiFi 热点**：create_ap（NAT 到 eth0），默认 2.4GHz 信道 1，SSID `OrangePi-NTP`
- **NTP 服务**：chrony 监听 UDP 123，`allow 192.168.50.0/24`（按需修改网段）

## 硬件接线（OrangePi Zero 3 26pin）

| 信号 | 排针 | 说明 |
|---|---|---|
| 3.3V | pin 1 | 模块 VCC |
| GND | pin 6 / 9 | 共地 |
| I2C SDA | pin 3 | TWI3-SDA (PH4) → i2c-3 |
| I2C SCL | pin 5 | TWI3-SCK (PH5) → i2c-3 |
| PPS | pin 7 | PC9 / GPIO-73（pps-gpio） |
| GPS TX | pin 10 | UART5_RX (PH3) → /dev/ttyS5 |
| GPS RX | pin 8 | UART5_TX (PH2) |

注意：
- OrangePi Zero 3 排针 I2C **没有上拉电阻**，必须在 SDA/SCL 到 3.3V 之间外接 4.7k~10k 上拉（树莓派自带 1.8k 所以不用）。
- 4.7k/10k 上拉接好后 i2c-3 上应出现 0x68（DS3231）、0x44（SHT30）、0x57（模块 EEPROM，可选）。
- 官方镜像（Debian 11/12、Ubuntu 5.4/6.1）需要 `/boot/orangepiEnv.txt` 开启 `overlays=ph-i2c3 ph-uart5` 和 `user_overlays=pps-gpio`（自制 pps-gpio.dtbo 用 PC9）。

## 文件结构

```
webui.py                       Web 管理后端（纯 Python 3 标准库）
static/index.html              前端单页（内联 CSS/JS）
config/create_ap.conf          create_ap 配置（SSID/密码/信道/网关/DHCP 范围）
config/gpsd.default            /etc/default/gpsd 模板
config/chrony-gps-pps.conf     /etc/chrony/chrony.conf 追加片段
services/ntpbox-web.service    Web 管理 systemd 服务
services/create_ap.service     WiFi 热点 systemd 服务（含 iw reg set CN）
services/i2c-modules.service   DS3231/SHT30 自动实例化（OrangePi 供应商 Debian）
services/rtc1-sync.service+    DS3231 每小时校准定时器
scripts/patch_create_ap.py     给 create_ap 增加自定义 DHCP 范围支持（DHCP_RANGE_START/END/LEASE）
scripts/install.sh             一键安装脚本（Debian 系）
```

## 安装步骤（Debian 系）

```bash
sudo apt-get update
sudo apt-get install -y chrony gpsd gpsd-clients i2c-tools hostapd dnsmasq iw curl
# 1) create_ap（oblique/create_ap v0.4.6）
sudo apt-get install -y wget unzip
curl -sSL -o /tmp/create_ap.zip https://codeload.github.com/oblique/create_ap/zip/refs/heads/master
sudo unzip -o /tmp/create_ap.zip -d /tmp && sudo cp -r /tmp/create_ap-master /opt/create_ap
sudo cp /opt/create_ap/create_ap /usr/bin/create_ap && sudo chmod +x /usr/bin/create_ap
# 2) 打补丁支持自定义 DHCP 范围
sudo python3 scripts/patch_create_ap.py
# 3) 拷贝本仓库文件（或直接运行 scripts/install.sh）
```

## 关键配置

`/etc/chrony/chrony.conf` 追加：

```
refclock SHM 0 offset 0.5 delay 0.2 refid NMEA noselect
refclock PPS /dev/pps0 refid PPS prefer
allow 192.168.50.0/24
```

说明：
- chrony 4.0（Debian 11）实测 `lock NMEA` 不生效，去掉 lock 由 NTP 池兜底整秒 + PPS 精调即可（`#* PPS` 选中，Stratum 1）。
- `gpsd`：`DEVICES="/dev/ttyS5 /dev/pps0"`，`GPSD_OPTIONS="-n"`，`USBAUTO="false"`。
- 串口设备名随系统/内核变化：OrangePi 供应商 Debian 是 `/dev/ttyS5`；Armbian 请用 `ls /dev/ttyS*` 或 `dmesg | grep tty` 确认后修改。
- `i2cdetect` 在 `/usr/sbin`，非登录 shell 的 PATH 可能没有。

## 已知限制

- **5GHz 热点不可用**：OrangePi Zero 3 的 Unisoc UWE5622 (AW859A) 驱动/固件实测 5GHz AP 能 `AP-ENABLED`（channel 149）但手机和电脑都搜不到 SSID；2.4GHz 正常。界面仅提供 2.4GHz。
- **驱动假死**：反复切换频段/重启 create_ap 后可能出现 hostapd `AP-ENABLED` 但无信标，`modprobe -r sprdwl_ng && modprobe sprdwl_ng` 有时无效，需重启板子。
- **客户端信号强度**：该驱动 `iw station dump` 为空、hostapd `signal=0`，页面显示 `--`。
- **SHT30 温度 quirk**：部分内核下单次测量命令返回 temp=-45°C（湿度正常）。
- GPS 室内信号弱时会掉定位，chrony 自动退回互联网 NTP 兜底（页面有明确提示），定位恢复后自动切回 PPS。

## License

个人项目，随意使用。

## Armbian (Debian 13, 主线内核 7.x) 部署要点（2027-01-01 实测）

- 设备名变化：eth0 → `end0`（create_ap.conf 的 INTERNET_IFACE 要改）；UART5 变成 `/dev/ttyS1`（不是 ttyS5）；i2c3 变成 `/dev/i2c-1`（i2c-0 是 PMIC，i2c-2 是 HDMI）。
- `/boot/armbianEnv.txt` 添加：
  ```
  overlays=i2c3-ph uart5
  user_overlays=pps-gpio
  ```
- **PPS 引脚必须改到排针 pin 19（PH7 / gpio-231）**：Armbian 主线内核里 PC9（原 pin 7）被 AXP313 电源芯片中断占用，会报 `Flags mismatch irq 75` 冲突。自定义 overlay `config/pps-gpio-armbian.dts`（gpios = <&pio 7 7 0>）编译到 `/boot/overlay-user/pps-gpio.dtbo`：
  ```bash
  dtc -@ -I dts -O dtb -o /boot/overlay-user/pps-gpio.dtbo pps-gpio-armbian.dts
  ```
- 依赖：`apt install chrony gpsd i2c-tools hostapd dnsmasq iw curl unzip iptables util-linux-extra`（Debian 13 默认没有 iptables 和 hwclock）。apt 源改 aliyun 镜像更快。
- create_ap 需额外打补丁：新版 iw 输出 `2412.0 MHz [1]`（带 .0），`patch_create_ap.py` 已包含此兼容补丁。
- webui.py 的 `phy_channels()` 同样兼容小数 MHz。
- DS3231/SHT30 用 `services/i2c-modules.service`（i2c-1 上 1-0068 / 1-0044）；DS3231 为 `/dev/rtc1`；gpsd 的 pps-ldisc 会额外生成 `/dev/pps1 (serial_82501)`，忽略即可，PPS 用 `/dev/pps0 (pps@0.-1)`。
- 重启后 `/dev/pps0` 必须存在（否则 chrony 4.6 会 Fatal error 退出）。

## gpsd 3.25 与 u-blox 兼容模块的坑（2027-01-01 实测）

Armbian 的 gpsd 3.25 启动后会探测并把 ATGM336H（u-blox 协议兼容）切换成 UBX 二进制输出（只发 NAV-SOL/DOP 等，停发 NMEA GGA/GSV/GSA），导致 gpsd 能定位但 SKY 卫星列表为空（页面显示 0 颗卫星）。
解决：
1. gpsd 加 `-p`（passive，不自动改配接收机）：`GPSD_OPTIONS="-n -p"`
2. 恢复模块 NMEA 输出（UBX-CFG-MSG 把 F0 00/01/02/03/04/05/07/0A 各端口 rate 设为 1，UBX NAV msgs 设 0）；断电重启模块也可恢复默认 NMEA
3. gpsd 的 SKY 快照会交替出现空列表，webui 取卫星数最多的那份

## 登录与账户（2027-01-01 增加）

- Web 面板需要登录：默认用户名/密码 **admin / admin**（首次启动自动生成 `/opt/ntpbox/auth.json`，PBKDF2-SHA256 加盐存储；会话 Cookie `ntpbox_auth` 由 `/opt/ntpbox/secret.key` HMAC 签名，30 天有效）。
- 登录页可勾选「记住密码」（存入浏览器 localStorage，下次自动登录）。
- 页面「维护操作」卡片可「修改登录账户/密码」（需当前密码）；修改后旧会话全部失效，需重新登录。
- 所有 `/api/*`（除登录/登出/me）未登录返回 401。
