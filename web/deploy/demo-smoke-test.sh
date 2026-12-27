#!/usr/bin/env bash
# Starts a demo image with the same limits as compose.demo.yml and checks the basics.
#   deploy/demo-smoke-test.sh <image>
set -euo pipefail

image=${1:?usage: demo-smoke-test.sh <image>}
id=$(docker run -d --read-only --cap-drop ALL --security-opt no-new-privileges:true \
     --pids-limit 100 --memory 512m -p 127.0.0.1::8000 "$image")
trap 'docker rm -f "$id" >/dev/null' EXIT
url="http://$(docker port "$id" 8000/tcp)"

for _ in $(seq 30); do
  curl -fs -o /dev/null -H 'Host: localhost' "$url/api/health" && break
  sleep 1
done

expect() {   # expect <status> <host> <path>
  local got
  got=$(curl -s -o /dev/null -w '%{http_code}' -H "Host: $2" "$url$3") || true
  if [ "$got" != "$1" ]; then
    echo "FAILED: $2$3 gave $got, expected $1" >&2
    docker logs "$id" >&2
    exit 1
  fi
  echo "ok: $2$3 -> $got"
}

expect 200 localhost       /api/health
expect 200 localhost       /
expect 200 admin.localhost /
expect 401 localhost       /api/user/overview
expect 404 localhost       /api/admin/people
expect 404 admin.localhost /api/user/overview
expect 200 phone.admin.localhost /quick
expect 404 phone.admin.localhost /
expect 404 phone.admin.localhost /api/admin/people
expect 421 sisal.example   /

public=$(curl -fs -H 'Host: localhost' "$url/")
admin=$(curl -fs -H 'Host: admin.localhost' "$url/")
[ "$public" != "$admin" ] || { echo "FAILED: both hosts serve the same page" >&2; exit 1; }
[ "$(docker exec "$id" id -u)" = 10001 ] || { echo "FAILED: runs as the wrong user" >&2; exit 1; }
echo "ok: separate pages, not root"
docker exec "$id" sh -c 'cd /licenses && test -s LICENSE && test -s THIRD-PARTY-NOTICES.md && grep -q "SIL OPEN FONT LICENSE" frontend-licenses.txt' \
  || { echo "FAILED: license files are missing" >&2; exit 1; }
echo "ok: license files"
