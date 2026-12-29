"""Local Exchange Server through Exchange Web Services.

Only four EWS operations exist here (GetFolder, FindFolder, FindItem, GetItem), and all of
them read. The folder is addressed directly, so the account needs no right outside it.
"""

import base64
import re
from datetime import UTC, datetime
from xml.sax.saxutils import escape, quoteattr

import requests
from defusedxml import ElementTree
from requests_ntlm import HttpNtlmAuth
from spnego.exceptions import SpnegoError

from .. import net
from .base import MAX_MESSAGE, NAME_NOTE, Check, Connector, MessageError, Ref, StepError, split_folder

T = "{http://schemas.microsoft.com/exchange/services/2006/types}"
M = "{http://schemas.microsoft.com/exchange/services/2006/messages}"
PAGE = 200
# A response holds the message in base64 plus a little XML.
MAX_RESPONSE = MAX_MESSAGE * 4 // 3 + 1024 * 1024
WRITE_RIGHTS = ("CreateAssociated", "CreateContents", "CreateHierarchy", "Delete", "Modify")
# Control characters that XML 1.0 forbids but Exchange may still return from a mail subject.
BAD_REFERENCE = re.compile(rb"&#(?:x0*(?:[0-8bBcCeEfF]|1[0-9a-fA-F])|0*(?:[0-8]|1[124-9]|2\d|3[01]));")

ENVELOPE = """<?xml version="1.0" encoding="utf-8"?>
<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"
 xmlns:t="http://schemas.microsoft.com/exchange/services/2006/types"
 xmlns:m="http://schemas.microsoft.com/exchange/services/2006/messages">
<s:Header><t:RequestServerVersion Version="Exchange2016"/></s:Header><s:Body>{}</s:Body></s:Envelope>"""


class EwsError(Exception):
    def __init__(self, code, text):
        super().__init__(f"{code}: {text}")
        self.code = code


