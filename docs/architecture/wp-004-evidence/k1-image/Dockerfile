# SPDX-License-Identifier: AGPL-3.0-only
# Disposable K1 runtime-image probe (COORD-20261220-PO-010). NOT the product image recipe and
# not published: the product Dockerfile, lockfile and runtime are unchanged. It installs the
# exact hash-locked wheels of ../k1-probe/requirements.txt into the product base image and runs
# as the product's non-root principal (UID/GID 10001, as in deploy/image/Dockerfile).
# Build context: a temporary directory prepared by run.sh (requirements.txt, k1_runtime.py and
# wheels/ downloaded on the host with --require-hashes); the build itself needs no network.
ARG BASE=invalid-set-by-run.sh
FROM ${BASE}
COPY requirements.txt /k1/requirements.txt
COPY wheels/ /k1/wheels/
RUN python3 -m venv --without-pip /opt/k1 \
 && python3 -m pip --python /opt/k1/bin/python install --no-cache-dir --disable-pip-version-check \
      --root-user-action=ignore --no-index --find-links /k1/wheels --only-binary=:all: --require-hashes \
      -r /k1/requirements.txt \
 && groupadd --system --gid 10001 aegis \
 && useradd --system --uid 10001 --gid aegis --no-create-home --shell /usr/sbin/nologin aegis
COPY k1_runtime.py /k1/k1_runtime.py
USER 10001:10001
ENTRYPOINT ["/opt/k1/bin/python", "-I", "/k1/k1_runtime.py"]
