# OrangePi GPS NTP 时间服务器

基于 OrangePi Zero 3（Allwinner H618）的 GPS 授时 NTP 服务器方案。通过 ATGM336H GNSS 模块的串口 NMEA 报文与 1PPS 秒脉冲，经 `gpsd` 接入 `chrony`，以 PPS 硬件时钟源锁定本机时间（Stratum 1，微秒级精度），并通过标准 NTP 协议向局域网提供时间服务。配套 Web 管理面板与 WiFi 热点（create_ap），支持浏览器完成全部配置与状态监控。

**当前版本：v1.1.0**（更新记录见 [CHANGELOG.md](CHANGELOG.md)）

## 功能特性

- **GPS 高精度授时**：ATGM336H（UART + PPS）→ gpsd → chrony，`refclock PPS` 直接锁定，Stratum 1，实测系统时间误差约 ±2~3 µs
- **NTP 服务端**：chrony 监听 UDP 123，按网段授权（默认 `allow 192.168.12.0/24`，与热点网关自动同步），保留互联网 NTP 作为 GPS 未锁定时的备用时间源
- **本地时间源**：DS3231 RTC（I²C 0x68，`/dev/rtc1`，每小时与系统时钟同步）与 SHT30 温湿度传感器（0x44），可选 INA226 电源监测（0x40/0x41）
- **Web 管理面板**（Python 标准库实现，无第三方依赖，监听 80 端口）：
  - 登录认证（默认 `admin / admin`），支持"记住密码"、退出登录、在线修改用户名与密码
  - 时间校准状态（GPS PPS 锁定状态、时间偏差、频率偏差、原始时间源列表）
  - GPS 定位（经纬度、海拔、速度、定位时间、卫星分组明细、PPS 状态、中文位置描述）
  - 时间源优先级（优先时间源下拉切换：自动 / GPS PPS / GPS NMEA / 网络 NTP；切换后自动重启校准服务）
  - WiFi 热点设置（SSID / 密码 / 频段 2.4G·5G / 信道 / 网关 IP / 子网掩码 / DHCP 范围 / 租期），已连接设备列表
  - 时区设置（手动选择或"自动（根据 GPS 定位）"）
  - 硬件监控（SHT30 温湿度、DS3231 温度、CPU/GPU/VE/DDR 温度）
  - 维护操作（系统时间写入 RTC、重启 gpsd / chrony / WiFi 热点）
  - 整页 1 秒自动刷新，页面时钟按毫秒级服务端时间戳对齐
- **WiFi 热点**：基于 create_ap（NAT 至有线口），2.4GHz 与 5GHz 可切换（单射频同一时间仅一个频段；5GHz 使用非 DFS 信道 149~165）
- **自动化**：systemd 服务托管（Web 面板、WiFi 热点、gpsd、chrony、I²C 设备实例化、RTC 定时同步），开机自启

## 界面截图

| 登录页 | 管理面板（桌面） |
|---|---|
| ![登录页](docs/screenshot-login.png) | ![管理面板](docs/screenshot-dashboard.png) |

移动端：![移动端](docs/screenshot-mobile.png)

## 系统架构

```
ATGM336H ──UART──> gpsd ──SHM(NMEA)──┐
    └──────PPS───> /dev/pps0 ────────┼──> chrony (Stratum 1) ──UDP 123──> 局域网 NTP 客户端
                                      │         │
                                      │         └─> hwclock ─> DS3231 (rtc1)
                                      └─> Web 面板 (/api/status, gpsd JSON)

Web 面板 ── systemd / create_ap / dnsmasq ── WiFi 热点 (wlan0, NAT via end0)
```

## 硬件与接线（OrangePi Zero 3）

