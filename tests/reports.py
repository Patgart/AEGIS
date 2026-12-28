"""Builds report mails."""

import gzip
import io
import time
import zipfile
from email.message import EmailMessage

DAY = 86400


def xml(domain="example.com", report_id="r1", org="receiver.example", days_ago=2, rows=None, begin=None):
    begin = begin or int(time.time()) // DAY * DAY - days_ago * DAY
    rows = rows or [("192.0.2.1", 10, "pass", "pass"), ("198.51.100.7", 3, "fail", "fail")]
    records = "".join(
        f"<record><row><source_ip>{ip}</source_ip><count>{n}</count><policy_evaluated><disposition>none</disposition>"
        f"<dkim>{dkim}</dkim><spf>{spf}</spf></policy_evaluated></row><identifiers><header_from>{domain}</header_from>"
        f"</identifiers><auth_results><dkim><domain>{domain}</domain><selector>s1</selector><result>{dkim}</result></dkim>"
        f"<spf><domain>{domain}</domain><result>{spf}</result></spf></auth_results></record>" for ip, n, dkim, spf in rows)
    return (f'<?xml version="1.0"?><feedback><report_metadata><org_name>{org}</org_name><email>dmarc@{org}</email>'
            f"<report_id>{report_id}</report_id><date_range><begin>{begin}</begin><end>{begin + DAY - 1}</end></date_range>"
            f"</report_metadata><policy_published><domain>{domain}</domain><adkim>r</adkim><aspf>r</aspf><p>none</p>"
            f"<sp>none</sp><pct>100</pct></policy_published>{records}</feedback>").encode()


def packed(data, kind):
    if kind == "gz":
        return gzip.compress(data)
    if kind == "zip":
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("report.xml", data)
        return buffer.getvalue()
    return data


def mail(data, kind="gz", domain="example.com", auth=None, subject=None):
    m = EmailMessage()
    m["From"], m["To"] = "dmarc@receiver.example", "dmarc@example.com"
    m["Subject"] = subject or f"Report Domain: {domain} Submitter: receiver.example Report-ID: <r1>"
    if auth:
        m["Authentication-Results"] = auth
    m.set_content("This is a report.")
    sub = {"gz": "gzip", "zip": "zip", "xml": "xml"}[kind]
    m.add_attachment(packed(data, kind), maintype="application", subtype=sub,
                     filename=f"receiver.example!{domain}!1!2.xml" + ("" if kind == "xml" else "." + kind))
    return m.as_bytes()
