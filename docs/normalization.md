# Canonical normalization

A canonical document keeps a stable identity and a common structure across
formats. A canonical version points to the immutable M2 version, file asset,
and exact M4 extraction. The transformation retains extraction order and
source anchors. Pydantic validates the runtime contract and exposes JSON
Schema through `CanonicalDocument.model_json_schema()` for consumers.

Office tables retain the extractor's grid, spans, and header links. Workbook
numbers use the original numeric text for Decimal conversion when supplied.
The formula and cache are separate source fields. An absent grid entry is
distinct from an emitted empty string or zero. If the extraction cannot
establish whether a null was explicit, the canonical record marks it unknown.
Date normalization is limited to typed ISO date and datetime source values.
Source currency codes are preserved where explicit.

A relationship requires explicit evidence and two registered document
identities in the same corpus. Revision succession uses the registry's
existing predecessor chain. Parent links must be acyclic.

## Local worker and publication

Apply migrations 001–004 to a disposable local PostgreSQL database. Use the
dedicated worker login and the dataset dependency group.

```sh
uv run --locked --group dataset python -m veridex.processing \
  --canonical-local --lease-seconds 60 --deadline-seconds 30
```

A local operator registers the normalization job using the exact corpus,
document, version, asset and SHA-256 from the successful extraction. Insert
the matching development clearance with stage `normalize_document`, scope
`local_normalization` and revision `m5-v1`. The worker verifies the stored
M4 bytes and commits a validated artifact under the current claim. The
operator can inspect states in `veridex.canonical_version_states`.

Approval is a separate local administrative operation. Insert a
`canonical_approvals` record with the exact artifact ID, checksum, eligible
document owner and expected current publication ID. A first publication
expects SQL NULL. After approval, enqueue `publish_document` with the
same source identity and a separate clearance for that stage. The worker
rechecks approval, owner membership, input hashes, lease and expected
pointer under a transaction-scoped document lock. Activation writes one
history row and changes the current pointer in the same transaction. An
outdated approval cannot move the pointer. The previous payload remains
available under the document's current access rules.

An artifact is capped at 32 MiB. Approval and processing do not alter the
M2 receipt or the original asset's quarantine state. M5 uses controlled
operator SQL for submission and approval. The existing application
database role can read published history through RLS. A public version
management endpoint is outside the current implementation.

A simple unambiguous Excel percentage format such as `0.00%` keeps the
stored Decimal as a ratio. For example, stored `0.64` remains `0.64`
with the original display format attached. Other formats stay as source
metadata unless a supported rule applies.
