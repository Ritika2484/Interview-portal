#!/usr/bin/env bash
set -euo pipefail
umask 077
root=${1:?provide an empty TLS directory}
mkdir -p "$root"
if [ -e "$root/ca/ca.crt" ]; then
    echo 'An internal CA already exists. Use a new directory for rotation.' >&2
    exit 1
fi
mkdir -p "$root/ca" "$root/db" "$root/redis"
services=(db redis)
if [ "${2:-}" = "--local-storage-drill" ]; then
    mkdir -p "$root/storage"
    services+=(storage)
fi
openssl req -new -newkey rsa:3072 -nodes -x509 -sha256 -days 1825 \
    -subj '/CN=Interview internal CA' -addext 'basicConstraints=critical,CA:TRUE' \
    -addext 'keyUsage=critical,keyCertSign,cRLSign' \
    -keyout "$root/ca.key" -out "$root/ca/ca.crt"
chmod 644 "$root/ca/ca.crt"
chmod 755 "$root/ca"
for service in "${services[@]}"; do
    openssl req -new -newkey rsa:2048 -nodes -sha256 -subj "/CN=$service" \
        -keyout "$root/$service/$service.key" -out "$root/$service/request.csr"
    printf 'subjectAltName=DNS:%s\nextendedKeyUsage=serverAuth\n' "$service" > "$root/$service/extensions"
    openssl x509 -req -sha256 -days 397 -CA "$root/ca/ca.crt" -CAkey "$root/ca.key" \
        -CAcreateserial -extfile "$root/$service/extensions" \
        -in "$root/$service/request.csr" -out "$root/$service/$service.crt"
done
echo "Move $root/ca.key to offline custody. Mount only the service-specific directories and public CA."

