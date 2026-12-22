# SPDX-License-Identifier: AGPL-3.0-only
"""Internal identity views of increments I1 and I2 (contract revision 6 draft, not locked).

Registered only in the development URL configuration ``apidev.identity_urls``; the product
``aegis.urls`` does not route to them (COORD-20261221-PO-001, PO-004).

- I1: ``getSetupState``.
- I2: ``getAuthCsrf``, ``verifySetupToken``, ``completeSetup``, ``createSession``,
  ``verifySessionSecondFactor``, ``startTotpEnrolment``, ``confirmTotpEnrolment``,
  ``getCurrentSession`` and ``deleteSession``.

Order for every unsafe operation (ADR-014): for session operations, session resolution
(401 ``unauthenticated``), then CSRF (403 ``csrf-failed``), then the JSON body media type
(415); for pre-authentication operations CSRF comes first. Then body validation (400),
admission (429, ADR-034 D6) and verification. Every response is ``no-store``.

Server-held state lives only in the session (database sessions, cookie
``__Host-aegis_session``): the setup context (token version, expiry and the new TOTP secret,
sealed with the key ring), the password-verified context's ID, and after sign-in the Django
user and the registry row (``SessionRecord``). None of it is sent to the client beyond the
draft's response members.

Client address and source policy (I3b, ADR-034 D7/D8, ``identity.boundary``): the client
address is only Caddy's ``X-Aegis-Client-Ip``. One valid address is required on every
operation that verifies credentials or uses a session, with or without a source policy
(F-057): a missing or invalid value is 400 where the draft declares it (setup, sign-in,
second factor, TOTP confirmation), 403 ``source-not-allowed`` for ``startTotpEnrolment`` and
401 for ``getCurrentSession`` (revision 5). With ``AEGIS_ADMIN_SOURCE_CIDRS`` set, an address
outside it gets 403 ``source-not-allowed`` before admission and before any credential is
read, on every operation that verifies credentials or uses a session's administrator
capability: setup token and completion, both sign-in steps, TOTP re-enrolment start and
confirmation; a session used from an outside address is not authenticated there
(``getCurrentSession`` 401, revision 5).
Sign-out (``deleteSession``) is never refused: it only removes privilege.

Session activity (F-056): resolving a session only validates it. Its idle timeout is extended
(``signin.record_activity``) only after authentication, CSRF, the body and the address
boundary have admitted the request, so no request refused there keeps a session alive. An
admitted request of an authorised caller is activity even when the operation then refuses it
(429 admission, 400 wrong code), and activity never moves the absolute expiry (DEC-029 D5/D8,
COORD-20261221-PO-012; ``identity_tests/test_activity_definition.py``).

Relay mode without the client-address attestation (D7, DEC-029): the handlers of the operations
that verify credentials or use a session are not invoked and answer a fixed 503
``identity-unavailable`` (setup token and completion, both sign-in steps, re-enrolment start and
confirmation); ``getCurrentSession`` answers 401 (revision 5). ``deleteSession`` still signs out,
and ``getAuthCsrf`` and ``getSetupState``, which verify nothing, still answer (the draft
declares no 503 for them). Readiness reports the reason.
"""

from __future__ import annotations

import re
import secrets
from collections.abc import Callable
from datetime import datetime
from typing import Any

from django.contrib.auth import login
from django.http import HttpRequest
from django.middleware.csrf import get_token, rotate_token
from rest_framework.exceptions import NotAuthenticated
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response

from aegis.api.boundary import ProtectedAPIView, enforce_json_body, enforce_unsafe_request
from aegis.api.problems import CHALLENGE, PROBLEM_MEDIA_TYPE, FieldError, ProblemError
from aegis.api.request_id import request_id_of
from identity import admission, boundary, clock, edge, enrolment, keyring, signin, totp
from identity.enrolment import Origin, SetupContext
from identity.models import Account, PendingSecondFactor, SessionLevel, SessionRecord, TotpDevice
from identity.problems import (
    IdentityProblemError,
    identity_unavailable,
    invalid_credentials,
    setup_refused,
    source_not_allowed,
    too_many_attempts,
)