| 信号 | 26pin 排针 | 说明 |
|---|---|---|
| 3.3V | pin 1 | 模块 VCC |
| GND | pin 6 / 9 | 公共地 |
| I²C SDA | pin 3 | TWI3-SDA（PH4）→ i2c3 |
| I²C SCL | pin 5 | TWI3-SCK（PH5）→ i2c3 |
| GPS TX → 板 RX | pin 10 | UART5_RX（PH3）→ ttyS（OrangePi 供应商 Debian 为 ttyS5，Armbian 为 ttyS1） |
| 板 TX → GPS RX | pin 8 | UART5_TX（PH2） |
| PPS | **pin 19**（PH7） | Armbian 主线内核下使用 PH7；PC9（pin 7）被 AXP313 电源管理中断占用 |
| I²C 上拉 | SDA/SCL 至 3.3V 各 4.7k~10k | OrangePi Zero 3 排针 I²C 无板载上拉，需外接 |

I²C 总线地址：DS3231 `0x68`（模块 EEPROM 0x57，可选）、SHT30 `0x44`（或 0x45）、INA226 `0x40/0x41`（避免 0x44/0x45 与 SHT30 冲突）。

## 部署

### 一键安装（Debian 系）

```bash
git clone https://github.com/tiny-wolf/orangepi-gps-ntp.git
cd orangepi-gps-ntp
sudo bash scripts/install.sh [串口设备=/dev/ttyS1] [i2c总线号=1] [SSID=OrangePi-NTP] [PASSWORD=ntpbox12345] [网关=192.168.12.1]
```

### Armbian（Debian 13，主线内核 7.x）实测要点

1. `/boot/armbianEnv.txt` 添加：
   ```
   overlays=i2c3-ph uart5
   user_overlays=pps-gpio
   ```
2. 自定义 PPS overlay（`config/pps-gpio-armbian.dts`，`gpios = <&pio 7 7 0>` 即 PH7/pin 19）：
   ```bash
   dtc -@ -I dts -O dtb -o /boot/overlay-user/pps-gpio.dtbo config/pps-gpio-armbian.dts
   ```
3. 依赖安装：`apt install chrony gpsd i2c-tools hostapd dnsmasq iw curl unzip iptables util-linux-extra`
4. 设备名对应：`end0`（原 eth0）、`/dev/ttyS1`（UART5）、`/dev/i2c-1`（i2c3）、`/dev/rtc1`（DS3231）、`/dev/pps0`（pps-gpio）
5. `create_ap` 需应用 `scripts/patch_create_ap.py` 补丁（自定义 DHCP 范围 + 新版 iw 小数 MHz 输出兼容）
6. `gpsd` 使用 `GPSD_OPTIONS="-n -p"`：`-p`（passive）阻止 gpsd 3.25 自动将 u-blox 兼容模块切换为 UBX 二进制输出（否则 SKY 卫星信息丢失）

### 关键配置

`/etc/chrony/conf.d/ntpbox-refclocks.conf`（Web 面板「优先时间源」管理，默认「自动」模式）：

```
refclock SHM 0 offset 0.212 delay 0.2 refid NMEA
refclock PPS /dev/pps0 refid PPS prefer lock NMEA
```

`/etc/chrony/chrony.conf` 还需：`allow 192.168.12.0/24`（与热点网段一致，Web 面板改网关时自动同步）并把 `makestep 1 3` 改为 `makestep 10 -1`。

- **优先时间源**（Web 面板可切换）：
  - `auto`（默认）：所有来源都参与，**按精度自动选最准的**——GPS PPS 秒脉冲（微秒级，`prefer` 作平局优先）> GPS NMEA（约 0.1 秒）> 网络 NTP（毫秒级）；PPS 失效自动回退下一级，恢复后自动切回
  - `pps`：强制 PPS（NMEA 加 `noselect`），微秒级；PPS 失效时回退网络 NTP
  - `nmea`：强制 NMEA（PPS 改 `noselect`），精度约 ±0.1 秒（`offset 0.212` 为实测校准值，使 NMEA 偏差≈0，原 0.5 时约 -300ms）
  - `network`：两个 refclock 均 `noselect`，只用网络 NTP（需联网）
  - 切换时会重写该文件并重启 chronyd（约 1 分钟内重新锁定）
