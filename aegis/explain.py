"""Plain explanations: why a finding is a problem, and what each check means."""

import json

# Key of the finding, up to the first colon -> why it matters.
WHY = {
    "no-domain": "Mail to this domain cannot arrive and its website cannot be found. If the registration has expired, somebody "
                 "else can register the domain and receive your mail.",
    "dmarc-multiple": "The standard tells receivers to ignore DMARC completely when they find more than one record. The domain is "
                      "then as unprotected as without any record, although it looks protected.",
    "dmarc-missing": "Anybody can write your domain into the From line of a mail. Without DMARC, receivers have no instruction what "
                     "to do with such mail, and you never learn that it happens. Large providers also demand DMARC from bulk senders.",
    "dmarc-invalid": "Receivers skip a record they cannot understand. The domain is then unprotected, although a record exists.",
    "dmarc-none": "Criminals can send invoices or password requests with your domain in the From line. With p=none, receivers "
                  "treat such mail as if you had said nothing, so it can reach the inbox of your customers and colleagues. "
                  "The setting is right for collecting reports, but it does not protect anybody.",
    "dmarc-testing": "Receivers that follow the current standard apply a weaker policy than the one you published. "
                     "Forged mail can still get further than you expect.",
    "dmarc-subdomains": "Forgers simply use a subdomain, for example invoice.yourdomain, even one that does not exist. "
                        "To the reader it looks like your company.",
    "dmarc-pct": "The policy looks strict, but at these receivers a part of the forged mail is treated more mildly. With pct=0 that is all of it.",
    "dmarc-np": "Forgers can invent a name such as payment.yourdomain. To the reader it looks like your company, and no server of yours is needed.",
    "rua-missing": "Without reports you do not see who sends as your domain. You cannot tell whether a stricter policy would "
                   "block your own mail.",
    "rua-elsewhere": "Everything AEGIS says about your mail comes from the reports. Without them, it can check only DNS and cannot tell "
                     "you who sends as your domain or when a stricter policy is safe.",
    "rua-permission": "Receivers check this permission, so that nobody is flooded with reports of other domains. Without it, the "
                      "reports are not sent and you miss what happens to your mail.",
    "mx-dead": "Sending servers try this server and get no connection. If no other server is left, mail to you is returned after "
               "some days.",
    "spf-multiple": "SPF tells receivers which servers may send for you. Two records count as an error, so SPF helps none of your "
                    "mail. Only mail with a valid DKIM signature still passes DMARC.",
    "spf-missing": "SPF tells receivers which servers may send for you. Without it, your mail depends on DKIM alone, and some "
                   "receivers put it into spam or refuse it.",
    "spf-syntax": "One wrong entry makes the whole record invalid, not only this entry. Mail that relies on SPF then fails DMARC.",
    "spf-lookups": "Each include, a or mx entry costs receivers a DNS lookup. The standard allows ten, to protect DNS from overload. "
                   "Beyond that, SPF counts as an error for all your mail, even from servers that are listed correctly.",
    "spf-void": "Entries for names that no longer exist are often left over from old services. The standard lets receivers stop after two "
                "lookups without a result. SPF then counts as an error for all your mail.",
    "spf-mx": "To check an mx entry, receivers look up every mail server it names. The standard allows ten. With more, SPF counts as an "
              "error, even for servers that are listed correctly.",
    "spf-ptr": "ptr is slow and unreliable, because it depends on the reverse DNS of each sending server. Some receivers skip it, so mail "
               "that relies on it may fail.",
    "spf-ignored": "A server that is listed only in the ignored part is not permitted, although the record seems to name it.",
    "spf-include": "Receivers must read this entry to judge your mail. When it is not valid, the check ends with an error, so also "
                   "senders that are listed after it fail.",
    "spf-all": "SPF is meant to name your servers. This record names all servers of the world, so forged mail passes SPF, and "
               "through it also DMARC.",
    "spf-wide": "Anybody with a server in this range passes SPF as your domain, and through it also DMARC. A strict policy does not stop such mail.",
    "mta-sts-policy": "MTA-STS makes other servers deliver mail to you only over a verified encrypted connection. Without the policy "
                      "file, that protection is off, although DNS announces it.",
    "mta-sts-mx": "Servers that follow MTA-STS deliver only to the mail servers named in the policy. Mail for the missing ones waits "
                  "and is returned in the end.",
    "mta-sts-off": "In this mode, an attacker in the network path can still switch off the encryption of mail to you. The record in DNS looks "
                   "like protection, but there is none.",
    "mta-sts-record": "Senders read the policy only if this record is correct. Otherwise they deliver as if you had no MTA-STS.",
    "tls-rpt-invalid": "Senders ignore a record they cannot use. You then never learn that servers failed to deliver to you over an encrypted "
                       "connection.",
    "dane-invalid": "Senders that use DANE read this record to verify the mail server. If they cannot use it, the protection is off. If its signature is "
                    "wrong, they hold the mail back and return it in the end.",
    "tls-failing": "Without a working encryption, others can read or change this mail on its way. If your MTA-STS policy is enforced or you use DANE, "
                   "these senders do not deliver at all, and the mail is returned to them after some days.",
    "spf-misses-sender": "Mail from these servers passed because SPF allowed them. Now receivers see them as not permitted. "
                         "With a strict DMARC policy, mail without a DKIM signature goes to spam or is refused.",
    "sender-drop": "Mail that receivers used to accept as yours no longer proves that it is yours. With a strict policy it goes to spam or is "
                   "refused, and people notice only when answers stay away.",
    "sender-new": "Either somebody in your company started a service that sends as you and is not set up for it, or somebody forges your "
                  "domain. The first needs a repair before you choose a stricter policy, the second is what that policy stops.",
    "sender-spf-only": "SPF checks which server delivered a mail. When somebody forwards it, another server delivers it and SPF fails. "
                       "A DKIM signature stays valid. Without it, a stricter policy puts forwarded mail of this sender into spam or refuses it.",
    "dkim-missing": "Receivers read this key from DNS to check the signature on your mail. Without the key every signature counts as "
                    "invalid, and mail that relies on DKIM fails DMARC.",
    "dkim-weak": "A key this short can be calculated by an attacker, who can then sign mail as you. Receivers therefore must not "
                 "accept such signatures, so your own mail loses its DKIM proof.",
    "reports-stopped": "Without new reports, AEGIS cannot see new senders, failures or forged mail. All results about your mail "
                       "slowly become out of date.",
    "watch": "The change was probably meant to help, but some mail now fails that passed before. If it is yours, receivers may put it "
             "into spam or refuse it.",
    "change-ns": "Whoever runs the name servers can redirect your website and your mail and can prove to others that the domain is theirs. "
                 "This is the first step when a domain is stolen, but also a normal step when you change the provider.",
    "change-mx": "Whoever runs the mail servers can read mail to you, also the links that reset passwords. A normal reason is a new mail "
                 "provider or mail security service.",
    "change-ds": "Without the right entry, receivers no longer notice forged DNS answers, or they treat the whole domain as if it did not "
                 "exist. A normal reason is a new key or a new DNS provider.",
    "change-dmarc": "A weaker policy lets more forged mail with your domain in the From line reach its readers. Attackers who get into a DNS "
                    "account do this first, but it can also be a step back that you chose.",
    "dead": "A record that leads to a name nobody controls is an open door. Whoever gets that name can publish a website, receive "
            "mail or send mail in your name, depending on the record. If the name cannot be taken over, the record is only a leftover.",
    "ns-single": "The name server answers where your mail and website are. While it is down or unreachable, nobody finds either.",
    "dnssec-broken": "DNSSEC signs your DNS answers against forgery. When the signature does not match, servers that check it treat "
                     "the whole domain as if it did not exist. That covers mail, website and all subdomains.",
    "dnssec-expiring": "DNSSEC signatures are valid only for a limited time and must be renewed. After the end date, servers that check "
                       "them treat the whole domain as if it did not exist.",
}


