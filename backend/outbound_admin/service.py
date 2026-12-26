# SPDX-License-Identifier: AGPL-3.0-only
"""Destination administration, credential binding and connector health (DEC-093, PO-030).

Every mutation runs in one transaction with its audit event. A refusal is audited in its
own transaction, so the record survives the rollback, and then the caller gets a closed code.
A database error is mapped to a closed code as well; no raw driver error leaves this module.
"""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, TypeVar

import psycopg
from psycopg import errors

from outbound.client import RULE_NAMES
from outbound.policy import IPNetwork
from outbound_admin.ports import Audit, Permissions, SecondFactor
from outbound_admin.rules import Verdict, classify_network
from outbound_seal.seal import KeySource, SealError
from outbound_seal.store import write_value

T = TypeVar("T")
Code = Literal[
    "not-permitted",
    "invalid-destination",
    "invalid-connector",
    "never-authorisable",
    "not-authorisable",
    "internal-needs-organisation-scope",
    "internal-needs-second-factor",
    "stale-version",
    "not-found",
    "already-exists",
    "already-bound",
    "already-revoked",
    "header-not-allowed",
    "invalid-reference",
    "invalid-status",
    "invalid-reason",
    "database-refused",
    "invalid-value",
    "data-key-unavailable",
    "not-bound",
    "not-attachable",
    "value-not-openable",
]
MANAGE_DESTINATIONS = "outbound.destinations.manage"
MANAGE_CREDENTIALS = "connector.credentials.manage"
ORGANISATION_AUTHORITY = "outbound.organisation.authority"
ALLOWED_HEADERS: frozenset[str] = frozenset({"Authorization", "X-Api-Key"})
HOST_RE = re.compile(r"^[a-z0-9.-]{1,253}$")
REFERENCE_RE = re.compile(r"^cred:[a-z0-9-]{1,64}/[a-z0-9-]{1,32}$")
CONNECTOR_RE = re.compile(r"^[a-z0-9-]{1,64}$")
PURPOSE_RE = re.compile(r"^[a-z0-9-]{1,32}$")
STATUSES: frozenset[str] = frozenset({"unknown", "available", "unavailable"})


class AdminError(Exception):
    def __init__(self, code: Code) -> None:
        super().__init__(code)
        self.code: Code = code


class _RefusalError(Exception):
    def __init__(self, code: Code, detail: dict[str, object], *, credential: bool = False) -> None:
        super().__init__(code)
        self.code = code
        self.detail = detail
        self.credential = credential


@dataclass(frozen=True)
class Destination:
    id: int
    host: str
    port: int
    scope: str
    cidrs: tuple[str, ...]
    enabled: bool
    version: int


@dataclass(frozen=True)
class Health:
    connector_id: str
    status: str
    reason: str
    last_success: datetime | None


@dataclass(frozen=True)
class PolicySnapshot:
    """The enabled destinations at one revision (F-143). Callers build a Policy from it."""

    revision: int
    allow: dict[str, frozenset[int]]
    authorised: dict[tuple[str, int], tuple[IPNetwork, ...]]


def _is_ip_literal(text: str) -> bool:
    try:
        ipaddress.ip_address(text)
    except ValueError:
        return False
    return True


def _one(row: tuple[int, ...] | None) -> int:
    if row is None:
        raise RuntimeError("insert returned no row")
    return int(row[0])