- `lock NMEA`：PPS 脉冲在系统尚未同步时会被 chrony 丢弃（reach 永远为 0），必须 `lock` 到 NMEA 源才可用
- `allow` 需与热点网段一致（Web 面板修改网关 IP 时会自动同步，支持 /16~/24 网段）
- `makestep 10 -1`：允许任何时刻对 >10s 的偏差直接步进（默认仅启动期前 3 次）
- `gps-time-sync.timer`（每分钟）：用 gpsd 的 GPS 时间兜底，偏差 >5s 时直接步进系统时钟并写入 DS3231（chrony 对 refclock 样本有 age 限制，时钟错得离谱时无法自愈）
- I2C 总线号自动探测（`ntpbox-i2c-init.sh`）：内核/设备树变化后排针 I2C 的总线号会漂移（如 i2c-1↔i2c-2，HDMI DDC 也会占用 i2c 编号），写死总线号会导致 DS3231 失效
- udev 规则 `60-rtc-ds3231.rules`：让 `/dev/rtc` 默认指向 DS3231（rtc1），`hwclock`/`timedatectl`/chrony `rtcsync` 均使用带电池的硬件时钟

`/etc/default/gpsd`：

```
START_DAEMON="true"
USBAUTO="false"
DEVICES="/dev/ttyS1 /dev/pps0"
GPSD_OPTIONS="-n -p"
```

## Web 管理面板

- 地址：`http://<设备IP>/`（连入热点后为 `http://192.168.12.1/`）
- 默认账户：`admin / admin`（首次运行自动生成 `/opt/ntpbox/auth.json`，PBKDF2-SHA256 加盐存储；会话 cookie 由 `/opt/ntpbox/secret.key` 签名，30 天有效）
- 登录页可勾选"记住密码"（保存于浏览器 localStorage，下次自动登录）
- "维护操作"卡片可修改登录账户/密码（需验证当前密码，修改后所有旧会话失效）
- 时区支持手动选择或"自动（根据 GPS 定位）"，自动模式下定位跨时区时自动更新
- 热点设置保存后自动重启 create_ap，网关 IP 变更后管理地址随之变更
- 热点网段可自定义：网关 IP + 子网掩码（/16~/24）+ DHCP 起止 IP 自由组合，chrony `allow` 与 NAT 规则自动跟随；保存失败会自动回滚原配置（不会丢热点）
- 「时间校准 → 优先时间源」可在 自动 / GPS PPS / GPS NMEA / 网络 NTP 之间切换
- 所有 `/api/*` 接口（除登录/登出/me）未认证返回 401

## 时间精度实测

| 项目 | 实测值 |
|---|---|
| 系统时钟相对 GPS PPS | ±2~3 µs（PPS 样本误差 ±2.0 µs，Residual freq ≈ 0.000 ppm，Skew ≈ 0.044 ppm） |
| 与国内互联网 NTP 对比（chronyd -Q） | ntp.aliyun.com +3.2 ms / ntp.tencent.com +0.9 ms |
| 服务端属性 | Reference PPS，Stratum 1，Root dispersion ≈ 25~33 µs |
| 页面时钟同步 | 服务端毫秒级时间戳 + 响应到达时刻对齐，局域网内误差约数毫秒 |

## 已知限制与注意事项

