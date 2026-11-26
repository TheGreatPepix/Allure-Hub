#!/bin/sh
set -eu

cert=/etc/nginx/ssl/nginx.crt
key=/etc/nginx/ssl/nginx.key

if [ -f "$cert" ] && [ -f "$key" ]; then
    cp /etc/nginx/templates/default.tls.conf /etc/nginx/conf.d/default.conf
elif [ -f "$cert" ] || [ -f "$key" ]; then
    echo "TLS configuration error: both nginx.crt and nginx.key are required in /etc/nginx/ssl" >&2
    exit 1
fi