TAGS = {
    "v": "The version. It must come first.",
    "p": "What receivers should do with failing mail.",
    "sp": "The same for subdomains without a record of their own. Without it, they follow p.",
    "np": "The same for subdomains that do not exist.",
    "rua": "Where receivers send their daily reports, which AEGIS needs.",
    "ruf": "Where receivers may send single failed mails. Hardly any do, and such reports can hold private content.",
    "adkim": "How exactly the signing domain must match the From address.",
    "aspf": "How exactly the technical sender must match the From address.",
    "fo": "Which failures lead to a report about a single mail.",
    "t": "Test mode.",
    "psd": "Whether this is a public suffix, under which others register domains.",
    "pct": "Once meant a share of the mail. The present standard has dropped it, but some receivers still obey it.",
    "ri": "The wish for a time between reports. The present standard has dropped it.",
    "rf": "The format of failure reports. The present standard has dropped it.",
}
SAYS = {
    ("p", "none"): "Nothing happens to failing mail. You only get reports.",
    ("p", "quarantine"): "Receivers should treat failing mail as suspicious, usually as spam.",
    ("p", "reject"): "Receivers should refuse failing mail.",
    ("sp", "none"): "Nothing happens to failing mail of subdomains.",
    ("sp", "quarantine"): "Failing mail of subdomains should go to spam.",
    ("sp", "reject"): "Failing mail of subdomains should be refused.",
    ("adkim", "r"): "A signature of a subdomain counts too.",
    ("adkim", "s"): "Only a signature of exactly the same domain counts.",
    ("aspf", "r"): "A technical sender in a subdomain counts too.",
    ("aspf", "s"): "Only a technical sender in exactly the same domain counts.",
    ("t", "y"): "Test mode: receivers should apply the next weaker policy.",
    ("t", "n"): "No test mode. The policy applies.",
}


