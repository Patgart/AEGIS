# Network architecture

- Preview ingress listens on loopback by default. UI and API share an origin. Normal TLS termination, trust of forwarded headers and ingress exposure require documented configuration before any pilot.
- PostgreSQL uses a private network and separate runtime/migration roles. No host database port is required for normal operation. Migration and recovery access are operator-controlled.
- Phase 1 DNS verification reaches only the approved resolver through a narrow adapter. Define deployment allowlists and timeout/retry limits. Routine fixtures replace external DNS. Never grant DNS write credentials for inventory.
- Later external adapters specify destination, DNS behavior, redirects, TLS verification, secret scope, rate limits and data class. Establish default-deny egress at the deployment boundary and document how each rule is enforced on the target host.
- Direct SMTP, external AI, public authoritative DNS and public metrics each require network and operational review. Core operation stays available with those integrations disabled.
- A single Compose host shares power, network and storage failure domains. Calculate operational targets from restore and upgrade evidence. Authoritative DNS needs a separately approved resilience model.
