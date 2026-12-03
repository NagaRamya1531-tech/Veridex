# ADR 0002 · Versioned dataset contracts

Accepted for M1.

Use release-specific JSON manifests and question sets validated by Pydantic.
JSON is easy to review in Git and needs no storage service. Pydantic models
enforce field constraints and type-specific locators at the boundary. The
validator separately checks cross-record invariants such as asset identity,
revision cycles and evidence scope. This separation keeps local validation
portable and creates stable inputs for future ingestion and evaluation.

Keep document bytes outside Git. Pin them by exact source, size and SHA-256.
An acquired original can be verified when recovered from its publisher.
Reproduction depends on continuing upstream availability and the effects of
future publisher changes. Use a new dataset release to accept changed bytes.

Generate synthetic companion files from one versioned business dataset and
preserve the supplied Horizon report unchanged. Explicit links preserve the
difference between a revision and another representation of the same state.
Money uses decimal arithmetic before writing document values. Pinned Office
and PDF tools live in a separate locked dependency group. ZIP metadata,
document timestamps, and PDF rendering parameters are controlled so a rerun
can be compared at the byte level in the tested environment.

Keep reviewed ground truth tied to source evidence rather than retrieval
chunks. Record structural and semantic checks separately. The small
public/Meridian split protects connected document families and limits what
comparisons can be made across the two splits.
