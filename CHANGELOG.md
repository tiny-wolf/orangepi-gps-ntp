# 更新日志

## v1.1.0 — 2027-01-02

### Bug 修复

- **关机一晚后系统时间错误 / 硬件时钟变成 1970**
  - `i2c-modules.service` 不再写死 I2C 总线号：内核/设备树变化后排针 I2C 的总线号会漂移（HDMI DDC 会占用 i2c 编号，i2c-1 ↔ i2c-2），改为 `scripts/i2c-init.sh` 自动探测 DS3231(0x68)/SHT30(0x44) 所在总线并实例化
  - 新增 udev 规则 `config/60-rtc-ds3231.rules`：`/dev/rtc` 默认指向 DS3231（rtc1），`hwclock` / `timedatectl` / chrony `rtcsync` 均使用带电池的硬件时钟
- **有 GPS 信号但时间不同步（一直用其他时间源）**
  - PPS refclock 增加 `lock NMEA`：系统未同步时 chrony 会丢弃所有 PPS 脉冲（reach 恒为 0），必须锁定到 NMEA 源后才可用
  - `makestep 1 3` → `makestep 10 -1`：任意时刻对 >10 秒的偏差直接步进（原配置仅在启动期前 3 次有效）
  - 新增 `gps-time-sync.timer`（每分钟，开机 45 秒后启动）：系统时钟与 GPS 偏差 >5 秒时直接步进并写入 DS3231。chrony 对 refclock 样本有 age 限制（≤32 秒），时钟错得离谱时无法自愈
  - 校准 NMEA SHM 偏移 `offset 0.5 → 0.212`：原参数下 NMEA 偏差约 -300ms，校准后 <1ms（避免与 PPS 冲突）
  - chrony `allow` 网段改为随热点网关自动同步（原先固定 `192.168.50.0/24`，与热点网段不一致，热点客户端无法查询本机 NTP）
  - 时间源配置迁移到 `/etc/chrony/conf.d/ntpbox-refclocks.conf`，由 Web 面板统一管理
- **Web 保存热点失败会丢热点**：保存失败自动回滚原配置并重启；`systemctl restart create_ap` 超时 3s → 15s

### 新功能

- **Web 面板「优先时间源」**（时间校准 → 优先时间源）：
  - `自动`（默认）：所有时间源参与，按精度自动选最准的——GPS PPS（微秒级，prefer 作平局优先）> GPS NMEA（约 0.1 秒）> 网络 NTP（毫秒级）；PPS 失效自动回退，恢复后自动切回
  - `GPS PPS` / `GPS NMEA` / `网络 NTP`：强制只用选中的时间源
- **AP 自定义 DHCP 网段**：热点设置新增子网掩码（/16~/24），网关 IP + 掩码 + DHCP 起止 IP 自由组合；`patch_create_ap.py` 新增 `NETMASK` 补丁（create_ap 中写死的 `/24`、`255.255.255.0`、广播地址全部改为按掩码计算），chrony `allow` 与 NAT 规则自动跟随
- 页面标题下方显示版本号（`/api/status` 增加 `version` 字段）

### 其它

- `scripts/install.sh` 同步上述变更（i2c 自动探测、gps-time-sync 定时器、udev 规则、chrony conf.d 结构）
