#!/bin/sh
# Start the live harness's lab (see ../README.md). Makes the self-signed certificate on first use.
# The first start imports three databases and takes a while (several minutes per instance, one after the other).
set -eu
cd "$(dirname "$0")"
prefix="${LAB_PREFIX:-192.168.250}"
if [ ! -f ssl/cert.pem ]; then
    mkdir -p ssl
    openssl req -x509 -newkey rsa:2048 -nodes -days 3650 -keyout ssl/key.pem -out ssl/cert.pem -subj /CN=mfc-lab \
        -addext "subjectAltName=IP:${prefix}.11,IP:${prefix}.12,IP:${prefix}.13" 2>/dev/null
    chmod 644 ssl/key.pem  # nginx reads it as its own user
fi
exec docker compose up -d --wait --wait-timeout "${LAB_WAIT_TIMEOUT:-2400}" "$@"