- WiFi 芯片为 Unisoc UWE5622（AW859A）：主线内核（Armbian）下 2.4G/5G 热点均可用；OrangePi 供应商 Debian 11 镜像实测 5GHz AP 无信标（驱动限制）。
- 频繁切换热点频段/重启 create_ap 可能导致驱动异常（hostapd 显示 AP-ENABLED 但无信号），可重启设备恢复。
- 该驱动不支持 `iw station dump` 且 hostapd 不统计信号强度，客户端列表通过 dnsmasq 租约 + hostapd_cli 合并获取，信号强度列显示 `--`。
- 部分内核版本下 SHT30 单次测量温度返回 -45°C（湿度正常）。
- GPS 室内信号较弱时可能掉锁，chrony 自动回退至互联网 NTP（页面会给出提示），锁定恢复后自动切回 PPS。
- 硬件时钟 DS3231 按惯例保存 UTC 时间，不受时区设置影响。
- 5GHz 热点受地区法规限制（CN 仅非 DFS 信道 149/153/157/161/165 可用）。

## 目录结构

```
webui.py                       Web 后端（Python 3 标准库）
static/index.html              前端单页（内联 CSS/JS）
config/create_ap.conf          create_ap 配置模板
config/gpsd.default            /etc/default/gpsd 模板
config/chrony-gps-pps.conf     chrony GPS/PPS 配置片段
config/pps-gpio-armbian.dts    Armbian 自定义 PPS overlay 源码（PH7）
services/                      systemd 服务单元（Web / create_ap / i2c-modules / rtc1-sync）
scripts/patch_create_ap.py     create_ap 补丁（DHCP 范围 + iw 格式兼容）
scripts/install.sh             安装脚本
docs/                          README 截图
```

## License

个人项目，可自由使用与修改。

## 可靠性加固（建议清单）

已配置：
- `/etc/chrony/sources.d/domestic.sources` 增加国内 NTP 源（ntp.aliyun.com / ntp.tencent.com / cn.pool.ntp.org），GPS 失锁时回退质量更好（实测回退至腾讯 NTP，延迟 <50ms）
- gpsd / chrony 服务 `Restart=always`（drop-in），进程异常自动拉起
- 开机先从 DS3231（`/dev/rtc1`）恢复系统时间（`ds3231-load-time.service`，在 chrony 之前执行），断电重启后时间不跳变
- `rtc1-sync.timer` 每小时把系统时间写入 DS3231；chrony `rtcsync` 同步内部 RTC

建议加强：
1. **天线位置（最关键）**：当前室内信号边缘，实测会周期性地掉锁（掉锁后 PPS 停跳、chrony 自动回退互联网 NTP）。换**有源天线**并放到窗外/阳台/屋顶，目标长期 ≥ 6~8 颗星参与定位、PPS 不断流。
2. **供电**：稳定 5V/2A 以上电源 + 短粗线，最好加 UPS / 移动电源供电，避免掉电重启。
3. **DS3231 电池**：确认模块上已装 CR2032（掉电时维持 RTC 走时）。
4. **存储**：使用品牌 SD 卡，定期 `dd` 备份镜像；可考虑 overlayfs 只读根分区减少 SD 写入。
5. **驱动假死兜底**：WiFi 驱动偶发假死（AP-ENABLED 但无信号）只能重启恢复，可加每周定时 `reboot`（如周日 04:00）。
6. **客户端冗余**：客户端 NTP 列表同时填 `192.168.50.182` 与一个公共 NTP，避免单点。
7. **监控**：页面/chorny tracking 定期查看；可加 PPS 断流告警（停跳超过 N 秒时通知）。

## Web 终端（xterm.js + WebSocket PTY）

- 登录页可**选择「登录 Web 管理」或「登录终端」**（同一套账户密码）；登录后也可在顶部「状态监控 / 终端」标签间切换
- 终端为完整 PTY 交互终端（xterm.js 前端 + 后端 `/ws/term` WebSocket），支持 top/htop/vim/nano、方向键、Tab 补全、Ctrl 组合键、窗口自适应（resize）
- WebSocket 握手复用登录 Cookie 认证，未登录返回 401
- 前端资源（xterm.js 5.5.0 + addon-fit）随项目打包于 `static/vendor/`，离线可用

