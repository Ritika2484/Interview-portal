#!/bin/sh
set -eu
umask 077
mkdir -p /run/server-tls
cp /tls-input/db.crt /run/server-tls/server.crt
cp /tls-input/db.key /run/server-tls/server.key
chown -R postgres:postgres /run/server-tls
chmod 600 /run/server-tls/server.key
exec docker-entrypoint.sh postgres \
  -c ssl=on -c ssl_cert_file=/run/server-tls/server.crt -c ssl_key_file=/run/server-tls/server.key \
  -c hba_file=/deployment/pg_hba.conf -c password_encryption=scram-sha-256 \
  -c shared_buffers=256MB -c max_connections=40

