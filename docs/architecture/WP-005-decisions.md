# WP-005 decisions with recommendations (draft, for the PO)

Each decision is one the PO owns or confirms. The recommendation is the developer's reading of the
approved design and the findings so far. None of these is taken as approved.

| ID | Decision | Recommendation | Why |
|---|---|---|---|
| D1 | Is `authz.binding_set` (FOR UPDATE) the single serialisation point for every change, membership, token, role edit and disposition? | Yes, as DEC-089 states. | One lock, taken first, keeps the order of checks and writes simple; the tests exercise it. |
| D2 | Is narrowing a custom role to no permission accepted? | Yes (VAL-17). The role then grants nothing; an empty role cannot be newly bound. | R12 says narrowing is always allowed; the matrix says accepted. |
| D3 | When a domain no group holds is added to a group, is organisation scope required? | Yes. A held domain needs authority over at least one holding group (design 3.3, PO-023). | Otherwise a group manager can pull in an ungrouped domain and see its findings. |
| D4 | Are built-in roles and revoked bindings immutable in the database, and is a deactivated service account final? | Yes, by triggers that apply to every role. The installer alone sets a built-in key. | Application checks can be bypassed by direct SQL; the database must refuse. |
| D5 | Are the store's refusal reasons the HTTP problem `reason`, with the status code mapped as in the fragment? | Yes. 401 for authentication, 403 for permission, 404 for scope, 409 for a concurrent change, 422 for a refused change. | One mapping for all endpoints; tests can check it. |
| D6 | Where does the fresh second factor (15 minutes) live? | In the WP-004 session layer, passed to the policy service as a fact. | The store has no notion of a session; keeping MFA out avoids a second source of truth. |
| D7 | Do the application and migration roles use login credentials from the installer, not superuser? | Yes. Each role has its own credential; the superuser is used only for installation. | The tests run as superuser with `SET ROLE`; production must not. |
| D8 | Which audit sink receives the store's audit records? | WP-006's audit store, in the same transaction. | An audit failure must roll back the change it records (already tested with the draft sink). |
| D9 | Which host and dataset is the reference for DEC-030-f? | The reference host of the installation profile, 1,000 domains, 20 groups, 100,000 findings, plans recorded. | The sandbox numbers are not a guarantee. |
| D10 | Is the digest of a token a plain SHA-256 or keyed? | Keep SHA-256 with unique digests and the grants as the protection; move to a keyed digest with the WP-006 key lifecycle if the PO requires it. | Unkeyed digests detect corruption, not a writer that controls both sides (already noted). |
| D11 | Are the 98 open matrix rows a precondition for integration or for WP-005 closure? | Closure needs them executed; integration of the endpoints can start with the rows marked covered in the fragment. | Keeps the work moving while the HTTP and UI rows wait. |