SETUP_UNAVAILABLE_TITLE = "Setup is not available"
SETUP_KEY = "identity.setup"
PENDING_KEY = "identity.pending"
LEVEL_KEY = "identity.level"
SETUP_TOTP_PURPOSE = "setup-totp"
MODEL_BACKEND = "django.contrib.auth.backends.ModelBackend"
_CODE = re.compile(r"^[0-9]{6}$")


def iso(moment: datetime) -> str:
    return moment.isoformat().replace("+00:00", "Z")


# --- request bodies (closed, as the draft's request schemas) -------------------------------

Check = Callable[[Any], bool]


def _string(min_len: int, max_len: int, pattern: str | None = None) -> Check:
    compiled = re.compile(pattern) if pattern else None

    def check(value: Any) -> bool:
        return (
            isinstance(value, str)
            and min_len <= len(value) <= max_len
            and (compiled is None or compiled.fullmatch(value) is not None)
        )

    return check


SETUP_TOKEN_BODY = {
    "token": _string(enrolment.TOKEN_MIN_LENGTH, enrolment.TOKEN_MAX_LENGTH),
}
COMPLETE_SETUP_BODY = {
    "username": _string(1, enrolment.USERNAME_MAX_LENGTH, enrolment.USERNAME_INPUT_PATTERN),
    "display_name": _string(1, enrolment.DISPLAY_NAME_MAX_LENGTH),
    "password": _string(enrolment.PASSWORD_MIN_LENGTH, enrolment.PASSWORD_MAX_LENGTH),
    "totp_code": _string(6, 6, _CODE.pattern),
}
CREATE_SESSION_BODY = {
    "username": _string(1, enrolment.USERNAME_MAX_LENGTH),
    "password": _string(1, enrolment.PASSWORD_MAX_LENGTH),
}
SECOND_FACTOR_BODY = {
    "totp_code": _string(6, 6, _CODE.pattern),
    "recovery_code": _string(16, 32),
}
TOTP_CONFIRM_BODY = {"totp_code": _string(6, 6, _CODE.pattern)}


def _invalid(errors: list[FieldError]) -> ProblemError:
    return ProblemError(400, "validation-error", "One or more fields are not valid.", errors)


def parse_body(
    request: Request, fields: dict[str, Check], *, required: tuple[str, ...]
) -> dict[str, str]:
    data = request.data
    if not isinstance(data, dict):
        raise _invalid([FieldError("#", "invalid-type", "The body must be a JSON object.")])
    errors = [
        FieldError(f"#/{name}", "unknown-field", "This field is not allowed.")
        for name in sorted(set(data) - set(fields))
    ]
    errors += [
        FieldError(f"#/{name}", "required", "This field is required.")
        for name in required
        if name not in data
    ]
    errors += [
        FieldError(f"#/{name}", "invalid", "This value is not valid.")
        for name, check in fields.items()
        if name in data and not check(data[name])
    ]
    if errors:
        raise _invalid(errors)
    return {name: data[name] for name in fields if name in data}


# --- shared pieces -------------------------------------------------------------------------


def request_address(request: Request) -> str | None:
    """The one valid client address of the request (D7), or None.

    Required independently of the optional source policy (F-057): None for a missing, empty,
    repeated, padded, zone-scoped or otherwise invalid ``X-Aegis-Client-Ip``, also when no
    ``AEGIS_ADMIN_SOURCE_CIDRS`` is set.
    """
    meta = request._request.META
    if not edge.peer_matches(meta.get("REMOTE_ADDR"), boundary.current().peers):
        return None  # D7: never trust the header from another peer (fail closed)
    address = boundary.client_address(meta)
    if address is None:
        return None
    try:
        admission.address_key(address)
    except admission.InvalidAddressError:
        return None
    return address


def permitted_address(request: Request) -> str | None:
    """A valid client address inside the source policy (D7 then D8), or None."""
    address = request_address(request)
    if address is None or not boundary.source_allowed(boundary.current(), address):
        return None
    return address


def client_address(request: Request) -> str:
    """The client address for an operation that needs it for admission.

    400 when it is missing or invalid, 403 ``source-not-allowed`` when it is outside
    ``AEGIS_ADMIN_SOURCE_CIDRS``. Both come before admission and before any credential is read.
    """
    address = request_address(request)
    if address is None:
        raise ProblemError(400, "validation-error", "The client address is not available.")
    if not boundary.source_allowed(boundary.current(), address):
        raise source_not_allowed()
    return address


