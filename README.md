# AEGIS

AEGIS is a self-hosted DMARC and DNS security monitor.

**Version 0.22.0 is a beta version.** It reads DMARC reports from existing mailboxes without changing them, checks the DNS of your domains every hour and shows what to fix. It compares the reports for 14 days after each change and can send alerts by email, also when a working sender starts to fail, a new sender fails, or somebody changes an important DNS record. It draws the way of your mail from each sender through SPF and DKIM to the mailbox, shows in the picture what a stricter policy would do, explains for each sender how SPF and DKIM lead to its DMARC result, marks what changes in a record, explains each finding, lets you sort the senders, also several at once, and tells you when a stricter DMARC policy is safe. It also reads TLS reports, guides you to MTA-STS or DANE, sends a weekly status mail and has a management overview for printing. Other people can add their own domains after they prove control of them.

## Start

You need Docker with Compose, on a computer with an x86 or 64-bit ARM processor.

```
mkdir aegis
cd aegis
curl -fsSL -o compose.yaml https://raw.githubusercontent.com/Patgart/AEGIS/main/compose.example.yaml
```

This example has no HTTPS. For use by several people, take `compose.https.example.yaml` instead, see [HTTPS](#https).

Open `compose.yaml` and replace `ADDRESS` with the address on which AEGIS is reachable. The comments in the file explain the choices. Then start AEGIS:

```
docker compose up -d
docker compose logs aegis
```

The log shows a setup code. Open port 8080 on the address you chose, for example <http://localhost:8080>, enter the code and create the administrator.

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

The certificate is valid for one year. AEGIS reminds you 60, 30 and 7 days before it ends. To renew it, open the mailbox and select **Renew the certificate**. AEGIS keeps the old one until the new one has passed the test.

AEGIS stays disconnected until the second mailbox is refused. Do not work around this check in a live tenant.

## Monitor domains

Add a domain on the overview. AEGIS then checks it every hour and answers four questions:

| Column | What is checked |
| --- | --- |
| Forgery | DMARC record, its policy and report addresses |
| Mail | SPF, DKIM keys in use, mail servers, MTA-STS, DANE, and whether today's SPF still covers the senders of the last 30 days |
| Names | Known names and SPF entries that lead to targets others could take over |
| DNS | Name servers and DNSSEC, and changes of them |

For SPF, the DNS page shows how many of the ten allowed DNS lookups the record needs and which entries use them, including the entries inside an include. AEGIS also checks the other limits of RFC 7208: one record per name, at most two lookups without a result, at most ten servers behind an mx entry, no entry that leads back to itself, no duplicate modifiers, no entries after `all`, and no `ptr`. It mentions when the TXT records of the name are larger than the standard advises.

AEGIS never changes DNS. If something could not be checked, the column says so and is not shown as good. A change in DNS is listed after AEGIS has seen it twice.

**If your DNS server has an internal version of your domains,** AEGIS says so. Enter public DNS servers under **Settings**.

**If the reports go to an address in another domain,** that domain must allow it with an entry of its own, for example `example.com._report._dmarc.reports.example.net. TXT "v=DMARC1"`. Otherwise receivers send no reports there. AEGIS shows this entry next to each DMARC record it recommends and checks whether it is published.

**AEGIS cannot list all names of a domain.** It checks the names in your reports and mail records, about sixty common ones such as `shop` or `vpn`, and those you add on the DNS page. There you can also paste a zone export of your DNS provider; AEGIS takes the names and forgets the rest. An administrator can switch on **Names from certificate logs** under **Settings**. AEGIS then asks the public service crt.sh once a week for the names in certificates, so this service learns which domains you watch. It notices when a name leads to a target that no longer exists in DNS. It does not notice a closed account at a hosting service whose address still answers.

After a change of DMARC, SPF or DKIM, AEGIS compares the reports before and after it for 14 days. It reports senders whose mail passes less often or is newly blocked.

**Some changes need your confirmation.** When the name servers, mail servers or the DNSSEC entry (DS) change, or the DMARC policy becomes weaker, AEGIS raises a problem and sends an alert, because somebody who takes over a domain would do the same. It stays open until a person selects **We made this change** on the page of the domain or the old value is back. Confirm a planned change after you made it.

**Acknowledge what you know and accept.** Open an issue, choose **Acknowledge this issue** and, if you like, write down the reason. The issue then no longer counts in the overview, the navigation, the weekly mail and the management overview, and causes no new alert. The page of the domain still lists it under **Acknowledged**, with the person and the reason, and there you can open it again. This applies to everybody who sees the domain. AEGIS opens an issue again by itself if it gets worse, concerns another name or sender, or comes back after it was solved. The advice about the DMARC policy still counts acknowledged issues, because they can still do harm. A change that needs confirmation cannot be acknowledged.

## Tighten the DMARC policy

The page of a domain shows the next step for its policy and what is still missing.

1. AEGIS groups the senders of the last 30 days by the organisation that runs the servers. A server name counts only if it leads back to the same address.
2. Where mail fails, decide whether the sender is yours, forwards your mail or is not yours. AEGIS shows what the reports suggest. The decision changes nothing in DNS. If other mail of the same provider passes, AEGIS splits the failing part by From domain, signing domain and technical sender and asks about each part of 20 mails or more. Otherwise a large provider such as Microsoft 365 could hide a failing service.
3. AEGIS calls the next policy ready when reports cover 30 days under the present one, no decision is open, your own senders pass, and no serious finding or recent change is in the way. It shows the record to publish and how much mail the step would have affected.

Anybody can send forged reports to a public report address. Findings, alerts, **Try a change** and the policy advice therefore use only reports from reporters that an administrator trusts. Choose them on the page of the mailbox. Until then, AEGIS judges only DNS and says so. The pages with senders and reports show everything and mark what comes only from other reporters.

Tell AEGIS on the same page what the domain is used for, because this decides the goal:

| Use | Goal |
| --- | --- |
| People write mail with it | quarantine, because with reject their mail to mailing lists could be lost |
| Only systems send with it | reject, once every sender signs with DKIM |
| It never sends mail | reject, without a waiting time |

If a domain does several of these, choose people, and give large systems a subdomain of their own. The goals and the waiting times follow RFC 9989.

If a security service checks your mail and hands it back to Microsoft 365, Microsoft reports the same mail again. AEGIS leaves this second report out of the pass rate.

**Invented subdomains.** Forgers can use a name below your domain that does not exist. The tag `np=reject` asks receivers to refuse such mail, whatever the other policy is. The page of the domain recommends it and lists the names without any DNS record that sent failing mail in the last 90 days, so that you can see whether one of them belongs to a system of yours.

## Protect incoming mail

DMARC protects others from forged mail in your name. The page **Incoming mail** of a domain is about mail that others send to you. Mail servers encrypt when they can, but an attacker in the network path can switch that off. MTA-STS or DANE prevents it. Both are optional.

1. Publish the TLS-RPT record that the page shows. Large providers then report every day whether they could deliver to you encrypted. AEGIS reads these reports from the same mailbox as the DMARC reports.
2. Publish the MTA-STS policy file and record in the mode `testing`. The page shows both, but you need a web server with a public certificate for the file.
3. After 14 days without a failure in trusted reports, AEGIS shows the file with the mode `enforce`.

For DANE, the page shows the steps for Exchange Online, for your own mail servers and for other providers. AEGIS checks that the MX and TLSA records are signed and usable. It does not connect to the mail servers, so it cannot compare the certificates.

## Management overview

The overview links to a page in plain words for people who decide but do not run the mail system: which domains are protected, how much mail passes, serious problems, the next steps and changes in DNS. Each domain has such a page too. Print it or save it as PDF in the browser. It shows what AEGIS found and is not a certificate for a standard or a law.

## Try a change

**Try a change** next to a DMARC, SPF, DKIM or MX record shows what another value would do before you publish it: which findings appear or disappear, and which mails of the last 30 days would pass or fail. AEGIS starts from the results in your reports and calculates only what the change affects. It cannot see mail that no receiver reported, and it stores nothing.

## Email alerts

Enter your mail server under **Settings**. AEGIS sends a test message and saves the settings only if the server accepts it. The first message lists all open critical and high problems. After that, AEGIS writes only when a problem is new, gets worse or is resolved, when a mailbox can no longer be read, when no reporter of a mailbox is trusted, and before the Entra certificate expires.

### Weekly status mail

Once a week, AEGIS sends one mail about your domains to the same address: the pass rate, open problems, DNS changes and the next step for the DMARC policy. Domains that need you come first. For administrators, it also says when a newer version of AEGIS is available. Choose the day or turn it off under **Settings**. Other people turn on a mail about their own domains under **Account**.

## Users

Create an invitation link under **Users** and send it to the person yourself. It works once, for 7 days.

- A **user** adds domains and sees only those. Before AEGIS shows any report, the person publishes a TXT record `_aegis.<domain>` with a personal code, or you approve the domain on the overview.
- An **administrator** sees and changes everything, including mailboxes and settings.
- Every person can turn on alerts about their own domains under **Account**.
- Everybody can turn on **one-time codes** from an authenticator app under **Account**. This is advisable for administrators.
- AEGIS does not repeat the proof. When a domain changes hands, end the access under **Manage** on the page of the domain.

Before you invite others, set up HTTPS as described below. Without it, passwords cross the network readable.

## HTTPS

`compose.https.example.yaml` runs AEGIS behind the reverse proxy Caddy.

1. Save [compose.https.example.yaml](compose.https.example.yaml) as `compose.yaml` and put the [Caddyfile](Caddyfile) beside it. If you already have a `compose.yaml`, keep a copy and carry over your own lines, such as `dns:`.
2. Replace `ADDRESS` in both lines with the address of the computer, and `NAME` with the name people will type. Your DNS must lead this name to the address.
3. Choose the certificate:

| Choice | Suits | What to do |
| --- | --- | --- |
| A. Caddy's own authority | internal names, quick start | Nothing more. Browsers warn until they trust the authority. |
| B. Your own certificate | a company authority | Put `aegis.crt` (with intermediate certificates) and `aegis.key` into the folder `certs`. |
| C. Let's Encrypt | names in public DNS | Port 80 or 443 must be reachable from the internet. |

4. Start with `docker compose up -d` and open `https://NAME`. Then enter this address under **Settings** as the address of AEGIS for links in alerts.

For choice A, copy the certificate of the authority and let your computers trust it, for example through a group policy:

```
docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt aegis-ca.crt
```

Update Caddy from time to time with `docker compose pull caddy`. If you use another reverse proxy, let it pass on the `Host` header unchanged and set `AEGIS_HTTPS=1`. After you have opened AEGIS with HTTPS, browsers refuse plain HTTP for the same name for a year.

## What AEGIS reads and keeps

- It never moves, deletes or marks mail.
- It opens only messages whose subject or file name looks like a DMARC or TLS report. Of other mail it stores a hash of the message ID and the date.
- For domains that nobody has added, it keeps only the domain name and dates.
- It imports up to 13 months, newest first, and then reads every 15 minutes.
- If the mail server refuses a single message, AEGIS goes on with the others, tries this one again later and shows it on the page of the mailbox.
- It does not store reports dated in the future.

**Outbound connections:** your DNS server, your mail server on port 443 or 993, the mail server for alerts, and for Exchange Online `login.microsoftonline.com` and `graph.microsoft.com`. If a domain announces MTA-STS, AEGIS reads `https://mta-sts.<domain>`. To name the senders in your reports, AEGIS asks the DNS server for the names of their addresses. If a record leads to a domain that does not exist, AEGIS asks `data.iana.org` for the responsible registry and then asks that registry about this domain. If an administrator switches on the certificate logs, AEGIS asks `crt.sh` about each domain once a week. Once a day, AEGIS reads the newest version number from `raw.githubusercontent.com`. You can turn this off under **Settings**.

## Pass on a test result

Each mailbox page links to **Test result as text**. It leaves out names, addresses, server names and credentials. Read it once before you share it.

## Maintain

| Task | Command |
| --- | --- |
| Update | `docker compose pull`, then `docker compose up -d` |
| Log | `docker compose logs aegis` |
| Stop | `docker compose down` |
| Delete everything, including stored reports and keys | `docker compose down --volumes` |

Update at least once a month. The image `latest` is built again every week with the present security updates of Python and Debian, also when the version of AEGIS stays the same. AEGIS shows a note on the overview when a newer version exists or when its image is older than 45 days. An image with a plain number such as `0.17.0` never changes and so gets no security updates. If you build AEGIS yourself, run `docker compose build --pull --no-cache` from time to time.

The volume `data` holds the database. The volume `secrets` holds the keys for the stored credentials; without it, mailboxes must be connected again.

### Back up and restore

**Every day by itself.** Create the folder `backup` beside your `compose.yaml` and open the line `- ./backup:/backup` in it. On Linux, AEGIS needs the right to write there: `sudo chown 10001 backup`. After `docker compose up -d`, AEGIS writes one backup a day and keeps the last seven. Settings shows the latest, and an alert tells you if it fails. Let your own backup copy this folder to another computer.

**In the browser.** Settings, **Download a backup**. An administrator confirms it with the password.

**On the command line.**

```
docker compose exec -T aegis /app/bin/python -m aegis backup > aegis-backup.tar
```

All of them work while AEGIS runs and give the same file. **Keep the file as safe as a password:** it contains the reports, the encrypted mailbox credentials and the keys to decrypt them.

To restore, also on a new server with an empty installation:

```
docker compose stop
docker compose run --rm -T aegis /app/bin/python -m aegis restore < aegis-backup.tar
docker compose up -d
```

For a spreadsheet, Settings also offers all report rows as CSV. This file contains no credentials and cannot be restored.

### Undo an update

Before a new version starts for the first time, AEGIS copies the database inside the volume `data` and keeps the last two copies. To go back, first restore the copy, then start the earlier version. Reports read since the update are read again from the mailbox if they are still there.

```
docker compose stop
docker compose run --rm aegis /app/bin/python -m aegis undo-update
```

Then replace `latest` in `compose.yaml` with the number of the earlier version, for example `0.15.1`, and run `docker compose up -d`. Ready-made images exist from version 0.15.1 on. For an older version, check out its commit and build it.

### Nobody can sign in any more

```
docker compose exec aegis /app/bin/python -m aegis reset NAME
```

This turns off the one-time codes of this user and prints an address for a new password.

Updates do not change your `compose.yaml`. When `compose.example.yaml` changes, compare it with your file.

### Change from your own build to the ready-made image

Installations before 0.15.1 built the image from the source code. To change, open your `compose.yaml` and replace the lines `build: .` and `image: aegis` with `image: ghcr.io/patgart/aegis:latest`. Then run `docker compose pull` and `docker compose up -d` **in the same folder**, because Docker finds your data by the name of the folder.

You can also keep building: run `git pull`, then `docker compose up -d --build`.

## Develop

```
pip install -e ".[test]"
pytest tests
```

The tests use simulated servers. The simulated Exchange server performs a real NTLM handshake with channel binding over TLS.

When a new version number reaches the branch `main` and all tests pass, GitHub builds the image and publishes it as `ghcr.io/patgart/aegis`. A published version is never replaced. The workflow **Rebuild** builds the published version again every week from the same source code and publishes it as `latest` and with the date, for example `0.17.0-20270106`. GitHub stops scheduled workflows after 60 days without activity in a repository; turn it on again under **Actions**.

Dependabot suggests new versions of the Python packages, the base image and the actions. They reach users with the next version number.

To report a vulnerability, see [SECURITY.md](SECURITY.md).

Licence: AGPL-3.0-only. [THIRD-PARTY.md](THIRD-PARTY.md) lists what else the image contains. The networks and countries of senders come from the [IPinfo Lite](https://ipinfo.io) data that is part of parsedmarc, under CC BY-SA 4.0.
