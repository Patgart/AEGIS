#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# WP-004 I2: the separate, hash-locked K1 test environment (COORD-20261221-PO-004).
#
# The product lock (backend/uv.lock) and image do not contain cryptography. The identity tests
# need it for the key ring (AES-256-GCM, HKDF): this script builds an environment from the
# locked project dependencies plus the human-approved K1 wheels (cryptography 51.0.1, cffi,
# pycparser; DR-19), installed only from binary wheels whose hashes are pinned in
# identity_tests/k1-requirements.txt. It prints what it installed.
#
# Usage (from backend/, uv 0.13.15): identity_tests/k1-env.sh <new environment directory>
# Then: UV_PROJECT_ENVIRONMENT=<dir> uv run --no-sync pytest identity_tests --ds=apidev.identity_settings
set -euo pipefail
env_dir=${1:?usage: identity_tests/k1-env.sh <environment directory>}
UV_PROJECT_ENVIRONMENT=$env_dir uv sync --locked --quiet
uv pip install --quiet --python "$env_dir/bin/python" --require-hashes --no-deps --no-build \
  -r identity_tests/k1-requirements.txt
"$env_dir/bin/python" -I - <<'PY'
import importlib.metadata as md

from cryptography.hazmat.backends.openssl.backend import backend

for name in ("cryptography", "cffi", "pycparser"):
    dist = md.distribution(name)
    tags = [l.split(": ", 1)[1] for l in (dist.read_text("WHEEL") or "").splitlines() if l.startswith("Tag: ")]
    print(f"k1-env: {name} {dist.version} {tags}")
print(f"k1-env: bundled {backend.openssl_version_text()}")
PY