def require_allowed_source(request: Request) -> str:
    """D7/D8 for ``startTotpEnrolment``, whose draft declares no 400: a missing or invalid
    address is refused like an address outside the policy (403, fail closed), with or without
    a policy (F-057)."""
    address = permitted_address(request)
    if address is None:
        raise source_not_allowed()
    return address


def event_address(request: Request) -> str | None:
    """The client address for an event where none is required (sign-out); None if unknown
    or not from the configured Caddy peer."""
    meta = request._request.META
    if not edge.peer_matches(meta.get("REMOTE_ADDR"), boundary.current().peers):
        return None
    return boundary.client_address(meta)


def origin_of(request: Request, address: str | None) -> Origin:
    return Origin("anonymous", address, request_id_of(request._request))


def agent_class(request: Request) -> str:
    agent = request._request.META.get("HTTP_USER_AGENT", "")
    return "browser" if agent.startswith("Mozilla/") else ("other" if agent else "")


def principal(account: Account) -> dict[str, str]:
    return {"id": str(account.id), "display_name": account.display_name, "kind": "user"}


def session_body(request: HttpRequest, record: SessionRecord) -> dict[str, Any]:
    return {
        "principal": principal(record.account),
        "csrf_token": get_token(request),
        "expires_at": iso(signin.expires_at(record)),
    }


def start_session(
    request: Request, account: Account, level: str, now: datetime, address: str
) -> SessionRecord:
    """Rotate the session key and the CSRF token, sign the account in and register it."""
    django_request: HttpRequest = request._request
    session = django_request.session
    for key in (SETUP_KEY, PENDING_KEY, LEVEL_KEY):
        session.pop(key, None)
    login(django_request, account, backend=MODEL_BACKEND)  # cycles the key, rotates CSRF
    session[LEVEL_KEY] = level
    session.save()
    return signin.register_session(
        account,
        session.session_key or "",
        level,
        now=now,
        address=address,
        agent=agent_class(request),
    )


def current_record(request: Request, now: datetime) -> SessionRecord | None:
    session = request._request.session
    return signin.resolve(session.session_key, session.get("_auth_user_id"), now)


#: What an operation does while identity is unavailable (relay without attestation, D7).
UNAVAILABLE = "identity-unavailable"
UNAUTHENTICATED = "unauthenticated"
INVOKE = "invoke"


class IdentityView(ProtectedAPIView):
    """No DRF authentication: each operation resolves the session itself, in ADR-014 order."""

    authentication_classes = ()
    permission_classes = (AllowAny,)
    #: Per method; default: fixed 503 ``identity-unavailable`` without invoking the handler.
    when_unavailable: dict[str, str] = {}  # noqa: RUF012 - read-only class constant

    def initial(self, request: Request, *args: Any, **kwargs: Any) -> None:
        super().initial(request, *args, **kwargs)
        method = (request.method or "").lower()
        if method not in self.http_method_names or not hasattr(self, method):
            return  # no handler: DRF answers 405 as before
        current = boundary.current()
        # D7 (PO-021): identity available and the request from the configured Caddy peer;
        # otherwise the same fixed answers as unavailable identity, and the header is not read.
        if current.available and boundary.peer_verified(current, request._request.META):
            return
        action = self.when_unavailable.get(request.method or "", UNAVAILABLE)
        if action == UNAUTHENTICATED:
            raise NotAuthenticated
        if action == UNAVAILABLE:
            raise identity_unavailable()

    def handle_exception(self, exc: Exception) -> Response:
        if isinstance(exc, IdentityProblemError):
            headers: dict[str, str] = {}
            if exc.status_code == 401:
                headers["WWW-Authenticate"] = CHALLENGE
            if exc.retry_after is not None:
                headers["Retry-After"] = str(exc.retry_after)
            body = {
                "type": f"urn:aegis:problem:{exc.problem_code}",
                "title": str(exc.detail),
                "status": exc.status_code,
                "code": exc.problem_code,
                "request_id": request_id_of(self.request._request),
            }
            response = Response(body, status=exc.status_code, headers=headers)
            response.content_type = PROBLEM_MEDIA_TYPE
            response.exception = True
            return response
        return super().handle_exception(exc)

    @staticmethod
    def pre_auth_checks(request: Request) -> None:
        enforce_unsafe_request(request)
        enforce_json_body(request)

    @staticmethod
    def require_session(request: Request, now: datetime, *levels: str) -> SessionRecord:
        record = current_record(request, now)
        if record is None or record.level not in levels:
            raise NotAuthenticated
        enforce_unsafe_request(request)
        enforce_json_body(request)
        return record