## OLED 显示屏（SSD1306 128×64，I²C）

- 接线：与传感器共用 I²C（pin 3 SDA / pin 5 SCL），VCC → pin 1（3.3V），GND → pin 6；地址 0x3C 或 0x3D 自动识别
- 依赖：`apt install python3-smbus`
- 服务：`oled-display.service`（`oled.py`，1 秒刷新；未检测到屏幕时自动重试等待接入）
- 显示布局：
  ```
  15:30:45        ← 本地时间（2 倍字号）
  2027-01-01 FRI  ← 日期/星期
  GPS FIX 09SAT   PPS OK
  NTP PPS LOCK S1 ← 参考源与 Stratum（回退时显示 NTP NET FALLBACK Sx）
  IP 192.168.50.182
  AP 5G OrangePi-NTP
  T17.3C H35% CPU33C
  ```

## WiFi 定时重启

- `wifi-restart.timer` + `wifi-restart.service`：每天 04:30 执行 `systemctl restart create_ap`
- Web 面板「WiFi 热点 → WiFi 定时重启」可直接设置每日重启时间（HH:MM）、启用/关闭，并显示下次重启时间（写入 `/etc/systemd/system/wifi-restart.timer` 并热重载）
- 也可手工编辑该 timer 文件的 `OnCalendar=` 后 `systemctl daemon-reload`；查看：`systemctl list-timers wifi-restart.timer`

## 硬件看门狗

默认已启用 SoC 内置看门狗（Allwinner sunxi-wdt，`/dev/watchdog0`，固定超时 16 秒，不支持改更长）：
- `/etc/systemd/system.conf.d/10-watchdog.conf`：
  ```
  [Manager]
  RuntimeWatchdogSec=16s
  ShutdownWatchdogSec=16s
  ```
- `systemctl daemon-reexec` 或重启后生效；`wdctl` 查看状态（state=active，Timeleft 递减）
- 工作方式：systemd 每 8 秒喂狗一次；系统挂死/内核卡死超过 16 秒，SoC 硬件复位整板
- 调试期间可用 `RuntimeWatchdogSec=0` 关闭

如需独立于 SoC 的外部看门狗（SoC 假死/电源异常也能复位）：
- 方案 A：专用看门狗芯片（如 TPS3813、MAX6301、STM706、TPL5010），OrangePi 一个 GPIO 周期性输出脉冲接 WDI，WDO/RST 接板子 RESET 焊盘（或经 MOSFET 切断/重启 5V 供电）
- 方案 B：外接小 MCU（ESP32/CH32 等），通过 UART 心跳或 GPIO 心跳判断主机状态，超时驱动继电器重启主机供电
- 方案 C：外置 USB/网络看门狗继电器模块

## 网络 NTP 源选择与测速

Web 面板「网络 NTP 源」卡片内置 23 个常用公共 NTP 服务器（中国大陆 / 全球 Anycast / 亚太 / 欧美池，含阿里、腾讯、国家授时中心、上交大、Cloudflare、Google、Apple、Microsoft、NTP Pool 及各地区池）：
- 打开页面自动测量各服务器延迟（UDP 123 并发查询，返回 RTT 与时间偏差），**默认自动选择延迟最低的服务器**并写入 `/etc/chrony/sources.d/network.sources`（`chronyc reload sources` 热生效）
- 点击任一服务器会测量其延迟并勾选；勾选多个后点「应用手动选择」切换为手动模式（支持多选）
- 支持「重新测速全部」；测速结果缓存在 `/opt/ntpbox/ntp_sources.json`
- 网络源仅作为备用时间源：GPS PPS 锁定期间 chrony 仍以 PPS 为准（`refclock PPS prefer`）
- 实测（2027-01-01）：阿里云 25~34 ms、NTP Pool 32 ms、腾讯 34 ms 为最低延迟；Google/Microsoft/国家授时中心等因网络原因不可达
