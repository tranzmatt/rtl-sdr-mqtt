# AIS to MQTT bridge

Publishes decoded AIS (ship position and identity) messages to an MQTT
broker as JSON, alongside the ADS-B output of `rtl_adsb -M`. It uses the
same MQTT environment variables as `rtl_adsb`.

Adapted from the balena-rpi5-ais project.

## How it works

```
RTL-SDR dongle -> AIS-catcher --NMEA over UDP--> ais_mqtt.py --JSON--> MQTT broker
dAISy receiver ---------------NMEA over serial-->
```

`ais_mqtt.py` does not demodulate radio itself. It reads NMEA `!AIVDM`
sentences from one of two sources, chosen with `AIS_DEVICE`:

- `rtlsdr` (default): [AIS-catcher](https://github.com/jvde-github/AIS-catcher)
  decodes an RTL-SDR dongle and forwards NMEA over UDP. Any decoder that
  sends NMEA over UDP works, for example `rtl_ais -h 127.0.0.1 -P 10110`.
- `daisy`: a dAISy hardware AIS receiver on a USB serial port.

Messages split over several sentences, such as type 5 voyage data, are
reassembled before decoding.

## Message format

One MQTT message per AIS message, on topic `ais/ais_reports` by default:

```json
{
  "device": "raspberrypi-DCA632ABCDEF",
  "detection_time": "2026-12-11T15:05:00.471698Z",
  "gps": {"lat": 38.9, "lon": -77.0, "alt": null},
  "data": {"msg_type": 1, "mmsi": 366053209, "status": "RestrictedManoeuverability",
           "lat": 37.802118, "lon": -122.341618, "speed": 0.0, "...": "..."}
}
```

- `device`: `DEVICE_NAME`, else the balena device name, else
  `<hostname>-<MAC address>`.
- `gps`: the receiver's own position (see `GPS_SOURCE`); `null`s when
  unknown.
- `data`: every field pyais decodes for that message type.

## Running with Docker

```sh
docker build -t ais-mqtt contrib/ais-mqtt

docker run -d --name ais-mqtt --restart unless-stopped \
    --device /dev/bus/usb \
    -e MQTT_HOST=broker.example.com -e MQTT_USER=ais -e MQTT_PASSWORD=secret \
    ais-mqtt
```

For a dAISy receiver, pass its serial device and set `AIS_DEVICE=daisy`:

```sh
docker run -d --name ais-mqtt --restart unless-stopped \
    --device /dev/ttyACM0 -e AIS_DEVICE=daisy -e DAISY_SERIAL_DEV=/dev/ttyACM0 \
    -e MQTT_HOST=broker.example.com ais-mqtt
```

Without `DAISY_SERIAL_DEV`, the container looks for
`/dev/serial/by-id/usb-Adrian_Studer_dAISy_AIS_Receiver*`, which needs
`-v /dev/serial:/dev/serial:ro` or `--privileged`.

In `rtlsdr` mode the container exits if AIS-catcher stops (for example
when no dongle is found), so `--restart` retries it.

An RTL-SDR dongle can only be used by one program at a time, so use a
second dongle if `rtl_adsb` is running on the same machine.

## Running without Docker

```sh
python3 -m venv venv
venv/bin/pip install -r contrib/ais-mqtt/requirements.txt

AIS-catcher -u 127.0.0.1 10110 -o 5 -c AB -n &
MQTT_HOST=broker.example.com venv/bin/python contrib/ais-mqtt/ais_mqtt.py
```

## Configuration

All settings are environment variables.

### MQTT

| Variable        | Default           | Meaning |
|-----------------|-------------------|---------|
| `MQTT_HOST`     | `localhost`       | broker host (`MQTT_BROKER` also accepted) |
| `MQTT_PORT`     | `1883`            | broker port |
| `MQTT_USER`     | none              | username |
| `MQTT_PASSWORD` | none              | password (optional) |
| `MQTT_TOPIC`    | `ais/ais_reports` | topic to publish to |
| `MQTT_QOS`      | `0`               | QoS level (0, 1 or 2) |
| `MQTT_TLS`      | off               | `1` to connect with TLS |
| `MQTT_CA_CERT`  | off               | `1` to verify the broker's TLS certificate |
| `MQTT_CA_FILE`  | system CAs        | CA certificate file used for verification |

Without `MQTT_CA_CERT=1`, a TLS connection is encrypted but the broker's
certificate is not checked, and a warning is logged. This matches
`rtl_adsb`.

The bridge connects in the background and reconnects automatically.
Messages that arrive while the broker is unreachable are logged and
dropped.

Older balena-rpi5-ais settings still work: `MQTT_USE_CA_CERT=1` turns on
verification, and `MQTT_CA_CERT=/path/to/ca.crt` is read as
`MQTT_CA_FILE` with verification on.

### AIS source

| Variable           | Default        | Meaning |
|--------------------|----------------|---------|
| `AIS_DEVICE`       | `rtlsdr`       | `rtlsdr` (NMEA over UDP) or `daisy` (serial) |
| `AIS_UDP_HOST`     | `127.0.0.1`    | address to listen on for NMEA over UDP |
| `AIS_UDP_PORT`     | `10110`        | port to listen on for NMEA over UDP |
| `AIS_CATCHER_ARGS` | none           | extra AIS-catcher options in the container, e.g. `-gr TUNER 38.6 -p 2` |
| `DAISY_SERIAL_DEV` | see above      | dAISy serial device |
| `DAISY_BAUD_RATE`  | `38400`        | dAISy baud rate |

### Receiver position and name

| Variable       | Default     | Meaning |
|----------------|-------------|---------|
| `GPS_SOURCE`   | `none`      | `none`, `fixed`, or `gpsd` |
| `GPS_FIX_LAT`, `GPS_FIX_LON`, `GPS_FIX_ALT` | none | position when `GPS_SOURCE=fixed` |
| `GPSD_HOST`, `GPSD_PORT` | `localhost`, `2947` | gpsd to query when `GPS_SOURCE=gpsd` |
| `DEVICE_NAME`  | see above   | name reported in each message |

With `GPS_SOURCE=gpsd`, the container starts its own gpsd unless one is
already listening on port 2947. It uses `/dev/gps0` or the first
Prolific USB serial adapter, so pass that device through with `--device`.

## Checking it works

```sh
mosquitto_sub -h broker.example.com -t 'ais/#' -v
```