def _admitted(fn: Callable[[], Any]) -> Any:
    try:
        return fn()
    except admission.TooManyAttemptsError as exc:
        raise too_many_attempts(exc.retry_after) from None


# --- I1 ------------------------------------------------------------------------------------


class SetupStateView(IdentityView):
    when_unavailable = {"GET": INVOKE}  # noqa: RUF012 - reads state only, verifies nothing

    def get(self, request: Request) -> Response:
        if enrolment.state() == "open":
            return Response({"state": "open"})
        response = Response(
            {
                "type": "urn:aegis:problem:setup-unavailable",
                "title": SETUP_UNAVAILABLE_TITLE,
                "status": 404,
                "code": "setup-unavailable",
                "request_id": request_id_of(request._request),
            },
            status=404,
        )
        response.content_type = PROBLEM_MEDIA_TYPE
        return response


# --- I2 ------------------------------------------------------------------------------------


class AuthCsrfView(IdentityView):
    """``getAuthCsrf``: the CSRF token before sign-in (login CSRF, ADR-014)."""

    when_unavailable = {"GET": INVOKE}  # noqa: RUF012 - issues a CSRF token only

    def get(self, request: Request) -> Response:
        return Response({"csrf_token": get_token(request._request)})


class SetupTokenView(IdentityView):
    """``verifySetupToken``: the token's only submission; stores the setup context."""

    def post(self, request: Request) -> Response:
        self.pre_auth_checks(request)
        body = parse_body(request, SETUP_TOKEN_BODY, required=("token",))
        address = client_address(request)
        now = clock.now()
        _admitted(lambda: admission.admit_address(address, now))
        try:
            context = enrolment.begin_setup(body["token"], clock=lambda: now)
        except enrolment.SetupUnavailableError:
            raise setup_refused() from None
        try:
            ring = keyring.load()
        except keyring.KeyRingUnavailableError:
            raise identity_unavailable() from None
        secret = totp.new_secret()
        nonce = secrets.token_hex(16)
        owner = f"setup:{context.token_version}:{nonce}"
        _, sealed = keyring.seal(ring, SETUP_TOTP_PURPOSE, owner, secret)
        session = request._request.session
        session.cycle_key()
        rotate_token(request._request)
        for key in (PENDING_KEY, LEVEL_KEY):
            session.pop(key, None)
        session[SETUP_KEY] = {
            "token_version": context.token_version,
            "expires_at": iso(context.expires_at),
            "nonce": nonce,
            "sealed_totp": sealed,
        }
        return Response(
            {
                "context_expires_at": iso(context.expires_at),
                "totp": {
                    "secret": totp.secret_text(secret),
                    "uri": totp.provisioning_uri(secret, "setup"),
                },
            }
        )


class SetupSecondFactor:
    """The production second-factor step of completion (D4): the TOTP device confirmed by the
    setup code, sealed for the new account, and 10 recovery codes."""

    def __init__(self, ring: keyring.KeyRing, secret: bytes, step: int, now: datetime) -> None:
        self.ring = ring
        self.secret = secret
        self.step = step
        self.now = now
        self.codes: list[str] = []

    def provision(self, account: Account) -> None:
        key_id, sealed = keyring.seal(self.ring, signin.TOTP_PURPOSE, str(account.id), self.secret)
        TotpDevice.objects.create(
            account=account,
            state="active",
            key_id=key_id,
            sealed_secret=sealed,
            last_step=self.step,
            created_at=self.now,
            confirmed_at=self.now,
        )
        self.codes = signin.provision_recovery_codes(self.ring, account, self.now)


