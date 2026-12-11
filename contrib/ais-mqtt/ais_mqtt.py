#!/usr/bin/env python3
"""
ais_mqtt.py - publish decoded AIS messages to an MQTT broker as JSON.

Input comes from one of:
  rtlsdr  NMEA sentences sent over UDP by AIS-catcher (or any decoder
          that forwards NMEA over UDP, e.g. rtl_ais)
  daisy   a dAISy AIS receiver on a serial port

Each message is decoded with pyais and published as:
  {"device": ..., "detection_time": ..., "gps": {"lat", "lon", "alt"},
   "data": {...decoded AIS fields...}}

MQTT settings use the same environment variables as rtl_adsb -M
(see the README in this directory).
"""

import datetime
import json
import os
import re
import socket
import ssl
import subprocess
import sys
import time

import paho.mqtt.client as mqtt
from pyais.stream import IterMessages, UDPReceiver

TRUE_VALUES = ("1", "true", "yes")
FALSE_VALUES = ("0", "false", "no", "")


def log(msg):
    print(msg, flush=True)


def env_bool(name, default=False):
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in TRUE_VALUES


# ---------------------------------------------------------------------------
# Station identity and position
# ---------------------------------------------------------------------------

def get_primary_mac():
    """Return the first Ethernet MAC address, upper case without colons."""
    try:
        out = subprocess.check_output(["ip", "link", "show"], text=True)
        match = re.search(r"link/ether ([0-9a-fA-F:]{17})", out)
        if match:
            return match.group(1).replace(":", "").upper()
    except (OSError, subprocess.CalledProcessError) as e:
        log(f"Error getting MAC address: {e}")
    return "UNKNOWNMAC"


def get_device_name():
    """DEVICE_NAME, else the balena device name, else <hostname>-<MAC>."""
    name = os.getenv("DEVICE_NAME") or os.getenv("BALENA_DEVICE_NAME_AT_INIT")
    if name:
        return name
    return f"{socket.gethostname()}-{get_primary_mac()}"


class GpsSource:
    """
    Receiver position, from GPS_SOURCE:
      none  no position (default)
      fixed GPS_FIX_LAT / GPS_FIX_LON / GPS_FIX_ALT
      gpsd  a gpsd daemon (GPSD_HOST, GPSD_PORT; default localhost:2947)
    """

    def __init__(self):
        self.source = os.getenv("GPS_SOURCE", "none").lower()
        self.gpsd = None
        self.connected = False
        if self.source == "fixed":
            self.fixed = tuple(self._float_env(n) for n in
                               ("GPS_FIX_LAT", "GPS_FIX_LON", "GPS_FIX_ALT"))
            log(f"Using fixed position {self.fixed}")
        elif self.source == "gpsd":
            import gpsd  # only needed in this mode
            self.gpsd = gpsd
            self.host = os.getenv("GPSD_HOST", "localhost")
            self.port = int(os.getenv("GPSD_PORT", "2947"))
        elif self.source != "none":
            log(f"Unknown GPS_SOURCE '{self.source}', not reporting position")
            self.source = "none"

    @staticmethod
    def _float_env(name):
        value = os.getenv(name)
        try:
            return float(value) if value not in (None, "", "None") else None
        except ValueError:
            log(f"Ignoring non-numeric {name}={value!r}")
            return None

    def position(self):
        """Return (lat, lon, alt); any of them may be None."""
        if self.source == "fixed":
            return self.fixed
        if self.source != "gpsd":
            return None, None, None
        try:
            if not self.connected:
                self.gpsd.connect(host=self.host, port=self.port)
                self.connected = True
            fix = self.gpsd.get_current()
            if fix.mode >= 2:  # 2D or 3D fix
                alt = fix.alt if fix.mode == 3 else None
                return fix.lat, fix.lon, alt
            log("No GPS fix yet")
        except Exception as e:  # gpsd-py3 raises a variety of errors
            log(f"GPSD error: {e}")
            self.connected = False
        return None, None, None


# ---------------------------------------------------------------------------
# MQTT
# ---------------------------------------------------------------------------

def mqtt_tls_settings():
    """
    Returns (use_tls, verify, ca_file), using the rtl_adsb variable names:
      MQTT_TLS=1       use TLS
      MQTT_CA_CERT=1   verify the broker's certificate
      MQTT_CA_FILE     CA file to verify against (default: system CAs)

    The older balena-rpi5-ais names still work: MQTT_USE_CA_CERT=1 turns
    on verification, and MQTT_CA_CERT holding a file path is taken as
    MQTT_CA_FILE.
    """
    use_tls = env_bool("MQTT_TLS")
    ca_file = os.getenv("MQTT_CA_FILE") or None
    ca_cert = os.getenv("MQTT_CA_CERT", "").strip()

    if ca_cert.lower() in TRUE_VALUES:
        verify = True
    elif ca_cert.lower() in FALSE_VALUES:
        verify = False
    else:  # legacy: MQTT_CA_CERT is a path
        ca_file = ca_file or ca_cert
        verify = True
    if env_bool("MQTT_USE_CA_CERT"):
        verify = True
    return use_tls, verify, ca_file


