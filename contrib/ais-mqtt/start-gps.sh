#!/bin/bash

echo "🔍 Checking for GPS device..."

# ✅ Check if gpsd is already running on port 2947
if netstat -tulnp 2>/dev/null | grep -q ":2947"; then
    echo "✅ gpsd is already running. Skipping local startup."
    exit 0
fi

# Default GPS device
GPS_DEVICE="/dev/gps0"

# If /dev/gps0 doesn't exist, look in /dev/serial/by-id/
if [ ! -e "$GPS_DEVICE" ]; then
    echo "⚠️  /dev/gps0 not found. Searching in /dev/serial/by-id/..."

    # Find a Prolific USB-Serial device
    SERIAL_DEVICE=$(ls /dev/serial/by-id/usb-Prolific_Technology_Inc.* 2>/dev/null | head -n 1)

    if [ -n "$SERIAL_DEVICE" ]; then
        echo "✅ Found serial device: $SERIAL_DEVICE"
        GPS_DEVICE=$(readlink -f "$SERIAL_DEVICE")  # Resolve symlink
    else
        echo "❌ No GPS device found. Exiting."
        exit 1
    fi
fi

echo "📡 Starting gpsd on $GPS_DEVICE..."
gpsd -n -s 4800 -b "$GPS_DEVICE" &

## Start main application process
#exec "$@"

echo "GPS started - exiting"
