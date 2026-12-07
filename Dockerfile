
FROM python:3.12-slim

ENV DEBIAN_FRONTEND=noninteractive
ENV ARDUINO_DIRECTORIES_DATA=/opt/arduino/data
ENV ARDUINO_DIRECTORIES_DOWNLOADS=/opt/arduino/downloads
ENV ARDUINO_DIRECTORIES_USER=/opt/arduino/user

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    ca-certificates \
    git \
    && rm -rf /var/lib/apt/lists/*

# Install Arduino CLI
RUN curl -fsSL https://raw.githubusercontent.com/arduino/arduino-cli/master/install.sh \
    | BINDIR=/usr/local/bin sh

# Configure Arduino CLI
RUN arduino-cli config init \
    --config-dir /opt/arduino \
    && arduino-cli config set directories.data /opt/arduino/data \
    --config-dir /opt/arduino

# Add official Espressif ESP32 package index
RUN arduino-cli core update-index \
    --additional-urls https://espressif.github.io/arduino-esp32/package_esp32_index.json \
    --config-dir /opt/arduino

# Install ESP32 compiler and tools
RUN arduino-cli core install esp32:esp32 \
    --additional-urls https://espressif.github.io/arduino-esp32/package_esp32_index.json \
    --config-dir /opt/arduino

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY server.py .

EXPOSE 8080

CMD ["gunicorn", "--bind", "0.0.0.0:8080", "--workers", "1", "--timeout", "180", "server:app"]