class SetupCompleteView(IdentityView):
    """``completeSetup``: the first administrator from the server-held setup context."""

    def post(self, request: Request) -> Response:
        self.pre_auth_checks(request)
        body = parse_body(
            request,
            COMPLETE_SETUP_BODY,
            required=("username", "display_name", "password", "totp_code"),
        )
        address = client_address(request)
        now = clock.now()
        _admitted(lambda: admission.admit_address(address, now))
        stored = request._request.session.get(SETUP_KEY)
        if not isinstance(stored, dict):
            raise setup_refused()
        context = SetupContext(
            int(stored["token_version"]), datetime.fromisoformat(stored["expires_at"])
        )
        try:
            ring = keyring.load()
            secret = keyring.open_sealed(
                ring,
                SETUP_TOTP_PURPOSE,
                f"setup:{context.token_version}:{stored['nonce']}",
                stored["sealed_totp"],
            )
        except keyring.KeyRingUnavailableError:
            raise identity_unavailable() from None
        step = totp.matching_step(secret, body["totp_code"], now, None)
        if step is None:
            raise _invalid(
                [FieldError("#/totp_code", "totp-code-invalid", "The code is not valid.")]
            )
        second_factor = SetupSecondFactor(ring, secret, step, now)
        origin = origin_of(request, address)
        try:
            account = enrolment.complete(
                context,
                username=body["username"],
                display_name=body["display_name"],
                password=body["password"],
                second_factor=second_factor,
                clock=lambda: now,
                origin=origin,
            )
        except enrolment.InvalidInputError as exc:
            raise _invalid(
                [
                    FieldError(
                        f"#/{exc.field}", code.replace("_", "-"), "Not accepted by the policy."
                    )
                    for code in exc.codes
                ]
            ) from None
        except enrolment.SetupUnavailableError:
            raise setup_refused() from None
        record = start_session(request, account, SessionLevel.AUTHENTICATED, now, address)
        return Response(
            {
                "session": session_body(request._request, record),
                "recovery_codes": second_factor.codes,
            },
            status=201,
        )


class SessionView(IdentityView):
    """``getCurrentSession``, ``createSession`` (first sign-in step) and ``deleteSession``."""

    when_unavailable = {"GET": UNAUTHENTICATED, "DELETE": INVOKE}  # noqa: RUF012

    def get(self, request: Request) -> Response:
        now = clock.now()
        record = current_record(request, now)
        if record is None or record.level != SessionLevel.AUTHENTICATED:
            raise NotAuthenticated
        if permitted_address(request) is None:
            # Revision 5 declares no 403 here: a missing or invalid address (F-057) or one
            # outside the policy (D8) is not authenticated there; nothing is recorded (F-056).
            raise NotAuthenticated
        signin.record_activity(record, now)
        return Response(session_body(request._request, record))

    def post(self, request: Request) -> Response:
        self.pre_auth_checks(request)
        body = parse_body(request, CREATE_SESSION_BODY, required=("username", "password"))
        address = client_address(request)
        now = clock.now()
        origin = origin_of(request, address)
        try:
            pending = _admitted(
                lambda: signin.password_step(
                    body["username"],
                    body["password"],
                    address=address,
                    clock=lambda: now,
                    origin=origin,
                )
            )
        except signin.InvalidCredentialsError:
            raise invalid_credentials() from None
        except signin.IdentityUnavailableError:
            raise identity_unavailable() from None
        django_request = request._request
        previous = current_record(request, now)
        if previous is not None:
            signin.sign_out(previous, clock=lambda: now, origin=origin)
            django_request.session.flush()
        session = django_request.session
        for key in (SETUP_KEY, LEVEL_KEY):
            session.pop(key, None)
        session.cycle_key()
        rotate_token(django_request)
        session[PENDING_KEY] = str(pending.id)
        return Response({"next": "second_factor", "expires_at": iso(pending.expires_at)})

    def delete(self, request: Request) -> Response:
        self.pre_auth_checks(request)
        now = clock.now()
        django_request = request._request
        record = current_record(request, now)
        signin.sign_out(
            record,
            clock=lambda: now,
            origin=origin_of(request, event_address(request)),
        )
        pending = django_request.session.get(PENDING_KEY)
        if pending:
            PendingSecondFactor.objects.filter(id=pending).delete()
        django_request.session.flush()
        return Response(status=204)


