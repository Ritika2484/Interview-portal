#!/bin/sh
set -eu
case "${REDIS_PASSWORD:-}" in
  ''|*[!0-9a-f]*) echo 'Use a hexadecimal REDIS_PASSWORD from the secret store.' >&2; exit 1 ;;
esac
[ "${#REDIS_PASSWORD}" -ge 32 ] || exit 1
umask 077
mkdir -p /run/server-tls
cp /tls-input/redis.crt /run/server-tls/server.crt
cp /tls-input/redis.key /run/server-tls/server.key
cat > /run/server-tls/redis.conf <<EOF
bind 0.0.0.0
protected-mode yes
port 0
tls-port 6379
tls-cert-file /run/server-tls/server.crt
tls-key-file /run/server-tls/server.key
tls-ca-cert-file /run/internal-ca/ca.crt
tls-auth-clients no
requirepass ${REDIS_PASSWORD}
dir /data
appendonly yes
appendfsync everysec
maxmemory 256mb
maxmemory-policy noeviction
EOF
chown -R redis:redis /run/server-tls
unset REDIS_PASSWORD
exec docker-entrypoint.sh redis-server /run/server-tls/redis.conf

