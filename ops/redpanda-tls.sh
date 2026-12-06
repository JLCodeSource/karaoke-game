#!/bin/sh
# One-off: make the certificate for Redpanda's Kafka listener and HTTP APIs, and the private CA every client trusts it by.
#
# The broker's Kafka API, schema registry, HTTP proxy and admin API are all TLS with this one certificate (so neither the
# SCRAM login nor the HTTP basic login is sent in the clear). This writes, into one folder:
#   ca.pem       the CA's certificate: public; the app, the services, the console and the tests trust exactly this
#   broker.pem   the broker's certificate, signed by that CA, for redpanda, localhost and 127.0.0.1
#   broker.key   the broker's private key
# The CA's own key is deleted as soon as the certificate is signed: it never sits on disk, so nobody can mint another
# certificate for the stack. Rotating means running this again with --force, then restarting the stack.
#
#   ops/redpanda-tls.sh                  # into $REDPANDA_TLS_DIR, else $KARAOKE_DATA_DIR/redpanda-tls (default ./data/redpanda-tls)
#   ops/redpanda-tls.sh /some/folder     # into that folder (set REDPANDA_TLS_DIR to it in .env as well)
#   ops/redpanda-tls.sh --force          # replace what is there
#
# Valid for ten years. The broker runs as uid 101 in its image and reads the mounted folder, so the folder is 0755 and
# the key 0644: only your own login may change them, but any local user can read the key. That matters only on a machine
# other people log in to: the broker's ports are 127.0.0.1 and the private compose network only.
# The compose `init` service runs it by itself when ca.pem is missing (ops/init-data.sh, never with --force), so a fresh
# clone needs no manual step; run it yourself to put the certificate somewhere else first, or with --force to rotate.
set -eu

force=''
dir=''
while [ $# -gt 0 ]; do
    case $1 in
        --force) force=1; shift ;;
        -*) echo "usage: $0 [--force] [FOLDER]" >&2; exit 2 ;;
        *) dir=$1; shift ;;
    esac
done
if [ -z "$dir" ]; then
    dir=${REDPANDA_TLS_DIR:-${KARAOKE_DATA_DIR:-./data}/redpanda-tls}
fi

if [ -e "$dir/ca.pem" ] && [ -z "$force" ]; then
    echo "$dir already holds a certificate: pass --force to replace it (clients must be restarted after)" >&2
    exit 1
fi

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
openssl req -x509 -newkey rsa:3072 -nodes -days 3650 -subj "/CN=karaoke-redpanda-ca" \
    -addext "basicConstraints=critical,CA:TRUE" -addext "keyUsage=critical,keyCertSign,cRLSign" \
    -keyout "$work/ca.key" -out "$work/ca.pem" 2>/dev/null
openssl req -newkey rsa:3072 -nodes -subj "/CN=redpanda" -keyout "$work/broker.key" -out "$work/broker.csr" 2>/dev/null
printf 'subjectAltName=DNS:redpanda,DNS:localhost,IP:127.0.0.1\nbasicConstraints=CA:FALSE\nextendedKeyUsage=serverAuth\n' \
    > "$work/ext.cnf"
openssl x509 -req -in "$work/broker.csr" -CA "$work/ca.pem" -CAkey "$work/ca.key" -CAcreateserial -days 3650 \
    -extfile "$work/ext.cnf" -out "$work/broker.pem" 2>/dev/null

mkdir -p "$dir"
chmod 755 "$dir"
for name in ca.pem broker.pem broker.key; do
    cp "$work/$name" "$dir/$name"
    chmod 644 "$dir/$name"
done
echo "wrote $dir/ca.pem, broker.pem and broker.key (valid for ten years)"