def tags(record: str) -> list[tuple[str, str]]:
    """The parts of a DMARC record, each with its meaning."""
    found = []
    for part in filter(None, (p.strip() for p in record.split(";"))):
        name, _, value = (s.strip().lower() for s in part.partition("="))
        found.append((part, SAYS.get((name, value)) or TAGS.get(name) or "Not part of the standard. Receivers ignore it."))
    return found


def why(key: str) -> str:
    return WHY.get(key.partition(":")[0], "")


# (area, check, findings that belong to it, record kinds it reads, what it means)
POINTS = (
    ("forgery", "DMARC policy", ("dmarc-multiple", "dmarc-missing", "dmarc-invalid", "dmarc-none", "dmarc-testing", "dmarc-pct", "change-dmarc"), ("DMARC",),
     "DMARC tells receivers what to do with mail that uses your domain in the From line without permission: none only reports it, "
     "quarantine puts it into spam, reject refuses it. A mail passes when SPF or DKIM succeeds for your own domain."),
    ("forgery", "Subdomains", ("dmarc-subdomains", "dmarc-np"), ("DMARC",),
     "The policy also covers subdomains unless the record says otherwise with sp. A weaker rule there would leave them open to forgery."),
    ("forgery", "Report addresses", ("rua-missing", "rua-permission", "rua-elsewhere"), ("DMARC",),
     "Receivers send daily summaries to the rua address. They show who sends as your domain and are the basis for everything AEGIS "
     "says about your mail. An address at another domain needs a permission record there."),
    ("mail", "Mail servers", ("mx-dead", "dead:mx", "change-mx"), ("MX",),
     "MX records name the servers that receive your mail. AEGIS checks that each has an address."),
    ("mail", "SPF record", ("spf-multiple", "spf-missing", "spf-syntax", "spf-lookups", "spf-include", "spf-all", "spf-wide", "spf-void", "spf-mx", "spf-ptr",
                            "spf-ignored"), ("SPF",),
     "SPF lists the servers that may send for your domain. There may be only one record, it must be free of errors, and receivers "
     "may need at most ten DNS lookups to read it. At most two of them may find nothing, and an mx entry may lead to at most ten servers."),
    ("mail", "SPF covers your senders", ("spf-misses-sender",), ("SPF",),
     "AEGIS takes the senders that passed SPF in the last 30 days and checks each against today's record. This shows a lost entry "
     "before the next reports arrive."),
    ("mail", "DKIM keys", ("dkim-missing", "dkim-weak", "sender-spf-only"), ("DKIM",),
     "Your mail systems sign mail, and receivers check the signature with a key from DNS. AEGIS learns the keys from the reports and "
     "checks that each is still published. 2048 bits are recommended, 1024 bits are the minimum that receivers accept."),
    ("mail", "MTA-STS", ("mta-sts-policy", "mta-sts-mx", "mta-sts-off", "mta-sts-record"), ("MTA-STS",),
     "MTA-STS makes other servers deliver mail to you only over a verified encrypted connection. Without it, an attacker in the "
     "network path can switch the encryption off. It is optional and does not influence DMARC."),
    ("mail", "TLS reports", ("tls-rpt-invalid",), ("TLS-RPT",),
     "With a TLS-RPT record, other servers report to you when an encrypted delivery failed. It is optional and useful together with MTA-STS."),
    ("mail", "DANE", ("dane-invalid",), (),
     "DANE does the same as MTA-STS with signed DNS records. It needs DNSSEC for your domain and for the names of the mail servers. AEGIS checks the "
     "records and their signatures. It does not connect to the mail servers, so it cannot see whether the certificate fits. It is optional."),
    ("mail", "Encrypted delivery", ("tls-failing",), (),
     "If you publish a TLS-RPT record, large providers report every day whether they could deliver to you over an encrypted connection."),
    ("mail", "Mail keeps passing", ("sender-drop", "sender-new"), (),
     "AEGIS compares the latest three days of reports with the weeks before, for each sender on its own. It also tells you when a sender "
     "that nobody has seen before fails."),
    ("mail", "Reports arrive", ("reports-stopped",), (),
     "AEGIS notices when reports came regularly and then stop, for example because the mailbox is full or the rua address was changed."),
    ("names", "Names lead to living targets", ("dead",), (),
     "An alias (CNAME) or SPF entry can lead to a service you no longer use. If somebody else can get that name, they control yours. "
     "AEGIS cannot list all your names. It checks those in your reports and mail records, about sixty common ones and the ones you add, for example from a zone export. It notices "
     "targets that no longer exist in DNS, but not a closed account behind a target that still answers."),
    ("dns", "Name servers", ("no-domain", "ns-single", "dead:ns", "change-ns"), ("NS",),
     "Name servers answer all questions about your domain. There should be at least two, and each must exist."),
    ("dns", "DNSSEC", ("dnssec-broken", "dnssec-expiring", "change-ds"), ("DS",),
     "DNSSEC signs DNS answers, so that nobody can forge them on the way, for example to redirect your mail. It is optional. "
     "Once it is switched on, wrong or expired signatures make the domain unreachable."),
    ("dns", "CAA", (), ("CAA",),
     "CAA names the authorities that may issue certificates for your domain. Without it, every public authority may. It is optional "
     "and makes it harder to get a false certificate."),
)
OPTIONAL = {"MTA-STS": "MTA-STS", "TLS reports": "TLS-RPT", "CAA": "CAA"}