def setup_mqtt_client():
    """Create a client, start its network loop and connect. Returns (client, topic)."""
    host = os.getenv("MQTT_HOST") or os.getenv("MQTT_BROKER") or "localhost"
    port = int(os.getenv("MQTT_PORT", "1883"))
    topic = os.getenv("MQTT_TOPIC", "ais/ais_reports")
    user = os.getenv("MQTT_USER") or None
    password = os.getenv("MQTT_PASSWORD") or None
    qos = int(os.getenv("MQTT_QOS", "0"))
    use_tls, verify, ca_file = mqtt_tls_settings()

    log(f"MQTT broker {host}:{port}, topic {topic}, TLS {'on' if use_tls else 'off'}")

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.reconnect_delay_set(min_delay=1, max_delay=30)

    if use_tls:
        if verify:
            # ca_file None means the system CA store
            client.tls_set(ca_certs=ca_file, cert_reqs=ssl.CERT_REQUIRED)
        else:
            client.tls_set(cert_reqs=ssl.CERT_NONE)
            client.tls_insecure_set(True)
            log("Warning: MQTT TLS enabled without certificate verification (set MQTT_CA_CERT=1)")

    if user:
        client.username_pw_set(user, password)

    def on_connect(client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            log(f"MQTT connection refused: {reason_code}")
        else:
            log("MQTT connected")

    def on_disconnect(client, userdata, flags, reason_code, properties):
        # loop_start() reconnects by itself; just report it
        log(f"MQTT disconnected ({reason_code}), reconnecting")

    client.on_connect = on_connect
    client.on_disconnect = on_disconnect

    # connect_async + loop_start keeps retrying if the broker is down at
    # startup, and keeps the connection alive with keepalive pings
    client.connect_async(host, port, keepalive=60)
    client.loop_start()
    return client, topic, qos


# ---------------------------------------------------------------------------
# AIS
# ---------------------------------------------------------------------------

def to_jsonable(value):
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    if hasattr(value, "name"):  # IntEnum fields such as msg type, nav status
        return value.name
    return value


def publish(msg, device_name, gps, client, topic, qos):
    try:
        decoded = msg.decode()
    except Exception as e:  # pyais raises several exception types on bad data
        log(f"AIS decoding error: {e} ({msg.raw!r})")
        return

    lat, lon, alt = gps.position()
    payload = json.dumps({
        "device": device_name,
        "detection_time": datetime.datetime.now(datetime.timezone.utc)
                                  .isoformat().replace("+00:00", "Z"),
        "gps": {"lat": lat, "lon": lon, "alt": alt},
        "data": {k: to_jsonable(v) for k, v in decoded.asdict().items()},
    })

    result = client.publish(topic, payload, qos=qos)
    if result.rc == mqtt.MQTT_ERR_SUCCESS:
        log(f"Published: {payload}")
    else:
        # MQTT_ERR_NO_CONN while the broker is unreachable; the message is dropped
        log(f"MQTT publish failed ({mqtt.error_string(result.rc)}), dropped: {payload}")


def serial_lines(dev, baud):
    """Yield NMEA lines from a serial device, reopening it if it goes away."""
    import serial  # only needed in this mode
    while True:
        try:
            with serial.Serial(dev, baud, timeout=2) as ser:
                log(f"Listening on {dev} at {baud} baud")
                while True:
                    line = ser.readline().strip()
                    if line:
                        yield line
        except serial.SerialException as e:
            log(f"Serial error on {dev}: {e}; retrying in 5 s")
            time.sleep(5)


def ais_messages(ais_device):
    if ais_device == "rtlsdr":
        host = os.getenv("AIS_UDP_HOST", "127.0.0.1")
        port = int(os.getenv("AIS_UDP_PORT", "10110"))
        log(f"Listening for NMEA over UDP on {host}:{port}")
        return UDPReceiver(host, port)
    if ais_device == "daisy":
        dev = os.getenv("DAISY_SERIAL_DEV", "/dev/ttyACM1")
        baud = int(os.getenv("DAISY_BAUD_RATE", "38400"))
        return IterMessages(serial_lines(dev, baud))
    raise SystemExit(f"Unknown AIS_DEVICE '{ais_device}': use 'rtlsdr' or 'daisy'")


def main():
    ais_device = os.getenv("AIS_DEVICE", "rtlsdr").lower()
    device_name = get_device_name()
    log(f"Device name {device_name}, AIS source {ais_device}")

    gps = GpsSource()
    client, topic, qos = setup_mqtt_client()
    try:
        for msg in ais_messages(ais_device):
            publish(msg, device_name, gps, client, topic, qos)
    except KeyboardInterrupt:
        log("Stopping")
    finally:
        client.disconnect()
        client.loop_stop()


if __name__ == "__main__":
    sys.exit(main())
