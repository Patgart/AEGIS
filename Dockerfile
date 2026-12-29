FROM python:3.15-slim AS build
WORKDIR /src
COPY requirements.txt .
RUN python -m venv /app && /app/bin/pip install --no-cache-dir --require-hashes --only-binary :all: --no-binary authres,dkimpy -r requirements.txt
COPY pyproject.toml ./
COPY aegis aegis
RUN /app/bin/pip install --no-cache-dir --no-deps .

FROM python:3.15-slim
RUN apt-get update && apt-get upgrade -y && rm -rf /var/lib/apt/lists/*
LABEL org.opencontainers.image.source="https://github.com/Patgart/AEGIS" \
      org.opencontainers.image.description="Self-hosted DMARC and DNS security monitor" \
      org.opencontainers.image.licenses="AGPL-3.0-only"
COPY --from=build /app /app
COPY LICENSE THIRD-PARTY.md /app/
RUN date +%s > /app/built
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin aegis \
 && install -d -o aegis -g aegis -m 700 /data /secrets /backup
USER aegis
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
VOLUME ["/data", "/secrets"]
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD ["/app/bin/python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=4)"]
CMD ["/app/bin/python", "-m", "aegis"]
