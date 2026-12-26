#!/usr/bin/env bash
# Makes a signed demo release with a throwaway key, starts it, and checks that changed ones are refused. Run in the root of the
# repository, with Docker. Nothing is published.
set -euo pipefail

tool=(python3 tools/sisal_release.py)
work=$(mktemp -d)
port=${PORT:-8123}
trap 'docker rm -f sisal >/dev/null 2>&1 || true; rm -rf "$work"' EXIT
export SISAL_RELEASE_PASS; SISAL_RELEASE_PASS=$(openssl rand -hex 16)
fail() { echo "FAILED: $1" >&2; docker logs sisal >&2 2>/dev/null || true; exit 1; }
refused() {   # refused <what>: start must stop with exit code 2
  local code=0
  "${tool[@]}" start "$work/bad" "${2:-$work/release.pub}" --port "$port" >/dev/null 2>&1 || code=$?
  [ "$code" = 2 ] || fail "$1 was not refused (exit code $code)"
  echo "ok: refused, $1"
}
fresh() { rm -rf "$work/bad"; cp -r "$work/out" "$work/bad"; }

"${tool[@]}" keygen "$work/release"
"${tool[@]}" keygen "$work/other"
"${tool[@]}" build smoke-test "$work/out" --target demo
fresh; refused "a release without a signature"
"${tool[@]}" sign "$work/out" "$work/release.key"

fresh; printf x >> "$work/bad/image.tar";                              refused "a changed image"
fresh; sed -i 's/"version": "smoke-test"/"version": "9"/' "$work/bad/release.json"; refused "a changed list"
fresh;                                                                 refused "a release signed with another key" "$work/other.pub"

"${tool[@]}" start "$work/out" "$work/release.pub" --port "$port" > "$work/log" 2>&1 &
for _ in $(seq 40); do curl -fs -o /dev/null -H 'Host: localhost' "http://127.0.0.1:$port/api/health" && break; sleep 1; done
curl -fs -o /dev/null -H 'Host: localhost' "http://127.0.0.1:$port/" || { cat "$work/log" >&2; fail "it does not answer"; }
echo "ok: a signed release starts"

for f in sisal_web/main.py frontend/dist/index.html sisal_web/new.py /tmp/x; do
  if docker exec sisal sh -c "echo x >> $f" 2>/dev/null; then fail "$f can be written to"; fi
  if docker exec -u 0 sisal sh -c "echo x >> $f" 2>/dev/null; then fail "$f can be written to by root"; fi
done
echo "ok: nothing in it can be changed, not even by root in the container"

check='import json, os; from sisal_web import integrity as i; from types import SimpleNamespace as N
r = N(releases=i.read_folder(os.environ["SISAL_RELEASE_DIR"]), save_release_check=lambda x: None)
print(i.Guard(r, os.environ["SISAL_RELEASE_KEY_FILE"]).check()["status"])'
[ "$(docker exec sisal python -c "$check")" = ok ] || fail "the check of pages and code does not say ok"
echo "ok: pages and code match the signed list"
