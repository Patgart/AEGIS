"""Simulated mail servers. The EWS server performs a real NTLM handshake over TLS."""

import base64
import json
import re
import ssl
import threading
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import ip_address
from urllib.parse import parse_qs, unquote, urlsplit
from xml.sax.saxutils import escape, quoteattr

import spnego
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

NOW = datetime.now(UTC).replace(microsecond=0)


def make_cert(folder, host="localhost"):
    """A self-signed certificate like the one Exchange creates during installation."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, host)])
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(NOW - timedelta(days=1))
            .not_valid_after(NOW + timedelta(days=30))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(host), x509.IPAddress(ip_address("127.0.0.1"))]), False)
            .sign(key, hashes.SHA256()))
    pem = cert.public_bytes(serialization.Encoding.PEM)
    path = folder / f"{host}.pem"
    path.write_bytes(pem + key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                             serialization.NoEncryption()))
    return path, pem.decode(), cert.fingerprint(hashes.SHA256())


class Server:
    def __init__(self, handler, tls=None):
        self.http = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.http.daemon_threads = True
        if tls:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(tls)
            self.http.socket = context.wrap_socket(self.http.socket, server_side=True)
        self.port = self.http.server_address[1]
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    def close(self):
        self.http.shutdown()
        self.http.server_close()


class Mail:
    def __init__(self, id, subject, raw, days=1, names=()):
        self.id, self.subject, self.raw, self.names = id, subject, raw, list(names)
        self.received = NOW - timedelta(days=days)


SOAP = ('<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Header><h:ServerVersionInfo MajorVersion="15" '
        'MinorVersion="2" MajorBuildNumber="2562" MinorBuildNumber="53" '
        'xmlns:h="http://schemas.microsoft.com/exchange/services/2006/types"/></s:Header>'
        '<s:Body xmlns:m="http://schemas.microsoft.com/exchange/services/2006/messages" '
        'xmlns:t="http://schemas.microsoft.com/exchange/services/2006/types">{}</s:Body></s:Envelope>')


def ews_server(tls, fingerprint, state):
    """state: mailbox, mails, rights, other_open, operations, bodies"""

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        context, signed_in = None, False

        def log_message(self, *args):
            pass

        def answer(self, status, body=b"", headers=()):
            self.send_response(status)
            for k, v in headers:
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("Content-Length", 0))).decode()
            if not self.signed_in:
                header = self.headers.get("Authorization", "")
                if not header.startswith("NTLM "):
                    return self.answer(401, headers=[("WWW-Authenticate", "NTLM")])
                if self.context is None:
                    bindings = spnego.channel_bindings.GssChannelBindings(
                        application_data=b"tls-server-end-point:" + fingerprint)
                    self.context = spnego.server(protocol="ntlm", options=spnego.NegotiateOptions.use_ntlm,
                                                 channel_bindings=bindings)
                try:
                    out = self.context.step(base64.b64decode(header[5:]))
                except spnego.exceptions.SpnegoError:
                    self.context = None
                    return self.answer(401, headers=[("WWW-Authenticate", "NTLM")])
                if not self.context.complete:
                    return self.answer(401, headers=[("WWW-Authenticate", "NTLM " + base64.b64encode(out).decode())])
                self.signed_in = True
            operation = re.search(r"<s:Body><m:(\w+)", body)[1]
            state["operations"].append(operation)
            self.answer(200, SOAP.format(self.respond(operation, body)).encode())

        def message(self, operation, inner="", error=None):
            if error:
                inner = f"<m:MessageText>No.</m:MessageText><m:ResponseCode>{error}</m:ResponseCode>"
            else:
                inner = "<m:ResponseCode>NoError</m:ResponseCode>" + inner
            cls = "Error" if error else "Success"
            return (f'<m:{operation}Response><m:ResponseMessages><m:{operation}ResponseMessage ResponseClass="{cls}">{inner}'
                    f"</m:{operation}ResponseMessage></m:ResponseMessages></m:{operation}Response>")

        def respond(self, operation, body):
            if operation == "GetFolder":
                address = re.search(r"<t:EmailAddress>(.*?)<", body)
                if address and address[1] != state["mailbox"] and not state["other_open"]:
                    return self.message(operation, error="ErrorItemNotFound")
                rights = "".join(f"<t:{k}>{str(v).lower()}</t:{k}>" for k, v in state["rights"].items())
                return self.message(operation, '<m:Folders><t:Folder><t:FolderId Id="F1"/><t:DisplayName>Inbox</t:DisplayName>'
                                    f"<t:TotalCount>{len(state['mails'])}</t:TotalCount><t:EffectiveRights>{rights}"
                                    "</t:EffectiveRights></t:Folder></m:Folders>")
            if operation == "FindFolder":
                name = re.search(r'Constant Value="(.*?)"', body)[1]
                hit = '<t:Folder><t:FolderId Id="F2"/></t:Folder>' if name == "Reports" else ""
                return self.message(operation, f"<m:RootFolder><t:Folders>{hit}</t:Folders></m:RootFolder>")
            if operation == "FindItem":
                since = datetime.fromisoformat(re.search(r'Constant Value="(.*?)"', body)[1])
                offset = int(re.search(r'Offset="(\d+)"', body)[1])
                size = min(int(re.search(r'MaxEntriesReturned="(\d+)"', body)[1]), state.get("page", 1000))
                hits = sorted((m for m in state["mails"] if m.received >= since), key=lambda m: m.received, reverse=True)
                items = "".join(
                    f"<t:Message><t:ItemId Id={quoteattr(m.id)}/><t:Subject>{escape(m.subject)}</t:Subject>"
                    f"<t:DateTimeReceived>{m.received:%Y-%m-%dT%H:%M:%SZ}</t:DateTimeReceived>"
                    f"<t:HasAttachments>{str(bool(m.names)).lower()}</t:HasAttachments></t:Message>"
                    for m in hits[offset:offset + size])
                last = str(offset + size >= len(hits)).lower()
                return self.message(operation, f'<m:RootFolder IndexedPagingOffset="{offset + size}" '
                                    f'IncludesLastItemInRange="{last}"><t:Items>{items}</t:Items></m:RootFolder>')
            mail = next((m for m in state["mails"] if f"Id={quoteattr(m.id)}" in body), None)
            if mail is None:
                return self.message(operation, error="ErrorItemNotFound")
            if mail.id in state.get("broken", ()):
                return self.message(operation, error="ErrorInternalServerError")
            if "IncludeMimeContent" in body:
                state["bodies"].append(mail.id)
                inner = f"<t:MimeContent>{base64.b64encode(mail.raw).decode()}</t:MimeContent>"
            else:
                inner = "<t:Attachments>" + "".join(
                    f"<t:FileAttachment><t:Name>{escape(n)}</t:Name></t:FileAttachment>" for n in mail.names) + "</t:Attachments>"
            return self.message(operation, f"<m:Items><t:Message>{inner}</t:Message></m:Items>")

    return Server(Handler, tls)


def graph_server(state):
    """state: mailbox, mails, other_status, bodies, methods"""

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, status, body):
            body = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            url = urlsplit(self.path)
            query = {k: v[0] for k, v in parse_qs(url.query).items()}
            path = [unquote(p) for p in url.path.split("/")][2:]
            state["methods"].append(self.command)
            if self.headers["Authorization"] != "Bearer token":
                return self.send(401, {"error": {"code": "InvalidAuthenticationToken"}})
            if state.get("busy"):
                state["busy"] -= 1
                self.send_response(429)
                self.send_header("Retry-After", "0")
                self.send_header("Content-Length", "0")
                return self.end_headers()
            if path[1] != state["mailbox"]:
                return self.send(state["other_status"], {"id": "X"} if state["other_status"] == 200
                                 else {"error": {"code": "ErrorAccessDenied"}})
            rest = path[2:]
            inbox = {"id": "IN/BOX=", "displayName": "Posteingang", "totalItemCount": len(state["mails"])}
            if rest == ["mailFolders", "inbox"]:
                return self.send(200, inbox)
            if rest == ["mailFolders", "IN/BOX=", "childFolders"]:
                return self.send(200, {"value": [inbox] if query["$filter"] == "displayName eq 'Reports'" else []})
            if rest == ["mailFolders", "IN/BOX=", "messages"]:
                skip = int(query.get("$skip", 0))
                if "$filter" in query:
                    state["since"] = datetime.fromisoformat(query["$filter"].split()[-1])
                since = state["since"]
                hits = sorted((m for m in state["mails"] if m.received >= since), key=lambda m: m.received, reverse=True)
                page = {"value": [{"id": m.id, "subject": m.subject, "hasAttachments": bool(m.names),
                                   "receivedDateTime": f"{m.received:%Y-%m-%dT%H:%M:%SZ}"} for m in hits[skip:skip + 2]]}
                if skip + 2 < len(hits):
                    page["@odata.nextLink"] = f"{state['base']}/users/{state['mailbox']}/mailFolders/IN%2FBOX%3D/messages?$skip={skip + 2}"
                return self.send(200, page)
            mail = next((m for m in state["mails"] if m.id == rest[1]), None)
            if mail is None:
                return self.send(404, {"error": {"code": "ErrorItemNotFound"}})
            if mail.id in state.get("broken", ()):
                return self.send(500, {"error": {"code": "ErrorInternalServerError"}})
            if rest[2] == "$value":
                state["bodies"].append(mail.id)
                return self.send(200, mail.raw)
            return self.send(200, {"value": [{"name": n} for n in mail.names]})

    server = Server(Handler)
    state["base"] = f"http://127.0.0.1:{server.port}/v1.0"
    return server


class SmtpServer:
    """Accepts mail. options: tls (certificate path), starttls, password, refuse"""

    def __init__(self, tls=None, starttls=False, password=None, refuse=False):
        import socketserver

        outer = self
        self.mails, self.refuse = [], refuse
        context = None
        if tls:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(tls)

        class Handler(socketserver.BaseRequestHandler):
            def handle(self):
                sock = self.request
                if context and not starttls:
                    sock = context.wrap_socket(sock, server_side=True)
                secure = bool(context) and not starttls
                f = sock.makefile("rwb")

                def say(text):
                    f.write(text.encode() + b"\r\n")
                    f.flush()

                say("220 test")
                signed_in = password is None
                while line := f.readline().decode().strip():
                    verb = line.split()[0].upper()
                    if verb == "EHLO":
                        say("250-test")
                        if starttls and not secure:
                            say("250-STARTTLS")
                        say("250 AUTH PLAIN")
                    elif verb == "STARTTLS":
                        say("220 go")
                        sock = context.wrap_socket(sock, server_side=True)
                        f, secure = sock.makefile("rwb"), True
                    elif verb == "AUTH":
                        signed_in = base64.b64decode(line.split()[2]).split(b"\0")[2].decode() == password
                        say("235 ok" if signed_in else "535 no")
                    elif verb == "RCPT" and (outer.refuse or not signed_in):
                        say("550 no relay")
                    elif verb == "DATA":
                        say("354 go")
                        data = b""
                        while (part := f.readline()) != b".\r\n":
                            data += part
                        outer.mails.append(data)
                        say("250 ok")
                    elif verb == "QUIT":
                        say("221 bye")
                        return
                    else:
                        say("250 ok")

        self.server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
