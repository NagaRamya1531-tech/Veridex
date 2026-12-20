#!/bin/sh
set -eu
# A fresh project owns only these disposable volumes.
COMPOSE_PROJECT_NAME="m14$(python3 -c 'import uuid; print(uuid.uuid4().hex)')"
export COMPOSE_PROJECT_NAME
trap 'docker compose down -v --timeout 10' EXIT
docker compose up --build --wait --wait-timeout 120
probe() {
    code=$(curl --noproxy '*' -sS -o /dev/null -w '%{http_code}' --max-time 15 "http://127.0.0.1:8000/$1")
    printf 'GET /%s returned %s (expected %s)\n' "$1" "$code" "$2"
    test "$code" = "$2"
}
probe '' 200
probe healthz 200
probe readyz 200
probe v1/workspace 401
docker compose stop db
probe healthz 200
probe readyz 503
docker compose up --wait --wait-timeout 120
probe readyz 200
