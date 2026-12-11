"""Application configuration.

All settings come from environment variables prefixed ``AEGIS_``. Secret values are
never read from plain environment variables: they are read from files (for example
Docker secrets mounted under ``/run/secrets``) referenced by ``*_FILE`` settings, so
they do not appear in ``docker inspect`` output or process environments.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL

# PostgreSQL role and schema names are interpolated into DDL in migrations, so they
# are restricted to a conservative identifier syntax and quoted when used.
_IDENTIFIER = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")


def validate_identifier(value: str) -> str:
    if not _IDENTIFIER.fullmatch(value):
        raise ValueError("must be a lowercase PostgreSQL identifier ([a-z_][a-z0-9_]{0,62})")
    return value


def read_secret_file(path: Path) -> SecretStr:
    """Read a secret from a file, stripping one trailing newline only."""
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        # Do not include file contents; the path is operator configuration, not secret.
        raise ValueError(f"cannot read secret file {path}: {exc.strerror}") from None
    value = raw.removesuffix("\n").removesuffix("\r")
    if not value:
        raise ValueError(f"secret file {path} is empty")
    return SecretStr(value)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="AEGIS_", extra="ignore", frozen=True)

    environment: Literal["development", "test", "production"] = "production"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    # Database connection for *this process*. The API process is configured with the
    # runtime role, the migration process with the migrator role. No process receives
    # both sets of credentials.
    db_host: str = "postgres"
    db_port: int = Field(default=5432, ge=1, le=65535)
    db_name: str = "aegis"
    db_user: str = "aegis_runtime"
    db_password_file: Path | None = None
    db_sslmode: Literal["disable", "prefer", "require", "verify-ca", "verify-full"] = "prefer"
    db_connect_timeout_seconds: int = Field(default=3, ge=1, le=60)
    db_statement_timeout_ms: int = Field(default=5000, ge=100, le=600_000)
    db_pool_size: int = Field(default=5, ge=1, le=100)
    db_max_overflow: int = Field(default=5, ge=0, le=100)

    # Schema that holds all AEGIS objects, including the Alembic version table.
    db_schema: str = "aegis"
    # Role that receives runtime (DML-only) grants. Used only by migrations.
    db_runtime_role: str = "aegis_runtime"
    # Role of the report worker (WP-008-08): the only role allowed to run the
    # cross-tenant claim and expiry functions. Used only by migrations.
    db_worker_role: str = "aegis_worker"

    # Readiness probe deadline for the database round-trip.
    readiness_timeout_ms: int = Field(default=2000, ge=100, le=30_000)

    # Browser sessions (ADR-0002). The public origin is the exact scheme://host[:port]
    # browsers use; unsafe requests must carry it in the Origin header.
    public_origin: str = "http://127.0.0.1:8000"
    session_idle_seconds: int = Field(default=1800, ge=60, le=86_400)
    session_absolute_seconds: int = Field(default=43_200, ge=300, le=604_800)
    # Secure cookies need HTTPS (browsers also accept them on http://localhost).
    # Disabling is allowed only outside production, for plain-HTTP local development.
    session_cookie_secure: bool = True

    # Argon2id parameters (RFC 9106, second recommended option by default).
    password_hash_time_cost: int = Field(default=3, ge=1, le=10)
    password_hash_memory_kib: int = Field(default=65_536, ge=1024, le=1_048_576)
    password_hash_parallelism: int = Field(default=4, ge=1, le=16)
    # Each Argon2id hash or verification holds password_hash_memory_kib for its
    # duration. Unbounded parallel sign-ins can exhaust the container's memory
    # (8 x 64 MiB reached the 512 MiB API limit), so at most this many run at once;
    # further sign-ins wait. Keep max_concurrency x memory well below the limit.
    password_hash_max_concurrency: int = Field(default=2, ge=1, le=32)

    # Login throttling per normalized login and source address.
    login_lock_threshold: int = Field(default=5, ge=1, le=100)
    login_lock_base_seconds: int = Field(default=30, ge=1, le=3600)
    login_lock_max_seconds: int = Field(default=900, ge=1, le=86_400)
    # Failures older than this window (and not inside an active lock) stop counting.
    login_failure_window_seconds: int = Field(default=900, ge=60, le=86_400)

    # Domain verification (WP-004, docs/api/DOMAINS.md). Defaults approved by the PO.
    domain_challenge_ttl_seconds: int = Field(default=86_400, ge=300, le=7 * 86_400)
    dns_deadline_seconds: float = Field(default=5.0, gt=0, le=30)
    dns_max_attempts: int = Field(default=2, ge=1, le=5)
    dns_verify_per_domain_per_minute: int = Field(default=10, ge=1, le=1000)
    dns_verify_per_tenant_per_minute: int = Field(default=60, ge=1, le=10_000)
    # "none": every verification answers dns_unavailable (no resolver configured).
    # "servers": TXT queries go only to AEGIS_DNS_RESOLVER_ADDRESSES (comma-separated
    # IP addresses of operator-approved recursive resolvers) on AEGIS_DNS_RESOLVER_PORT.
    # "fake": TXT answers come from AEGIS_DNS_FAKE_RECORDS_FILE (tests, local demos);
    # refused in production.
    dns_resolver: Literal["none", "servers", "fake"] = "none"
    dns_resolver_addresses: str = ""
    dns_resolver_port: int = Field(default=53, ge=1, le=65_535)
    dns_fake_records_file: Path | None = None

    def dns_resolver_ips(self) -> list[str]:
        return [a.strip() for a in self.dns_resolver_addresses.split(",") if a.strip()]

    # Aggregate report intake (WP-008, docs/api/REPORTS.md). Off by default: ADR-0003
    # and DR-002 allow synthetic verification only, so an operator must opt in, and
    # production refuses it until DR-002 allows real reports.
    report_intake_enabled: bool = False
    # Report upload and pending bounds. Bodies are buffered in
    # memory: at most report_upload_max_concurrency x report_max_upload_bytes per API
    # process. Pending bounds cap the bytes a tenant can hold before processing.
    report_max_upload_bytes: int = Field(default=10 * 1024 * 1024, ge=1024, le=100 * 1024 * 1024)
    report_upload_max_concurrency: int = Field(default=2, ge=1, le=32)
    report_upload_wait_seconds: float = Field(default=10.0, gt=0, le=60)
    report_upload_read_seconds: float = Field(default=30.0, gt=0, le=600)
    # Parsing bounds (WP-008-02): bytes after decompression and records per report.
    report_max_expanded_bytes: int = Field(default=50 * 1024 * 1024, ge=1024, le=1024 * 1024 * 1024)
    report_max_records: int = Field(default=100_000, ge=1, le=10_000_000)
    report_max_pending_per_tenant: int = Field(default=100, ge=1, le=100_000)
    report_max_pending_bytes_per_tenant: int = Field(
        default=100 * 1024 * 1024, ge=1024, le=10 * 1024 * 1024 * 1024
    )
    # Leased worker (WP-008-03). A claim holds the job for the lease; the processing
    # transaction runs with statement_timeout = lease, so a lease outlives the work it
    # covers. After report_worker_max_attempts claims, an intake is quarantined with
    # retries_exhausted. Unprocessed pending bytes are deleted after the pending cap.
    report_worker_lease_seconds: int = Field(default=120, ge=5, le=3600)
    report_worker_max_attempts: int = Field(default=3, ge=1, le=20)
    report_worker_retry_seconds: int = Field(default=30, ge=1, le=3600)
    report_worker_poll_seconds: float = Field(default=1.0, gt=0, le=60)
    report_pending_cap_seconds: int = Field(default=24 * 3600, ge=60, le=7 * 24 * 3600)
    report_sweep_interval_seconds: int = Field(default=60, ge=1, le=3600)
    # Liveness for the worker, which serves no HTTP (WP-008-11): the processing loop
    # touches this file on every pass, and `python -m app.reports.worker --health` fails
    # when it is missing or older than the longest legitimate pass (see
    # Worker.heartbeat_max_age). Unset: no heartbeat (tests, --once).
    report_worker_heartbeat_file: Path | None = None

    # Interactive API docs load third-party browser assets, so they are off by default.
    # The OpenAPI document itself is always served at /api/v1/openapi.json.
    enable_api_docs: bool = False

    # Directory with the built frontend (frontend/dist). Unset: the API serves no UI.
    frontend_dist_dir: Path | None = None

    @field_validator("db_schema", "db_runtime_role", "db_worker_role")
    @classmethod
    def _identifier(cls, value: str) -> str:
        return validate_identifier(value)

    @field_validator("public_origin")
    @classmethod
    def _origin(cls, value: str) -> str:
        if not re.fullmatch(r"https?://[A-Za-z0-9.\-\[\]:]+", value):
            raise ValueError("must be scheme://host[:port] without a path")
        return value

    @model_validator(mode="after")
    def _safe_session_settings(self) -> Settings:
        if self.environment == "production":
            if not self.session_cookie_secure:
                raise ValueError("AEGIS_SESSION_COOKIE_SECURE=false is not allowed in production")
            if self.dns_resolver == "fake":
                raise ValueError("AEGIS_DNS_RESOLVER=fake is not allowed in production")
            if self.report_intake_enabled:
                raise ValueError(
                    "AEGIS_REPORT_INTAKE_ENABLED=true is not allowed in production (DR-002 open)"
                )
            if self.password_hash_memory_kib < 19_456 or self.password_hash_time_cost < 2:
                # OWASP minimum for Argon2id: m=19 MiB, t=2.
                raise ValueError("Argon2id parameters below the production minimum")
        return self

    @model_validator(mode="after")
    def _password_file_exists(self) -> Settings:
        if self.db_password_file is not None and not self.db_password_file.is_file():
            raise ValueError(
                f"AEGIS_DB_PASSWORD_FILE does not point to a file: {self.db_password_file}"
            )
        return self

    @model_validator(mode="after")
    def _dns_servers_are_ip_addresses(self) -> Settings:
        import ipaddress

        for address in self.dns_resolver_ips():
            try:
                ipaddress.ip_address(address)
            except ValueError:
                raise ValueError("AEGIS_DNS_RESOLVER_ADDRESSES must list IP addresses") from None
        if self.dns_resolver == "servers" and not self.dns_resolver_ips():
            raise ValueError("AEGIS_DNS_RESOLVER=servers needs AEGIS_DNS_RESOLVER_ADDRESSES")
        return self

    @model_validator(mode="after")
    def _fake_dns_needs_records(self) -> Settings:
        if self.dns_resolver == "fake" and self.dns_fake_records_file is None:
            raise ValueError("AEGIS_DNS_RESOLVER=fake needs AEGIS_DNS_FAKE_RECORDS_FILE")
        return self

    def db_password(self) -> SecretStr | None:
        if self.db_password_file is None:
            return None
        return read_secret_file(self.db_password_file)

    def database_url(self) -> URL:
        password = self.db_password()
        return URL.create(
            drivername="postgresql+psycopg",
            username=self.db_user,
            password=password.get_secret_value() if password else None,
            host=self.db_host,
            port=self.db_port,
            database=self.db_name,
            query={"sslmode": self.db_sslmode},
        )

    def connect_args(self) -> dict[str, object]:
        return {
            "connect_timeout": self.db_connect_timeout_seconds,
            "application_name": "aegis",
            "options": (
                f"-c search_path={self.db_schema} "
                f"-c statement_timeout={self.db_statement_timeout_ms}"
            ),
        }


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
