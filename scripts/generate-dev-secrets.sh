#!/usr/bin/env bash
# Create random local database passwords under ./secrets for the Compose stack.
# Existing files are kept, so re-running is safe. Never commit ./secrets.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
mkdir -p secrets
for name in aegis_db_superuser_password aegis_db_migrator_password aegis_db_runtime_password \
            aegis_db_worker_password; do
  file="secrets/$name"
  if [[ -s "$file" ]]; then
    echo "keep     $file"
  else
    # 32 random bytes, URL-safe base64 without padding.
    head -c 32 /dev/urandom | base64 | tr '+/' '-_' | tr -d '=\n' > "$file"
    echo "created  $file"
  fi
done
# The containers read secrets as non-root users (postgres uid 999, aegis uid 10001).
# Compose bind-mounts the files with host permissions, so they must be world-readable
# inside the directory; the directory itself stays private to the owner.
chmod 700 secrets
chmod 644 secrets/aegis_db_*_password
