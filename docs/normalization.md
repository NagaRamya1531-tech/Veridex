# Canonical normalization

A canonical document keeps a stable identity and a common structure across
formats. A canonical version points to the immutable M2 version, file asset,
and exact M4 extraction. The transformation retains extraction order and
source anchors. Pydantic validates the runtime contract and exposes JSON
Schema through `CanonicalDocument.model_json_schema()` for consumers.
