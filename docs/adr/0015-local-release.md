# 0015 · Isolate release rehearsals

M14 decision, local container drill verified. A healthy process can serve stale data or
have lost access to the registry. Separate liveness from schema, storage and
index readiness. Check actual authorization and evidence with a second,
synthetic pipeline test. A green process probe alone cannot qualify a release.

Use a single API process with embedded Qdrant on a private volume. A second
writer would contend for the local index lock. Use PostgreSQL peer identity
over a dedicated shared socket. Map the unprivileged API UID to a NOINHERIT
login, with transaction-scoped role selection. Never mount that socket in
an untrusted container. Peer identity trusts the local container host.

Keep test bearer identities in the disposable browser harness. Compose
rejects all bearer tokens. A functional managed identity deployment still
needs separate authorization. Prefer restoring a pre-change snapshot over
destructive inverse SQL. Keep the previous index and app image together
until source checks pass. See the [release procedure](../release.md).
