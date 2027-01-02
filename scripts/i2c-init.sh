#!/bin/sh
# 自动探测 DS3231(0x68) / SHT30(0x44) 所在的 I2C 总线并实例化内核驱动。
# 不同内核版本下排针 I2C(TWI3) 的总线号会漂移（如 i2c-1 -> i2c-2，HDMI DDC 会占用 i2c-1），
# 因此不能写死总线号，按设备探测。
modprobe i2c-dev 2>/dev/null
modprobe rtc-ds1307 2>/dev/null
modprobe sht3x 2>/dev/null

for d in /sys/class/i2c-dev/i2c-*; do
    [ -d "$d" ] || continue
    n=${d##*/i2c-}
    of=$(readlink -f "$d/device/of_node" 2>/dev/null)
    case "$of" in
        *hdmi*) continue ;;
    esac
    if [ ! -e "/sys/bus/i2c/devices/$n-0068" ] && \
       i2cdetect -y -r "$n" 0x68 0x68 2>/dev/null | grep -qE '^60:.* 68'; then
        echo ds3231 0x68 > "/sys/bus/i2c/devices/i2c-$n/new_device"
        echo "ds3231 instantiated on i2c-$n"
    fi
    if [ ! -e "/sys/bus/i2c/devices/$n-0044" ] && \
       i2cdetect -y -r "$n" 0x44 0x44 2>/dev/null | grep -qE '^40:.* 44'; then
        echo sht3x 0x44 > "/sys/bus/i2c/devices/i2c-$n/new_device"
        echo "sht3x instantiated on i2c-$n"
    fi
done