class SecondFactorView(IdentityView):
    """``verifySessionSecondFactor``: TOTP code or recovery code on the password-verified
    context; a TOTP code signs in, a recovery code restricts the session to re-enrolment."""

    def post(self, request: Request) -> Response:
        self.pre_auth_checks(request)
        body = parse_body(request, SECOND_FACTOR_BODY, required=())
        if len(body) != 1:
            raise _invalid(
                [FieldError("#", "one-of", "Send exactly one of totp_code and recovery_code.")]
            )
        address = client_address(request)
        now = clock.now()
        django_request = request._request
        context_id = django_request.session.get(PENDING_KEY)
        if not context_id:
            raise invalid_credentials()
        origin = origin_of(request, address)
        records: list[SessionRecord] = []

        def create_session(verified: signin.Verified) -> None:
            records.append(start_session(request, verified.account, verified.level, now, address))

        try:
            verified = _admitted(
                lambda: signin.second_factor_step(
                    context_id,
                    totp_code=body.get("totp_code"),
                    recovery_code=body.get("recovery_code"),
                    address=address,
                    clock=lambda: now,
                    origin=origin,
                    create_session=create_session,
                )
            )
        except signin.InvalidCredentialsError:
            if not PendingSecondFactor.objects.filter(id=context_id).exists():
                django_request.session.pop(PENDING_KEY, None)
            raise invalid_credentials() from None
        except signin.IdentityUnavailableError:
            raise identity_unavailable() from None
        if verified.level == SessionLevel.RESTRICTED_RECOVERY:
            return Response({"next": "enrol_totp"})
        return Response({"next": "done", "session": session_body(django_request, records[0])})


class TotpEnrolmentView(IdentityView):
    """``startTotpEnrolment``: a new secret, shown once; the current device stays valid."""

    def post(self, request: Request) -> Response:
        now = clock.now()
        record = self.require_session(
            request, now, SessionLevel.AUTHENTICATED, SessionLevel.RESTRICTED_RECOVERY
        )
        require_allowed_source(request)
        signin.record_activity(record, now)
        try:
            new = signin.start_totp_enrolment(record, now=now)
        except signin.IdentityUnavailableError:
            raise identity_unavailable() from None
        except signin.SessionRevokedError:
            raise NotAuthenticated from None
        return Response({"secret": new.secret, "uri": new.uri})


class TotpConfirmView(IdentityView):
    """``confirmTotpEnrolment``: replace the device and the recovery codes, lift the
    restriction, revoke the account's other sessions, rotate this session."""

    def post(self, request: Request) -> Response:
        now = clock.now()
        record = self.require_session(
            request, now, SessionLevel.AUTHENTICATED, SessionLevel.RESTRICTED_RECOVERY
        )
        body = parse_body(request, TOTP_CONFIRM_BODY, required=("totp_code",))
        address = client_address(request)
        # Activity before admission and code check: a 429 or a wrong code by this authorised
        # caller still counts (DEC-029 D5/D8); the absolute expiry is never extended.
        signin.record_activity(record, now)
        django_request = request._request

        def rotate() -> str:
            django_request.session.cycle_key()
            rotate_token(django_request)
            django_request.session[LEVEL_KEY] = SessionLevel.AUTHENTICATED.value
            django_request.session.save()
            return django_request.session.session_key or ""

        try:
            codes = _admitted(
                lambda: signin.confirm_totp_enrolment(
                    record,
                    body["totp_code"],
                    address=address,
                    clock=lambda: now,
                    origin=origin_of(request, address),
                    rotate_session=rotate,
                )
            )
        except signin.CodeRefusedError:
            raise _invalid(
                [FieldError("#/totp_code", "totp-code-invalid", "The code is not valid.")]
            ) from None
        except signin.IdentityUnavailableError:
            raise identity_unavailable() from None
        except signin.SessionRevokedError:
            raise NotAuthenticated from None
        return Response({"recovery_codes": codes})
