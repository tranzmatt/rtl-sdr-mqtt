# AIS to MQTT bridge: AIS-catcher (RTL-SDR) or a dAISy receiver, decoded
# with pyais and published as JSON.  Build from this directory:
#   docker build -t ais-mqtt contrib/ais-mqtt
FROM debian:bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UDEV=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
       ca-certificates cmake g++ gcc git make pkg-config \
       gpsd gpsd-clients iproute2 net-tools \
       libairspy-dev libairspyhf-dev libhackrf-dev librtlsdr-dev \
       libpq-dev libsoxr-dev libsqlite3-dev libssl-dev libusb-1.0-0-dev \
       libzmq3-dev zlib1g-dev \
       python3 python3-venv python-is-python3 rtl-sdr \
    && rm -rf /var/lib/apt/lists/*

RUN git clone https://github.com/jvde-github/AIS-catcher.git /root/AIS-catcher \
    && cd /root/AIS-catcher && git clone https://github.com/ttlappalainen/NMEA2000.git \
    && cd /root/AIS-catcher/NMEA2000 && mkdir build && cd build && cmake .. && make \
    && cd /root/AIS-catcher && mkdir build && cd build \
    && cmake .. -DNMEA2000_PATH=/root/AIS-catcher/NMEA2000/build/src \
    && make && make install \
    && rm -rf /root/AIS-catcher

COPY requirements.txt /app/
RUN python3 -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir --upgrade pip \
    && /opt/venv/bin/pip install --no-cache-dir -r /app/requirements.txt
ENV PATH="/opt/venv/bin:$PATH"

COPY gpsd.default /etc/default/gpsd
COPY start.sh start-gps.sh /usr/local/bin/
COPY ais_mqtt.py /app/
RUN chmod +x /usr/local/bin/start.sh /usr/local/bin/start-gps.sh

WORKDIR /app
CMD ["/usr/local/bin/start.sh"]
