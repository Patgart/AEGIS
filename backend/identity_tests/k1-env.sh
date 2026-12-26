#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# WP-004 I2: the separate, hash-locked K1 test environment (COORD-20261221-PO-004).
#
# Since COORD-20261222-PO-014 the product lock (backend/uv.lock) and image contain the
# human-approved K1 wheels (cryptography 51.0.1, cffi 2.1.1, pycparser 3.12; DR-19), and
# tests/test_identity_integration.py proves that every hash the lock admits for them is one of
# the approved hashes in identity_tests/k1-requirements.txt. This script still builds the
# identity test environment from the locked project dependencies and then installs the pinned
# K1 requirements with --require-hashes --no-build (a no-op when the lock already installed the
# same wheels), and prints what is installed.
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
