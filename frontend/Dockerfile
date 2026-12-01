FROM node:24.21.0-alpine AS build
WORKDIR /build
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM caddy:2.11-alpine
RUN apk upgrade --no-cache \
    && addgroup -g 10001 studio && adduser -D -u 10001 -G studio studio \
    && mkdir -p /srv /data /config && chown -R studio:studio /srv /data /config
COPY --from=build /build/dist /srv
COPY deploy/Caddyfile /etc/caddy/Caddyfile
USER 10001:10001
EXPOSE 80 443

