#!/bin/sh
# The e2e stack's certificate for the lookup stub (tests/e2e/music_stub.py), which answers as LRCLIB, MusicBrainz and the
# Cover Art Archive. Writes into the folder given (a volume of the e2e stack, never the live one):
#   ca.pem             the CA karaoke-app trusts in the e2e stack (SSL_CERT_FILE): only this, so no lookup leaves it
#   stub.pem stub.key  the stub's certificate, for the three lookup hosts
# Kept when there already, so a restarted stub keeps the CA the running app trusts. The CA's key is deleted at once.
set -eu
dir=$1
[ -e "$dir/ca.pem" ] && exit 0
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
openssl req -x509 -newkey rsa:2048 -nodes -days 30 -subj "/CN=karaoke-e2e-lookup-ca" \
    -addext "basicConstraints=critical,CA:TRUE" -addext "keyUsage=critical,keyCertSign,cRLSign" \
    -keyout "$work/ca.key" -out "$work/ca.pem" 2>/dev/null
openssl req -newkey rsa:2048 -nodes -subj "/CN=lrclib.net" -keyout "$work/stub.key" -out "$work/stub.csr" 2>/dev/null
printf '%s\n' 'subjectAltName=DNS:lrclib.net,DNS:musicbrainz.org,DNS:coverartarchive.org' 'basicConstraints=CA:FALSE' \
    'keyUsage=critical,digitalSignature,keyEncipherment' 'extendedKeyUsage=serverAuth' \
    'authorityKeyIdentifier=keyid' 'subjectKeyIdentifier=hash' > "$work/ext.cnf"
openssl x509 -req -in "$work/stub.csr" -CA "$work/ca.pem" -CAkey "$work/ca.key" -CAcreateserial -days 30 \
    -extfile "$work/ext.cnf" -out "$work/stub.pem" 2>/dev/null
for name in ca.pem stub.pem stub.key; do
    cp "$work/$name" "$dir/$name"
    chmod 644 "$dir/$name"
done
echo "wrote the lookup stub's certificate into $dir"
