#!/usr/bin/env bash
# Run on the Linux CI runner. Use only disposable, non-secret data.
set -euo pipefail
default_image="${1:?Provide the default MVP image}"
api_image="peso-tls-check:${GITHUB_SHA:-local}"
docker build --file Dockerfile.mvp --build-arg PESO_MVP_USER=10001 --tag "$api_image" .
probe="$(mktemp -d)"
trap 'rm -rf "$probe"' EXIT
chmod 755 "$probe"
for name in peso-api.key peso-api-chain.pem; do
  printf 'permission check' > "$probe/$name"
  chmod 0440 "$probe/$name"
done
check_access() {
  local probe_image
  probe_image="$(docker build --quiet --network none --build-arg "BASE=$1" --file - "$probe" <<'DOCKER'
ARG BASE
FROM ${BASE}
# The source files already have mode 0440. Leave the parent searchable.
COPY --chown=0:1000 peso-api.key peso-api-chain.pem /etc/secrets/
DOCKER
)"
  docker run --rm --network none --read-only --cap-drop ALL \
    --security-opt no-new-privileges "$probe_image" python -IB -c '
import os, pathlib, stat, sys
private = sys.argv[1] == "private"
assert (os.geteuid(), os.getegid()) == (10001, 10001)
assert set(os.getgroups()) - {10001} == ({1000} if private else set())
assert os.access("/etc/secrets", os.X_OK), "Probe directory must be searchable"
for name in ("peso-api.key", "peso-api-chain.pem"):
    path = pathlib.Path("/etc/secrets") / name
    info = path.stat()
    assert (info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode)) == (0, 1000, 0o440)
    try:
        data = path.read_bytes()
    except PermissionError:
        assert not private, "Private API cannot read " + name
    else:
        assert private and data == b"permission check", "Unexpected file access"
' "$2"
}
check_access "$default_image" default
check_access "$api_image" private
