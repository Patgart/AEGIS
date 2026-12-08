# Product scope

| Area | Capability and sequencing |
| --- | --- |
| Administration | Local identity, tenant isolation, RBAC, inventory and audit foundations in Phase 1. Service accounts, granular permissions, OIDC, optional SAML, credential management, policy controls and recovery mature in Phases 5 and 10. |
| Collection | Manual and authenticated API submission for the MVP. Microsoft Graph, IMAP/OAuth2 and optional SMTP follow. Validate, normalize, deduplicate, retry, retain and purge with provenance. DMARC failure reports are disabled by default and need explicit approval to enable. |
| Authentication | MVP aggregate DMARC analytics; then SPF recursion and optimization, DKIM selectors and keys, DMARC policy, ARC and indirect flows, configuration generation and enforcement readiness. Transport checks and BIMI follow their phases. |
| Domain security | Verify domains in Phase 1. Add subdomain inventory, DNS change history, DNSSEC, certificate and CT monitoring, dangling-record indicators, registration/expiry and explainable posture assessment. Potential takeover findings use passive evidence. |
| Sender intelligence | Discover and classify senders and indirect flows. Add reverse DNS, RDAP/ASN/provider evidence, authorization, history and confidence. |
| Threat and reputation | Assess IP/domain reputation, blocklists, spoofing indicators, lookalikes, typosquats and Unicode, with optional feeds and evidence-based prioritization. |
| SecOps | Findings lifecycle, ownership, investigations, recommendations, exceptions, alerting, anomaly detection, audit, scheduled reports, PDF/CSV and management views. |
| Transport | MTA-STS, TLS-RPT, SMTP DANE and certificate findings. |
| Managed services | Optional DNS provider adapters, change preview, approval and rollback. Hosted DMARC, SPF, DKIM, MTA-STS and BIMI require separate operational review. |
| AI | Optional provider adapter and local Ollama integration. Suggestions, summaries, explanations, analysis and executive reporting are auditable advisory outputs. No action permissions over DNS, enforcement, sender authorization or external actions. |

Phases 0–1 establish the platform. MVP acceptance requires the Phase 2 manual/API analytics slice. Review production eligibility separately. Full phase tracking is in the [roadmap](ROADMAP.md).
