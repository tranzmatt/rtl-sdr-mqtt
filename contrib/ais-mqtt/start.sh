#!/bin/bash
# Container entry point: start gpsd (if wanted) and the AIS source, then
# run the MQTT bridge in the foreground.

AIS_DEVICE="${AIS_DEVICE:-rtlsdr}"
AIS_UDP_PORT="${AIS_UDP_PORT:-10110}"
export AIS_DEVICE AIS_UDP_PORT

if [ "${GPS_SOURCE:-none}" = "gpsd" ]; then
    /usr/local/bin/start-gps.sh
fi

case "$AIS_DEVICE" in
rtlsdr)
    # -u: forward NMEA over UDP to the bridge, -o 5: no screen output,
    # -c AB: both AIS channels, -n: NMEA output.  Extra options (gain,
    # ppm, device serial...) can be added with AIS_CATCHER_ARGS.
    echo "Starting AIS-catcher (RTL-SDR)"
    # shellcheck disable=SC2086
    AIS-catcher -u 127.0.0.1 "$AIS_UDP_PORT" -o 5 -c AB -n ${AIS_CATCHER_ARGS} &
    ;;
daisy)
    if [ -z "$DAISY_SERIAL_DEV" ]; then
        DAISY_SERIAL_DEV=$(ls /dev/serial/by-id/usb-Adrian_Studer_dAISy_AIS_Receiver* 2>/dev/null | head -n 1)
    fi
    if [ -z "$DAISY_SERIAL_DEV" ]; then
        echo "Error: no dAISy AIS receiver found" >&2
        exit 1
    fi
    echo "Using dAISy receiver $DAISY_SERIAL_DEV"
    export DAISY_SERIAL_DEV
    ;;
*)
    echo "Error: unknown AIS_DEVICE '$AIS_DEVICE' (use rtlsdr or daisy)" >&2
    exit 1
    ;;
esac

if [ "$AIS_DEVICE" = "daisy" ]; then
    exec python /app/ais_mqtt.py
fi

# rtlsdr: run the bridge next to AIS-catcher and exit when either one
# stops (e.g. no dongle), so the container restart policy can retry.
python /app/ais_mqtt.py &
trap 'kill $(jobs -p) 2>/dev/null' TERM INT
wait -n
status=$?
echo "AIS-catcher or the MQTT bridge exited (status $status), stopping" >&2
kill $(jobs -p) 2>/dev/null
wait
exit $(( status ? status : 1 ))
