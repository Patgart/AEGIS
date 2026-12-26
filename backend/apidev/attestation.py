# SPDX-License-Identifier: AGPL-3.0-only
"""Client-address attestation (ADR-034 D7) derived from the installer's rendering (DEC-074 D-5),
used by the DEC-083 candidate profile (``apidev.candidate_settings``) and the identity test
fixture (``aegis_identity_fixture``, which re-exports it). Not in the product image.

The inputs are what aegisctl renders for Caddy and passes unchanged to the app:
``AEGIS_PROXY_MODE``, ``AEGIS_CLIENT_TRUST`` (``none``, or ``relay`` only with validated
``AEGIS_RELAY_TRUSTED_CIDRS``) and those ranges. Nothing a client sends takes part, and an
explicit ``AEGIS_CLIENT_ADDRESS`` can only repeat the derived value: any other value refuses
start-up, so an override never establishes trust.

========== ============ =========== =====================================
proxy mode client trust relay ranges attestation
========== ============ =========== =====================================
integrated none         (none)      ``peer``
relay      relay        validated   ``relay-trusted``
relay      none         (none)      none: identity unavailable (fail closed)
any        (missing)    (any)       none: fail closed (``identity.boundary``)
anything else                        refused (``AttestationError``)
========== ============ =========== =====================================
"""

ATTESTED = {("integrated", "none"): "peer", ("relay", "relay"): "relay-trusted"}
UNATTESTED = {("relay", "none")}


class AttestationError(ValueError):
    """Inconsistent or missing installer inputs: the app must refuse start-up."""


def derive(
    proxy_mode: str | None, client_trust: str | None, relay_cidrs: str | None, explicit: str | None
) -> str | None:
    mode = proxy_mode or ""
    trust = client_trust or ""
    ranges = (relay_cidrs or "").strip()
    pair = (mode, trust)
    if not trust and not explicit:
        # Not rendered for this container (build-time schema_state, the migrate job): no
        # attestation. Identity then fails closed: ``identity.boundary.load`` refuses start-up
        # in integrated mode and reports identity unavailable in relay mode. The fixture and
        # candidate bundles always render it for the app (``${AEGIS_CLIENT_TRUST:?}``).
        return None
    if pair in ATTESTED:
        if trust == "relay" and not ranges:
            raise AttestationError("AEGIS_CLIENT_TRUST=relay without AEGIS_RELAY_TRUSTED_CIDRS")
        if trust == "none" and ranges:
            raise AttestationError("AEGIS_RELAY_TRUSTED_CIDRS set while AEGIS_CLIENT_TRUST=none")
        derived: str | None = ATTESTED[pair]
    elif pair in UNATTESTED:
        if ranges:
            raise AttestationError("AEGIS_RELAY_TRUSTED_CIDRS set while AEGIS_CLIENT_TRUST=none")
        derived = None
    else:
        raise AttestationError(
            f"AEGIS_PROXY_MODE={mode or '(missing)'} with AEGIS_CLIENT_TRUST={trust or '(missing)'}"
            " is not an installer rendering"
        )
    if explicit and explicit != derived:
        raise AttestationError(
            f"AEGIS_CLIENT_ADDRESS={explicit} differs from the installer-derived attestation "
            f"{derived or '(none)'}"
        )
    return derived
