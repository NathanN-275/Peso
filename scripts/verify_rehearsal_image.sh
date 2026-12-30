#!/usr/bin/env bash
set -euo pipefail
image="${1:?Provide the locally built rehearsal image.}"
root="$(cd "$(dirname "$0")/.." && pwd)"
image_id="$(docker image inspect --format '{{.Id}}' "$image")"
docker image inspect --format '{{json .Config}}' "$image_id" | \
  python3 -IB "$root/scripts/check_rehearsal_package.py" --inspect
# Run against the image's own /app, with only the checker and synthetic inputs mounted.
docker run --rm --pull=never --platform linux/amd64 --network none --read-only \
  --cap-drop ALL --security-opt no-new-privileges \
  --tmpfs /tmp:rw,nosuid,nodev,size=64m \
  -v "$root/render-public-beta-staging.yaml:/checks/render-public-beta-staging.yaml:ro" \
  -v "$root/scripts/staging_rehearsal_boot.py:/checks/scripts/staging_rehearsal_boot.py:ro" \
  -v "$root/scripts/check_staging_activation.py:/checks/scripts/check_staging_activation.py:ro" \
  -v "$root/scripts/public_beta_budget_policy.py:/checks/scripts/public_beta_budget_policy.py:ro" \
  -v "$root/scripts/check_rehearsal_package.py:/checks/scripts/check_rehearsal_package.py:ro" \
  "$image_id" python -IB /checks/scripts/staging_rehearsal_boot.py --rehearsal-image