def points(state, findings, records) -> list[dict]:
    """Every check with its result. What could not be checked is never shown as good."""
    if not state or not state["checked_at"]:
        return []
    facts, result = state["facts"], []
    servers = facts.get("incoming", {}).get("dane", [])
    values = {}
    for r in records:
        values.setdefault(r["kind"], []).extend(json.loads(r["value"] or "[]"))
    failed = {r["kind"] for r in records if r["error"]}

    def owner(key):
        """The most specific check for a finding."""
        fits = [(len(p), title) for _, title, prefixes, _, _ in POINTS for p in prefixes if key == p or key.startswith(p + ":")]
        return max(fits)[1] if fits else ""

    found = {}
    for f in findings:
        found.setdefault(owner(f["key"]), []).append(f)
    for area, title, _, kinds, text in POINTS:
        known = state["areas"].get(area, {})
        doubt = bool(known.get("reasons")) or known.get("state") == "unknown"
        mine = found.get(title, [])
        if mine:
            worst = min(mine, key=lambda f: ("critical", "high", "medium").index(f["severity"]))
            tag, short = ("warn" if worst["severity"] == "medium" else "bad"), worst["title"]
        elif state["internal"] or failed & set(kinds) or doubt:
            tag, short = "info", "Not fully checked"
        elif title in OPTIONAL and not values.get(OPTIONAL[title]):
            tag, short = "info", "Not used, optional"
        elif title == "MTA-STS" and facts.get("mta-sts") != "enforce":
            tag, short = "info", "Test mode, not enforced" if facts.get("mta-sts") == "testing" else "Not fully checked"
        elif title == "DANE" and any(s["state"] != "ok" for s in servers):
            tag, short = "info", "Only for some servers" if any(s["state"] == "ok" for s in servers) else "Not used, optional"
        elif title == "DANE" and not servers:
            tag, short = "info", "Not used, optional"
        elif title == "Encrypted delivery" and not facts.get("tls"):
            tag, short = "info", "No trusted TLS report yet"
        elif title == "DNSSEC" and facts.get("dnssec", {}).get("state") != "ok":
            tag, short = "info", "Not used, optional"
        elif title == "Subdomains" and facts.get("dmarc", {}).get("policy") not in ("quarantine", "reject"):
            tag, short = "info", "As weak as the policy above"
        elif reason := _no_evidence(title, facts):
            tag, short = "info", reason
        else:
            tag, short = "good", f"OK, {_lookups(facts['spf'])} lookups" if title == "SPF record" and facts.get("spf") else "OK"
        result.append({"area": area, "title": title, "tag": tag, "short": short, "text": text, "detail": _detail(title, facts, values)})
    return result


