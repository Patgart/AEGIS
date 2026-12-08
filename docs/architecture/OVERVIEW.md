# Architecture overview

The Phase 0 engineering baseline is a modular monolith with React assets and API on one origin, PostgreSQL, and a one-shot migration entry point. Production targets Linux Docker Engine with Compose. The first run uses private local access and synthetic data. Modules include identity, domain inventory, audit and later reporting. Retain the option to scale workers separately with the same application modules when asynchronous workload evidence is available.

```mermaid
flowchart LR
  Browser --> Ingress
  Ingress --> API
  API --> PostgreSQL
  Migrations --> PostgreSQL
  API --> Resolver
  Worker["Phase 2 worker"] -. approved queue design .-> PostgreSQL
```

The product API, schema, process roles and contracts remain reviewable as one release. Separate runtime and migration identities. Establish tenant enforcement before domain or report data. Input parsing and outbound connectors will need dedicated resource and trust boundaries. One Compose host provides a simple operating model with a shared failure domain. Capacity, restore time and upgrade downtime must be measured before production sizing.