class Admin:
    def __init__(
        self,
        conn: psycopg.Connection,
        permissions: Permissions,
        second_factor: SecondFactor,
        audit: Audit,
        aegis_networks: Iterable[IPNetwork],
        keys: KeySource | None = None,
    ) -> None:
        self.conn = conn
        self._keys = keys  # the data ring's key source; the service holds no key of its own
        self.permissions = permissions
        self.second_factor = second_factor
        self.audit = audit
        self.aegis_networks = tuple(aegis_networks)  # required: AEGIS's own ranges (F-141)

    # ---- helpers -------------------------------------------------------------------------

    def _guarded(self, actor: str, fn: Callable[[], T]) -> T:
        try:
            with self.conn.transaction():
                return fn()
        except _RefusalError as refused:
            self._audit_refusal(actor, refused.code, refused.credential, refused.detail)
            raise AdminError(refused.code) from None
        except errors.UniqueViolation as clash:
            binding = clash.diag.table_name == "outbound_credential_binding"
            code: Code = "already-bound" if binding else "already-exists"
            self._audit_refusal(actor, code, binding, {})
            raise AdminError(code) from None
        except errors.InsufficientPrivilege:
            self._audit_refusal(actor, "not-permitted", False, {})
            raise AdminError("not-permitted") from None
        except errors.CheckViolation:
            self._audit_refusal(actor, "database-refused", False, {})
            raise AdminError("database-refused") from None

    def _audit_refusal(
        self, actor: str, code: Code, credential: bool, detail: dict[str, object]
    ) -> None:
        with self.conn.transaction():  # the refusal record survives the rollback
            self.audit.write(
                self.conn,
                actor,
                "credential-refused" if credential else "destination-refused",
                {"code": code, **detail},
            )

    def _permit(self, actor: str, permission: str) -> None:
        if not self.permissions.allowed(actor, permission):
            raise _RefusalError(
                "not-permitted",
                {"permission": permission},
                credential=permission == MANAGE_CREDENTIALS,
            )

    def _organisation_scope(self, actor: str, scope: str) -> None:
        """Organisation scope is an authority of its own, granted by the permission port,
        not a label the caller may set (F-140)."""
        if scope == "organisation" and not self.permissions.allowed(actor, ORGANISATION_AUTHORITY):
            raise _RefusalError("not-permitted", {"permission": ORGANISATION_AUTHORITY})

    def _check_cidrs(
        self, actor: str, host: str, port: int, cidrs: Iterable[str], scope: str, proof: str | None
    ) -> list[IPNetwork]:
        networks: list[IPNetwork] = []
        for text in cidrs:
            try:
                net = ipaddress.ip_network(text, strict=True)
            except ValueError:
                raise _RefusalError("not-authorisable", {"host": host, "port": port}) from None
            verdict = classify_network(net, self.aegis_networks)
            if verdict is Verdict.NEVER:
                raise _RefusalError(
                    "never-authorisable", {"host": host, "port": port, "cidr": text}
                )
            if verdict is Verdict.PUBLIC:
                raise _RefusalError("not-authorisable", {"host": host, "port": port, "cidr": text})
            # INTERNAL: organisation scope, a fresh second factor, and its own audit event.
            if scope != "organisation":
                raise _RefusalError(
                    "internal-needs-organisation-scope", {"host": host, "port": port}
                )
            if not self.permissions.allowed(actor, ORGANISATION_AUTHORITY):
                raise _RefusalError("not-permitted", {"permission": ORGANISATION_AUTHORITY})
            if not self.second_factor.verify(actor, proof):
                raise _RefusalError("internal-needs-second-factor", {"host": host, "port": port})
            networks.append(net)
        return networks

    def _load(self, destination_id: int, *, lock: bool) -> Destination:
        select = (
            "SELECT id, host, port, scope, authorised_cidrs::text[], enabled, version"
            " FROM outbound_destination WHERE id = %s"
        )
        query = select + " FOR UPDATE" if lock else select
        row = self.conn.execute(query, (destination_id,)).fetchone()
        if row is None:
            raise _RefusalError("not-found", {"destination_id": destination_id})
        return Destination(row[0], row[1], row[2], row[3], tuple(row[4]), row[5], row[6])

    # ---- destinations --------------------------------------------------------------------

    def add_destination(
        self,
        actor: str,
        host: str,
        port: int,
        *,
        scope: Literal["system", "organisation"] = "system",
        cidrs: Iterable[str] = (),
        proof: str | None = None,
    ) -> int:
        host = host.lower().rstrip(".")
        cidrs = list(cidrs)

        def run() -> int:
            self._permit(actor, MANAGE_DESTINATIONS)
            if not HOST_RE.fullmatch(host) or _is_ip_literal(host) or not 0 < port < 65536:
                raise _RefusalError("invalid-destination", {"host": host, "port": port})
            self._organisation_scope(actor, scope)
            networks = self._check_cidrs(actor, host, port, cidrs, scope, proof)
            row = self.conn.execute(
                "INSERT INTO outbound_destination (host, port, scope, authorised_cidrs, updated_by)"
                " VALUES (%s, %s, %s, %s::cidr[], %s) RETURNING id",
                (host, port, scope, [str(n) for n in networks], actor),
            ).fetchone()
            new_id = _one(row)
            self.audit.write(
                self.conn, actor, "destination-added", {"host": host, "port": port, "id": new_id}
            )
            if networks:
                self.audit.write(
                    self.conn,
                    actor,
                    "destination-internal-authorised",
                    {"host": host, "port": port, "ranges": len(networks)},
                )
            return new_id

        return self._guarded(actor, run)

    def change_destination(
        self,
        actor: str,
        destination_id: int,
        expected_version: int,
        *,
        cidrs: Iterable[str] | None = None,
        enabled: bool | None = None,
        scope: Literal["system", "organisation"] | None = None,
        proof: str | None = None,
    ) -> int:
        def run() -> int:
            self._permit(actor, MANAGE_DESTINATIONS)
            current = self._load(destination_id, lock=True)
            if current.version != expected_version:
                raise _RefusalError("stale-version", {"destination_id": destination_id})
            old_networks = [ipaddress.ip_network(c) for c in current.cidrs]
            new_scope = scope if scope is not None else current.scope
            reenable = enabled is True and not current.enabled
            authorise = cidrs is not None or scope is not None or reenable
            if authorise:
                self._organisation_scope(actor, new_scope)
                new_cidrs = list(cidrs) if cidrs is not None else list(current.cidrs)
                networks = self._check_cidrs(
                    actor, current.host, current.port, new_cidrs, new_scope, proof
                )
            else:
                # A disable changes no authorisation, so it needs neither authority nor a factor.
                networks = old_networks
            new_enabled = current.enabled if enabled is None else enabled
            self.conn.execute(
                "UPDATE outbound_destination SET authorised_cidrs = %s::cidr[], enabled = %s,"
                " scope = %s, version = version + 1, updated_by = %s, updated_at = now()"
                " WHERE id = %s",
                ([str(n) for n in networks], new_enabled, new_scope, actor, destination_id),
            )
            self.audit.write(
                self.conn,
                actor,
                "destination-changed",
                {
                    "id": destination_id,
                    "host": current.host,
                    "port": current.port,
                    "enabled": new_enabled,
                },
            )
            if networks and (reenable or networks != old_networks):
                self.audit.write(
                    self.conn,
                    actor,
                    "destination-internal-authorised",
                    {"host": current.host, "port": current.port, "ranges": len(networks)},
                )
            return current.version + 1

        return self._guarded(actor, run)

    def remove_destination(self, actor: str, destination_id: int, expected_version: int) -> None:
        """Disables the destination. The row stays, so existing bindings keep their meaning."""

        def run() -> None:
            self._permit(actor, MANAGE_DESTINATIONS)
            current = self._load(destination_id, lock=True)
            if current.version != expected_version:
                raise _RefusalError("stale-version", {"destination_id": destination_id})
            self.conn.execute(
                "UPDATE outbound_destination SET enabled = false, version = version + 1,"
                " updated_by = %s, updated_at = now() WHERE id = %s",
                (actor, destination_id),
            )
            self.audit.write(
                self.conn,
                actor,
                "destination-removed",
                {"id": destination_id, "host": current.host, "port": current.port},
            )

        self._guarded(actor, run)

    def destination(self, destination_id: int) -> Destination:
        try:
            return self._load(destination_id, lock=False)
        except _RefusalError:
            raise AdminError("not-found") from None

    def policy_snapshot(self) -> PolicySnapshot:
        """Reads the enabled destinations in one REPEATABLE READ snapshot, with the revision
        that the trigger bumped for the last change (F-143)."""
        with self.conn.transaction():
            self.conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            revision = self.conn.execute(
                "SELECT revision FROM outbound_policy_state WHERE id = 1"
            ).fetchone()
            rows = self.conn.execute(
                "SELECT host, port, authorised_cidrs::text[] FROM outbound_destination"
                " WHERE enabled ORDER BY id"
            ).fetchall()
        if revision is None:
            raise RuntimeError("policy state row is missing")
        allow: dict[str, set[int]] = {}
        authorised: dict[tuple[str, int], list[IPNetwork]] = {}
        for host, port, cidrs in rows:
            allow.setdefault(host, set()).add(int(port))
            for text in cidrs:
                authorised.setdefault((host, int(port)), []).append(ipaddress.ip_network(text))
        return PolicySnapshot(
            int(revision[0]),
            {host: frozenset(ports) for host, ports in allow.items()},
            {key: tuple(nets) for key, nets in authorised.items()},
        )

    # ---- credential binding (references only; no value ever reaches this module) ---------

    def bind_credential(
        self,
        actor: str,
        connector_id: str,
        purpose: str,
        destination_id: int,
        header_name: str,
        reference: str,
    ) -> int:
        def run() -> int:
            self._permit(actor, MANAGE_CREDENTIALS)
            if not CONNECTOR_RE.fullmatch(connector_id) or not PURPOSE_RE.fullmatch(purpose):
                raise _RefusalError(
                    "invalid-reference",
                    {"connector_id": connector_id, "reference": reference},
                    credential=True,
                )
            if header_name not in ALLOWED_HEADERS:
                raise _RefusalError("header-not-allowed", {"reference": reference}, credential=True)
            if not REFERENCE_RE.fullmatch(reference) or not reference.startswith(
                f"cred:{connector_id}/"
            ):
                # A reference names one connector only (F-143).
                raise _RefusalError("invalid-reference", {"reference": reference}, credential=True)
            dest = self._load(destination_id, lock=True)
            if not dest.enabled:
                raise _RefusalError(
                    "not-found",
                    {"destination_id": destination_id, "reference": reference},
                    credential=True,
                )
            row = self.conn.execute(
                "INSERT INTO outbound_credential_binding"
                " (connector_id, purpose, destination_id, header_name, reference, created_by)"
                " VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
                (connector_id, purpose, destination_id, header_name, reference, actor),
            ).fetchone()
            binding_id = _one(row)
            self.audit.write(
                self.conn,
                actor,
                "credential-bound",
                {
                    "binding_id": binding_id,
                    "connector_id": connector_id,
                    "destination_id": destination_id,
                    "reference": reference,
                },
            )
            return binding_id

        return self._guarded(actor, run)

    def put_credential_value(self, actor: str, binding_id: int, value: bytes) -> None:
        """Seals a value for a live binding (DEC-098). Permission, refusal and the
        credential-value-set event share the transaction; no value reaches an audit record."""

        def run() -> None:
            self._permit(actor, MANAGE_CREDENTIALS)
            if self._keys is None:
                raise _RefusalError(
                    "data-key-unavailable", {"binding_id": binding_id}, credential=True
                )
            try:
                reference, key_id = write_value(self.conn, self._keys, actor, binding_id, value)
            except SealError as refused:
                raise _RefusalError(
                    refused.code, {"binding_id": binding_id}, credential=True
                ) from None
            self.audit.write(
                self.conn,
                actor,
                "credential-value-set",
                {"binding_id": binding_id, "reference": reference, "key_id": key_id},
            )

        self._guarded(actor, run)

    def revoke_binding(self, actor: str, binding_id: int) -> None:
        """Revocation is final: the database refuses a binding that becomes live again."""

        def run() -> None:
            self._permit(actor, MANAGE_CREDENTIALS)
            row = self.conn.execute(
                "SELECT connector_id, reference, revoked FROM outbound_credential_binding"
                " WHERE id = %s FOR UPDATE",
                (binding_id,),
            ).fetchone()
            if row is None:
                raise _RefusalError("not-found", {"binding_id": binding_id}, credential=True)
            if row[2]:
                raise _RefusalError(
                    "already-revoked",
                    {"binding_id": binding_id, "reference": row[1]},
                    credential=True,
                )
            self.conn.execute(
                "UPDATE outbound_credential_binding SET revoked = true WHERE id = %s",
                (binding_id,),
            )
            self.audit.write(
                self.conn,
                actor,
                "credential-revoked",
                {"binding_id": binding_id, "connector_id": row[0], "reference": row[1]},
            )

        self._guarded(actor, run)

    def may_attach(self, connector_id: str, host: str, port: int, reference: str) -> bool:
        """The host's check before it attaches a credential: same connector, same destination,
        not revoked, destination enabled. Pure read; the job summary is audited (D10)."""
        row = self.conn.execute(
            "SELECT 1 FROM outbound_credential_binding b"
            " JOIN outbound_destination d ON d.id = b.destination_id"
            " WHERE b.reference = %s AND b.connector_id = %s AND d.host = %s AND d.port = %s"
            " AND NOT b.revoked AND d.enabled",
            (reference, connector_id, host.lower().rstrip("."), port),
        ).fetchone()
        return row is not None

    def record_job_summary(
        self, actor: str, connector_id: str, reference: str, used: int, refused: int
    ) -> None:
        """One audit event per job and credential, with counts (DEC-093 D10)."""

        def run() -> None:
            self._permit(actor, MANAGE_CREDENTIALS)
            self.audit.write(
                self.conn,
                actor,
                "credential-job-summary",
                {
                    "connector_id": connector_id,
                    "reference": reference,
                    "used": used,
                    "refused": refused,
                },
            )

        self._guarded(actor, run)

    # ---- connector health (NFR-019) -----------------------------------------------------

    def record_health(self, connector_id: str, status: str, reason: str, now: datetime) -> Health:
        """Keeps the last success. A success clears the reason; a failure keeps the success time."""
        if not CONNECTOR_RE.fullmatch(connector_id):
            raise AdminError("invalid-connector")
        if status not in STATUSES:
            raise AdminError("invalid-status")
        if reason and reason not in RULE_NAMES:
            raise AdminError("invalid-reason")
        if status == "available":
            reason = ""
        try:
            row = self.conn.execute(
                "INSERT INTO outbound_health"
                " (connector_id, status, reason, last_success, last_attempt)"
                " VALUES (%s, %s, %s, CASE WHEN %s = 'available' THEN %s END, %s)"
                " ON CONFLICT (connector_id) DO UPDATE SET status = EXCLUDED.status,"
                " reason = EXCLUDED.reason, last_attempt = EXCLUDED.last_attempt,"
                " last_success = CASE WHEN EXCLUDED.status = 'available'"
                " THEN EXCLUDED.last_attempt ELSE outbound_health.last_success END"
                " RETURNING connector_id, status, reason, last_success",
                (connector_id, status, reason, status, now, now),
            ).fetchone()
        except errors.CheckViolation:
            raise AdminError("database-refused") from None
        except errors.InsufficientPrivilege:
            raise AdminError("not-permitted") from None
        if row is None:
            raise RuntimeError("upsert returned no row")
        return Health(row[0], row[1], row[2], row[3])