def _no_evidence(title, facts) -> str:
    """These checks need reports. Without them, nothing can be called good."""
    seen = facts.get("reports", {})
    if title == "Report addresses" and not facts.get("dmarc"):
        return "No DMARC record"
    if title == "Names lead to living targets":
        return f"{sum(n['exists'] for n in facts.get('names', []))} known names lead somewhere"
    if title in ("SPF covers your senders", "DKIM keys", "Reports arrive", "Mail keeps passing") and seen.get("untrusted"):
        return "No trusted reporter yet"
    if title == "SPF covers your senders" and not seen.get("senders"):
        return "No sender seen yet"
    if title == "DKIM keys" and not facts.get("dkim"):
        return "No key seen yet"
    if title in ("Reports arrive", "Mail keeps passing") and seen.get("days", 0) < 15:
        return "Too few reports to tell"
    return ""


def _lookups(found) -> str:
    return f"{'' if found.get('certain', True) else 'at least '}{found['lookups']} of 10"


def _detail(title, facts, values) -> str:
    """What AEGIS saw for this domain."""
    if title == "DMARC policy" and facts.get("dmarc"):
        return f"Your policy is {facts['dmarc']['policy'] or 'missing'}, published at {facts['dmarc']['from']}."
    if title == "Report addresses" and facts.get("dmarc", {}).get("permissions"):
        said = {"ok": "has the entry that allows them", "missing": "lacks the entry that allows them", "unknown": "could not be asked"}
        return "Reports go to other domains: " + ", ".join(f"{p['host']} {said[p['state']]}" for p in facts["dmarc"]["permissions"]) + "."
    if title == "Subdomains" and facts.get("np"):
        now = facts["np"]["now"]
        return {"wildcard": "Every subdomain seems to exist, because a wildcard record or your DNS provider answers for all names. The rule np for invented "
                            "subdomains therefore has no effect here.",
                "done": "Forged mail from subdomains that do not exist is refused."}.get(facts["np"]["state"], f"For subdomains that do not exist, the policy is {now}.")
    if title == "Mail servers":
        return f"{len(values.get('MX', []))} found." if values.get("MX") else "None are named."
    if title == "SPF record" and facts.get("spf"):
        found = facts["spf"]
        text, unused = f"It needs {_lookups(found)} allowed lookups.", found.get("unused")
        if "void" in found:
            text += f" {found['void'] or 'None'} of them {'find' if found['void'] > 1 else 'finds'} nothing, 2 are allowed."
        if found.get("size", 0) > 450:
            text += (f" All TXT records of this name together need about {found['size']} bytes. The standard advises to stay below 450, because "
                     "some networks lose larger answers. Delete TXT records that no service needs any more.")
        if unused:
            text += (f" No mail in the reports of the last 90 days needed {', '.join(unused[:5])}. If you no longer use the service, remove the "
                     "entry. Everybody it allows can send as you. Mail inside your company or to receivers without reports is not visible here.")
        return text
    if title == "DKIM keys":
        keys = facts.get("dkim") or {}
        if not keys:
            return "The reports of the last 30 days name no key of this domain."
        short = [name for name, bits in keys.items() if bits and 1024 <= bits < 2048]
        text = f"{len(keys)} {'key is' if len(keys) == 1 else 'keys are'} in use."
        if short:
            text += (f" With fewer than 2048 bits: {', '.join(short[:5])}. They work, but replace them with 2048 bits when you "
                     "or the provider next renew them.")
        return text
    if title == "Names lead to living targets":
        return f"{sum(n['exists'] for n in facts.get('names', []))} names exist and were checked."
    if title == "Name servers" and values.get("NS"):
        return f"{len(values['NS'])} found."
    if title == "DNSSEC" and facts.get("dnssec"):
        return facts["dnssec"]["text"]
    return ""