class EwsConnector(Connector):
    def __init__(self, config, secret):
        self.c = config
        self.host = config["server"]
        self.url = f"https://{self.host}/EWS/Exchange.asmx"
        self.http = net.session_for(config.get("ca", ""), bool(config.get("any_name")))
        if config.get("auth") == "basic":
            self.http.auth = (config["username"], secret["password"])
        else:
            self.http.auth = HttpNtlmAuth(config["username"], secret["password"])
        self._folder, self._checked, self.version = None, False, ""

    def close(self):
        self.http.close()

    def _call(self, body):
        if not self._checked:
            net.check_host(self.host, 443)
            self._checked = True
        try:
            with self.http.post(
                self.url, data=ENVELOPE.format(body).encode(), timeout=net.TIMEOUT,
                headers={"Content-Type": "text/xml; charset=utf-8"}, allow_redirects=False, stream=True,
            ) as r:
                data = bytearray()
                for chunk in r.iter_content(65536):
                    data += chunk
                    if len(data) > MAX_RESPONSE:
                        raise MessageError("The message is too large.")
        except requests.exceptions.SSLError as e:
            raise net.tls_error(self.host, e) from e
        except (PermissionError, KeyError, SpnegoError) as e:
            raise StepError("sign-in", "Exchange did not complete the NTLM sign-in.", str(e)) from e
        except requests.RequestException as e:
            raise StepError("connect", f"{self.host} does not answer on port 443.", str(e)) from e
        if r.status_code == 401:
            offered = r.headers.get("WWW-Authenticate", "nothing")
            raise StepError(
                "sign-in",
                "Exchange refused the sign-in. Check user name (DOMAIN\\name) and password. If both are right, "
                "check whether a load balancer or TLS inspection sits between AEGIS and Exchange, "
                "because Extended Protection then refuses NTLM.",
                f"HTTP 401, server offers: {offered}",
            )
        if r.status_code not in (200, 500):
            raise StepError("connect", f"{self.host} answers, but not like Exchange Web Services.", f"HTTP {r.status_code}")
        try:
            root = ElementTree.fromstring(BAD_REFERENCE.sub(b"", bytes(data)))
        except Exception as e:  # malformed XML and forbidden constructs alike
            raise StepError("connect", f"{self.host} did not return a valid Exchange answer.",
                            f"HTTP {r.status_code}, {type(e).__name__}") from e
        info = root.find(f".//{T}ServerVersionInfo")
        if info is not None:
            keys = ("MajorVersion", "MinorVersion", "MajorBuildNumber", "MinorBuildNumber")
            self.version = ".".join(info.get(k, "?") for k in keys)
        for node in root.iter():
            if node.get("ResponseClass") == "Error":
                raise EwsError(node.findtext(f"{M}ResponseCode", ""), node.findtext(f"{M}MessageText", ""))
        if r.status_code == 500:
            code = root.findtext(".//{http://schemas.microsoft.com/exchange/services/2006/errors}ResponseCode", "Fault")
            raise EwsError(code, root.findtext(".//faultstring", ""))
        return root

    def _explain(self, e, step):
        if e.code in ("ErrorNonExistentMailbox", "ErrorMissingEmailAddress"):
            return StepError(step, "Exchange does not find this mailbox. Check the address, and that the service "
                                   "account has a mailbox of its own.", str(e))
        if e.code in ("ErrorAccessDenied", "ErrorItemNotFound", "ErrorFolderNotFound"):
            return StepError(step, "Signed in, but the folder may not be read. Run the permission command for exactly "
                                   "this folder. Exchange also answers like this when the folder does not exist.", str(e))
        if e.code == "ErrorServerBusy":
            return StepError(step, "Exchange is busy and asked AEGIS to wait. It will try again.", str(e), busy=True)
        return StepError(step, "Exchange reported an error.", str(e))

    def _distinguished(self, name, mailbox):
        return (f'<t:DistinguishedFolderId Id="{name}"><t:Mailbox><t:EmailAddress>{escape(mailbox)}'
                "</t:EmailAddress></t:Mailbox></t:DistinguishedFolderId>")

    def _get_folder(self, folder_id):
        root = self._call(
            "<m:GetFolder><m:FolderShape><t:BaseShape>Default</t:BaseShape><t:AdditionalProperties>"
            '<t:FieldURI FieldURI="folder:EffectiveRights"/></t:AdditionalProperties></m:FolderShape>'
            f"<m:FolderIds>{folder_id}</m:FolderIds></m:GetFolder>")
        folder = root.find(f".//{T}Folder")
        if folder is None:
            raise EwsError("ErrorFolderNotFound", "No mail folder in the answer")
        rights = {r.tag.removeprefix(T): r.text == "true" for r in folder.iterfind(f"{T}EffectiveRights/*")}
        return {"xml": f"<t:FolderId Id={quoteattr(folder.find(f'{T}FolderId').get('Id'))}/>",
                "total": int(folder.findtext(f"{T}TotalCount", "0")), "rights": rights}

    def folder(self):
        if self._folder:
            return self._folder
        from_top, parts = split_folder(self.c.get("folder"))
        if from_top and not parts:
            raise StepError("folder", "Enter a folder name after the slash.")
        current = self._distinguished("msgfolderroot" if from_top else "inbox", self.c["mailbox"])
        try:
            for part in parts:
                root = self._call(
                    '<m:FindFolder Traversal="Shallow"><m:FolderShape><t:BaseShape>IdOnly</t:BaseShape></m:FolderShape>'
                    '<m:Restriction><t:IsEqualTo><t:FieldURI FieldURI="folder:DisplayName"/><t:FieldURIOrConstant>'
                    f"<t:Constant Value={quoteattr(part)}/></t:FieldURIOrConstant></t:IsEqualTo></m:Restriction>"
                    f"<m:ParentFolderIds>{current}</m:ParentFolderIds></m:FindFolder>")
                hit = root.find(f".//{T}Folder/{T}FolderId")
                if hit is None:
                    raise StepError("folder", f"No folder named '{part}' is visible to the service account at this place.")
                current = f"<t:FolderId Id={quoteattr(hit.get('Id'))}/>"
            self._folder = self._get_folder(current)
        except EwsError as e:
            raise self._explain(e, "access") from e
        return self._folder

    def checks(self):
        folder = self.folder()
        yield Check("connect", True, "Exchange answered over a trusted TLS connection.", f"Version {self.version or 'unknown'}")
        if self.c.get("any_name"):
            yield NAME_NOTE
        yield Check("sign-in", True, "Exchange accepted the service account.")
        if folder["rights"].get("Read") is False:
            raise StepError("access", "The folder is visible, but its messages may not be read. Reviewer is needed.")
        yield Check("access", True, f"The report folder can be read: {folder['total']} messages.")
        extra = [r for r in WRITE_RIGHTS if folder["rights"].get(r)]
        if extra:
            yield Check("limit", None, "The account could also change this folder. AEGIS never does, "
                                       "but Reviewer would be enough.", ", ".join(extra))
        else:
            yield Check("limit", True, "The account has read-only rights on the folder.")
        other = self.c.get("control_mailbox", "")
        if not other:
            yield Check("limit", None, "No second mailbox was given, so AEGIS did not check that others are closed.")
            return
        try:
            self._get_folder(self._distinguished("inbox", other))
        except EwsError as e:
            if e.code not in ("ErrorAccessDenied", "ErrorItemNotFound", "ErrorFolderNotFound"):
                raise StepError("limit", "The second mailbox gave no clear refusal, so the limit is not proven. "
                                         "Use an existing mailbox on this server.", str(e)) from e
            yield Check("limit", True, "The second mailbox was refused, as it should be.")
        else:
            raise StepError("limit", "The service account can also open the second mailbox, so access is too wide.")

    def messages(self, since):
        folder, offset = self.folder()["xml"], 0
        while True:
            try:
                root = self._call(
                    '<m:FindItem Traversal="Shallow"><m:ItemShape><t:BaseShape>IdOnly</t:BaseShape><t:AdditionalProperties>'
                    '<t:FieldURI FieldURI="item:Subject"/><t:FieldURI FieldURI="item:DateTimeReceived"/>'
                    '<t:FieldURI FieldURI="item:HasAttachments"/></t:AdditionalProperties></m:ItemShape>'
                    f'<m:IndexedPageItemView MaxEntriesReturned="{PAGE}" Offset="{offset}" BasePoint="Beginning"/>'
                    '<m:Restriction><t:IsGreaterThanOrEqualTo><t:FieldURI FieldURI="item:DateTimeReceived"/>'
                    f'<t:FieldURIOrConstant><t:Constant Value="{since.astimezone(UTC):%Y-%m-%dT%H:%M:%SZ}"/>'
                    "</t:FieldURIOrConstant></t:IsGreaterThanOrEqualTo></m:Restriction>"
                    '<m:SortOrder><t:FieldOrder Order="Descending"><t:FieldURI FieldURI="item:DateTimeReceived"/>'
                    f"</t:FieldOrder></m:SortOrder><m:ParentFolderIds>{folder}</m:ParentFolderIds></m:FindItem>")
            except EwsError as e:
                raise self._explain(e, "list") from e
            page = root.find(f".//{M}RootFolder")
            items = page.find(f"{T}Items") if page is not None else None
            items = [] if items is None else list(items)
            for item in items:
                received = item.findtext(f"{T}DateTimeReceived")
                yield Ref(item.find(f"{T}ItemId").get("Id"), item.findtext(f"{T}Subject", "") or "",
                          datetime.fromisoformat(received) if received else since,
                          item.findtext(f"{T}HasAttachments") == "true")
            if page is None or not items or page.get("IncludesLastItemInRange") == "true":
                return
            offset = int(page.get("IndexedPagingOffset", offset + PAGE))

    def _get_item(self, ref, shape):
        try:
            return self._call(
                f"<m:GetItem><m:ItemShape><t:BaseShape>IdOnly</t:BaseShape>{shape}</m:ItemShape>"
                f"<m:ItemIds><t:ItemId Id={quoteattr(ref.id)}/></m:ItemIds></m:GetItem>")
        except EwsError as e:
            if e.code in ("ErrorItemNotFound", "ErrorMimeContentConversionFailed", "ErrorItemCorrupt",
                          "ErrorMessageSizeExceeded"):
                raise MessageError(e.code) from e
            raise self._explain(e, "read") from e

    def attachment_names(self, ref):
        root = self._get_item(ref, '<t:AdditionalProperties><t:FieldURI FieldURI="item:Attachments"/>'
                                   "</t:AdditionalProperties>")
        return [a.findtext(f"{T}Name", "") for a in root.iterfind(f".//{T}Attachments/*")]

    def fetch(self, ref):
        root = self._get_item(ref, "<t:IncludeMimeContent>true</t:IncludeMimeContent>")
        text = root.findtext(f".//{T}MimeContent")
        if not text:
            raise MessageError("Exchange returned no message content.")
        return base64.b64decode(text)
