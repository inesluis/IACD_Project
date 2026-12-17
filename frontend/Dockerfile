# SolarCast web app (React + Vite), served by nginx: the user-facing part of
# the Application Runtime (R-12, R-13).
#
# Build from the frontend/ folder (what may enter: frontend/.dockerignore):
#
#     docker build -t solarcast-frontend frontend
#
# Multi-stage build: stage 1 has Node.js and compiles the app; stage 2 keeps
# only the compiled files and nginx. Node.js, node_modules and the sources stay
# in stage 1 and are not part of the final image (a few tens of MB instead of
# several hundred).

# ---------------------------------------------------------------- 1. build
# Node 24, the version package-lock.json was produced with.
FROM node:24-alpine AS build
WORKDIR /app

# Dependencies first, in their own layer (reused while package*.json do not
# change). `npm ci` installs exactly the versions of package-lock.json, and
# fails if it does not match package.json: the same build on every machine.
COPY package.json package-lock.json ./
RUN npm ci

COPY index.html vite.config.js ./
COPY src src
RUN npm run build

# ---------------------------------------------------------------- 2. serve
# nginx built to run as an unprivileged user (port 8080), like the API image.
FROM nginxinc/nginx-unprivileged:1.27-alpine

COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html

EXPOSE 8080

# Healthy when nginx serves the app. It does not check the API on purpose: the
# backend has its own healthcheck, and each container reports only on itself.
# wget, not curl: the alpine image has wget (busybox), not curl.
# 127.0.0.1, not localhost: in this image localhost is first ::1 (IPv6), where
# nginx does not listen, and busybox wget does not try the IPv4 address next.
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --start-interval=2s --retries=3 \
    CMD ["wget", "--quiet", "--spider", "http://127.0.0.1:8080/"]

# No CMD: the nginx image already starts nginx in the foreground.
