# AEGIS

AEGIS is a self-hosted DMARC and DNS security monitor.

**Version 0.1.0 is a test version.** It proves that AEGIS can read DMARC reports from existing mailboxes without changing them. It connects mailboxes, imports reports and shows who sends mail for your domains. Scheduled DNS monitoring, findings, several users and alerts follow in later steps.

## Start

You need Docker with Compose. The first build downloads packages from Docker Hub and PyPI.

```
git clone https://github.com/Patgart/AEGIS.git
cd AEGIS
docker compose up -d --build
docker compose logs aegis
```

The log shows a setup code. Open <http://localhost:8080>, enter the code and create the administrator. The page is reachable only from the computer that runs the container.

If the container cannot find your Exchange server by name, enter your internal DNS server under `dns:` in `compose.yaml` and run `docker compose up -d` again.

## Connect local Exchange

1. Create an ordinary service account with a mailbox of its own.
2. In AEGIS, choose **Add mailbox**, then **Local Exchange**. Use a server name that is in the server's certificate. If your own authority issued the certificate, paste its root certificate. If the certificate does not contain the name, you can accept a different name in the connection; this is less secure.
3. AEGIS shows a script for the Exchange Management Shell. It gives the account the `Reviewer` right on the report folder. Run it.
4. Select **Test connection**.

AEGIS signs in with NTLM over TLS and supports Extended Protection. A load balancer or TLS inspection that replaces the certificate breaks that sign-in.

## Connect Exchange Online

You need a report mailbox and a second, unrelated mailbox that AEGIS must not be able to open.

1. In AEGIS, choose **Add mailbox**, then **Exchange Online**, and download the certificate.
2. Register an app in Entra, upload the certificate and remove all API permissions. **Do not grant `Mail.Read` in Entra**, because that opens every mailbox in the tenant.
3. Enter the IDs in AEGIS. It then shows a script for Exchange Online PowerShell that limits the app to the one mailbox. Run it.
4. Select **Test connection**. Exchange Online can take 30 minutes to 2 hours to apply the permission.

AEGIS stays disconnected until the second mailbox is refused. Do not work around this check in a live tenant.

## What AEGIS reads and keeps

- It never moves, deletes or marks mail.
- It opens only messages whose subject or file name looks like a DMARC report. Of other mail it stores a hash of the message ID and the date.
- For domains that nobody has added, it keeps only the domain name and dates.
- It imports up to 13 months, newest first, and then reads every 15 minutes.

**Outbound connections:** your DNS server, your mail server on port 443 or 993, and for Exchange Online `login.microsoftonline.com` and `graph.microsoft.com`.

## Pass on a test result

Each mailbox page links to **Test result as text**. It leaves out names, addresses, server names and credentials. Read it once before you share it.

## Maintain

| Task | Command |
| --- | --- |
| Update | `git pull`, then `docker compose up -d --build` |
| Log | `docker compose logs aegis` |
| Stop | `docker compose down` |
| Delete everything, including stored reports and keys | `docker compose down --volumes` |

The volume `data` holds the database. The volume `secrets` holds the keys for the stored credentials; without it, mailboxes must be connected again.

## Develop

```
pip install -e ".[test]"
pytest tests
```

The tests use simulated servers. The simulated Exchange server performs a real NTLM handshake with channel binding over TLS.

Licence: AGPL-3.0-only
