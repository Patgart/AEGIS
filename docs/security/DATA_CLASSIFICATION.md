# Data classification

| Class | Examples | Handling |
| --- | --- | --- |
| Public | Published documentation and intentionally public DNS observations as standalone records | Preserve source, terms and timestamps. Reclassify when combined with tenant context. |
| Internal | Non-sensitive build metadata, synthetic fixtures, sanitized operational status | Share within project/operations. Exclude tenant identifiers and secret values from externally shared logs. |
| Confidential | Tenant inventory, verification status, aggregate DMARC data, inferred sender relationships, scoped audit metadata | Tenant and role restriction. Encrypt backups and protect transfer. Redact exports, set documented retention and audit access where applicable. |
| Restricted | Password hashes, tokens, private keys, provider secrets, raw sensitive attachments and failure reports | Separate key access, encrypt persistent recoverable secrets, never log, default sensitive collection off. Restrict explicit retention and deletion/purge. |

Pipeline owners record classification at capture, normalized storage, export and backups. Approval precedes sensitive transfers to external or AI providers. Restore tests verify expired records are removed or blocked from access before serving traffic. Production retention, audit horizon and backup expiry remain [decision requests](../coordination/DECISION_REQUESTS.md).
