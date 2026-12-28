"""Shared rules for connections to mail servers named by the administrator."""

import ipaddress
import socket
import ssl

import requests
from requests.adapters import HTTPAdapter

from .connectors.base import StepError

TIMEOUT = (10, 60)


def check_host(host: str, port: int) -> None:
    """Refuse names that lead back to this container or to link-local services."""
    try:
        found = {i[4][0].split("%")[0] for i in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)}
    except (OSError, UnicodeError) as e:
        raise StepError(
            "connect",
            f"The name {host} cannot be resolved inside the container. "
            "If it is an internal name, set your internal DNS server under 'dns:' in compose.yaml.",
            str(e),
        ) from e
    try:
        own = {i[4][0] for i in socket.getaddrinfo(socket.gethostname(), None)}
    except OSError:
        own = set()
    for text in found:
        ip = ipaddress.ip_address(text)
        ip = getattr(ip, "ipv4_mapped", None) or ip
        if ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_multicast or str(ip) in own:
            raise StepError("connect", f"{host} points to {ip}, which is not allowed as a mail server address.")


def tls_context(ca_pem: str = "", any_name: bool = False) -> ssl.SSLContext:
    """The issuer and dates are always checked. A supplied CA or server certificate is trusted in addition.

    any_name accepts a trusted certificate that was issued for a different server name.
    """
    context = ssl.create_default_context()
    context.check_hostname = not any_name
    if ca_pem:
        try:
            context.load_verify_locations(cadata=ca_pem)
        except (ssl.SSLError, ValueError) as e:
            raise StepError("tls", "The certificate you supplied is not valid PEM text.", str(e)) from e
        # Internal and self-signed Exchange certificates often lack extensions that
        # Python's strict mode demands. Chain, name and date are still checked.
        context.verify_flags &= ~ssl.VERIFY_X509_STRICT
        context.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
    return context


class ContextAdapter(HTTPAdapter):
    def __init__(self, context):
        self._context = context
        super().__init__()

    def init_poolmanager(self, *args, **kwargs):
        if not self._context.check_hostname:
            kwargs["assert_hostname"] = False  # otherwise urllib3 compares the name itself
        super().init_poolmanager(*args, ssl_context=self._context, **kwargs)

    def cert_verify(self, conn, url, verify, cert):
        # The context already holds the trust anchors; do not let requests replace them.
        conn.cert_reqs = "CERT_REQUIRED"


def session_for(ca_pem: str = "", any_name: bool = False) -> requests.Session:
    session = requests.Session()
    session.trust_env = False  # a local mail server is reached directly, never through a proxy
    session.mount("https://", ContextAdapter(tls_context(ca_pem, any_name)))
    return session


def tls_error(host: str, error: Exception) -> StepError:
    text = str(error)
    if "Hostname mismatch" in text or "IP address mismatch" in text or "doesn't match" in text:
        hint = (f"The server's certificate was not issued for {host}. Use a name that is in the "
                "certificate, or edit the connection and accept a certificate with a different name.")
    elif "expired" in text:
        hint = "The server's certificate has expired."
    else:
        hint = (
            "The server's certificate is not trusted. If your own authority issued it, "
            "paste that authority's root certificate (PEM) into the connection."
        )
    return StepError("tls", hint, text)
