"""Exchange Online through Microsoft Graph, app-only, signed in with a certificate."""

import base64
import json
import time
from datetime import UTC, datetime, timedelta
from urllib.parse import quote

import msal
import requests
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from .base import MAX_MESSAGE, Check, Connector, MessageError, Ref, StepError, split_folder

GRAPH = "https://graph.microsoft.com/v1.0"
LOGIN = "https://login.microsoftonline.com"
CERT_DAYS = 365
WAIT = (
    "Changes to the permission take 30 minutes to 2 hours to apply. "
    "The last command of the script shows at once whether the permission itself is right."
)


def new_certificate() -> dict:
    """The private key never leaves AEGIS; only the certificate is uploaded to Entra."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "AEGIS mailbox access")])
    start = datetime.now(UTC) - timedelta(minutes=5)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(start)
        .not_valid_after(start + timedelta(days=CERT_DAYS))
        .sign(key, hashes.SHA256())
    )
    return {
        "private_key": key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ).decode(),
        "certificate": cert.public_bytes(serialization.Encoding.PEM).decode(),
        "expires": int(cert.not_valid_after_utc.timestamp()),
        "thumbprint": cert.fingerprint(hashes.SHA1()).hex().upper(),  # the form Entra displays
    }


def token_roles(token: str) -> list[str]:
    """Application permissions granted in Entra. Read for a check only, so not verified."""
    try:
        part = token.split(".")[1]
        return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))).get("roles", [])
    except (IndexError, ValueError):
        return []


def _quote(text: str) -> str:
    return quote(text, safe="@")


class GraphConnector(Connector):
    def __init__(self, config, secret):
        self.c, self.secret = config, secret
        self.http = requests.Session()
        self.token, self.token_until, self._folder = "", 0.0, None

    def close(self):
        self.http.close()

    def _sign_in(self):
        try:
            app = msal.ConfidentialClientApplication(
                self.c["app_id"],
                authority=f"{LOGIN}/{self.c['tenant_id']}",
                client_credential={
                    "private_key": self.secret["private_key"],
                    "public_certificate": self.secret["certificate"],
                },
            )
            result = app.acquire_token_for_client(["https://graph.microsoft.com/.default"])
        except requests.RequestException as e:
            raise StepError("connect", "Microsoft's sign-in service cannot be reached from the container.", str(e)) from e
        except ValueError as e:
            raise StepError("sign-in", "Microsoft does not know this tenant ID.", str(e)) from e
        if "access_token" not in result:
            text = result.get("error_description", str(result.get("error")))
            advice = "Microsoft refused the sign-in. Compare tenant ID, application ID and certificate."
            if "AADSTS700027" in text:
                advice = "Microsoft does not accept this certificate. Upload the certificate shown here to the app."
            elif "AADSTS700016" in text:
                advice = "Microsoft does not know this application ID in this tenant."
            elif "AADSTS90002" in text:
                advice = "Microsoft does not know this tenant ID."
            raise StepError("sign-in", advice, text)
        self.token = result["access_token"]
        self.token_until = time.time() + int(result.get("expires_in", 3600)) - 300

    def _get(self, url, params=None, raw=False):
        if time.time() > self.token_until:
            self._sign_in()
        headers = {"Authorization": f"Bearer {self.token}", "Prefer": 'IdType="ImmutableId"'}
        for attempt in range(4):
            try:
                r = self.http.get(url, params=params, headers=headers, timeout=(10, 60),
                                  allow_redirects=False, stream=raw)
                if r.status_code in (429, 503, 504) and attempt < 3:
                    wait = r.headers.get("Retry-After", "")
                    r.close()
                    time.sleep(min(int(wait) if wait.isdigit() else 5 * (attempt + 1), 120))
                    continue
                if raw and r.status_code == 200:
                    return r.status_code, _read_limited(r)
                return r.status_code, r.json() if r.content else {}
            except requests.exceptions.JSONDecodeError:
                return r.status_code, {}
            except requests.RequestException as e:
                raise StepError("connect", "Microsoft Graph cannot be reached from the container.", str(e)) from e

    def _ok(self, answer, step="access"):
        status, body = answer
        if status == 200:
            return body
        error = body.get("error", {}) if isinstance(body, dict) else {}
        detail = f"HTTP {status} {error.get('code', '')}: {error.get('message', '')}"
        if status in (401, 403):
            raise StepError(step, f"Signed in, but the mailbox may not be read. {WAIT}", detail)
        if status == 404:
            raise StepError(step, "Microsoft does not find this mailbox or folder.", detail)
        raise StepError(step, "Microsoft Graph reported an error.", detail, busy=status == 429)

    def _mailbox(self, address):
        return f"{GRAPH}/users/{_quote(address)}"

    def folder(self):
        if self._folder:
            return self._folder
        from_top, parts = split_folder(self.c.get("folder"))
        base = f"{self._mailbox(self.c['mailbox'])}/mailFolders"
        if from_top and not parts:
            raise StepError("folder", "Enter a folder name after the slash.")
        found = None
        if not from_top:
            found = self._ok(self._get(f"{base}/inbox", {"$select": "id,displayName,totalItemCount"}))
        for part in parts:
            url = f"{base}/{_quote(found['id'])}/childFolders" if found else base
            name = part.replace("'", "''")
            hits = self._ok(self._get(url, {
                "$filter": f"displayName eq '{name}'", "$select": "id,displayName,totalItemCount"}))["value"]
            if not hits:
                raise StepError("folder", f"The mailbox has no folder named '{part}' at this place.")
            found = hits[0]
        self._folder = found
        return found

    def checks(self):
        self._sign_in()
        yield Check("sign-in", True, "Microsoft accepted the certificate.")
        wide = [r for r in token_roles(self.token) if r.lower().startswith("mail")]
        if wide:
            raise StepError(
                "limit",
                f"The app has {', '.join(wide)} in Entra, which opens every mailbox in the tenant. "
                "Remove it under API permissions; the script grants access to the one mailbox instead.",
            )
        yield Check("limit", True, "No tenant-wide mail permission is granted in Entra.")
        other = self.c.get("control_mailbox", "")
        if not other or other.lower() == self.c["mailbox"].lower():
            raise StepError("limit", "Enter a second mailbox that AEGIS must not be able to read.")
        folder = self.folder()
        yield Check("access", True, f"The report mailbox can be read: {folder['totalItemCount']} messages in the folder.")
        status, body = self._get(f"{self._mailbox(other)}/mailFolders/inbox", {"$select": "id"})
        if status == 200:
            raise StepError(
                "limit",
                "AEGIS can also read the second mailbox, so access is too wide. "
                "Check the management scope and remove other permissions of this app.",
            )
        if status != 403:
            code = body.get("error", {}).get("code", "") if isinstance(body, dict) else ""
            raise StepError(
                "limit",
                "The second mailbox gave no clear refusal, so the limit is not proven. "
                "Use an existing mailbox in Exchange Online.",
                f"HTTP {status} {code}",
            )
        yield Check("limit", True, "The second mailbox was refused, as it should be.")

    def messages(self, since):
        url = f"{self._mailbox(self.c['mailbox'])}/mailFolders/{_quote(self.folder()['id'])}/messages"
        params = {
            "$select": "id,subject,receivedDateTime,hasAttachments",
            "$filter": f"receivedDateTime ge {since.astimezone(UTC):%Y-%m-%dT%H:%M:%SZ}",
            "$orderby": "receivedDateTime desc",
            "$top": "100",
        }
        while url:
            page = self._ok(self._get(url, params), "list")
            for m in page["value"]:
                yield Ref(m["id"], m.get("subject") or "",
                          datetime.fromisoformat(m["receivedDateTime"]), bool(m.get("hasAttachments")))
            url, params = page.get("@odata.nextLink"), None
            if url and not url.startswith(GRAPH + "/"):
                raise StepError("list", "Microsoft Graph returned an unexpected address.")

    def _message(self, ref, tail, params=None, raw=False):
        answer = self._get(f"{self._mailbox(self.c['mailbox'])}/messages/{_quote(ref.id)}/{tail}", params, raw)
        if answer[0] in (404, 410):
            raise MessageError("The message is gone.")
        return self._ok(answer, "read")

    def attachment_names(self, ref):
        return [a.get("name") or "" for a in self._message(ref, "attachments", {"$select": "name"})["value"]]

    def fetch(self, ref):
        return self._message(ref, "$value", raw=True)


def _read_limited(response) -> bytes:
    data = bytearray()
    with response:
        for chunk in response.iter_content(65536):
            data += chunk
            if len(data) > MAX_MESSAGE:
                raise MessageError("The message is too large.")
    return bytes(data)
