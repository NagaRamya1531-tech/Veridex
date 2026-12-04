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
