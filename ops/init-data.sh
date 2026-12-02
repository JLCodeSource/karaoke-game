#!/bin/sh
# The `init` service's one job (docker-compose.yml), run as root in a container before anything else starts, so that a
# fresh clone starts with `docker compose up -d --build` and nothing by hand:
#
#  1. MinIO, Caddy and the backup run as DATA_UID:DATA_GID, but Docker creates a bind-mounted folder as root, so their
#     data folders are handed to that user: only when the folder is EMPTY. A folder with data in it (an existing
#     install) is left exactly as it is; ops/migrate-data-ownership.sh is how such a folder changes hands.
#  2. The broker's TLS certificate is made (ops/redpanda-tls.sh) when ca.pem is missing, never with --force: a
#     certificate that is there is never replaced.
#
# Running it again changes nothing. The compose service mounts the folders at /data/<name> and /tls; the INIT_* settings
# let the tests point it elsewhere.
set -eu

data=${INIT_DATA_DIR:-/data}
tls=${INIT_TLS_DIR:-/tls}
ops=${INIT_OPS_DIR:-/ops}
uid=${DATA_UID:-10001}
gid=${DATA_GID:-10001}

for name in minio caddy backups; do
    dir=$data/$name
    mkdir -p "$dir"
    if [ -z "$(ls -A "$dir")" ]; then
        echo "init: $dir is empty: giving it to $uid:$gid"
        chown "$uid:$gid" "$dir"
    else
        echo "init: $dir already has data: left alone"
    fi
done

if [ -f "$tls/ca.pem" ]; then
    echo "init: $tls already has a certificate: left alone"
else
    echo "init: making the broker's certificate in $tls"
    sh "$ops/redpanda-tls.sh" "$tls"
fi
