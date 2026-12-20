# ADR 0011 · Keep hybrid order by default and pack complete sources

A budget cut can orphan a table header or omit a qualification. M6 has
precise spans but no dependable dependency map for exceptions. Admit the
entire active chunk set in source order on its first hit or skip it and try
the next source. This sacrifices coverage for large documents. It protects
only information present in that chunk set. Cross-document dependencies
and extraction losses remain open. Section packing needs explicit links.

Call veridex.context.assemble with an app connection, trusted actor, corpus,
query, pinned M6 encoding and positive evidence budget. Hybrid depth defaults
to 20 and the item cap to five. The optional CPU score counts distinct
case-folded query words plus twice the matching adjacent word pairs.
Stable ties retain retrieval order. A neural scorer would add model and
memory requirements. The [comparison](../milestones/M10.md) supports
retaining the simpler default.

Migration 008 exposes only live authorized chunk payloads and digests via
the indexer's document policies and M8 source checks. Verify the digest
and identity. Compare READ COMMITTED publication snapshots before ranking,
before packing and at return. Discard results on drift. This scans visible
sources and is intended for the small local corpus. Reauthorize separately
before any subsequent inference or source access.

Collapse repeated IDs and exact text-plus-span duplicates within a source.
Keep distinct anchors and partial overlap. The token count covers the
exact compact JSON payload including IDs and escaping. Empty selection
returns an empty string. Treat text as untrusted data. Server-side items
map IDs to corpus, document, version, publication, chunk set and typed M6
element spans including locators and offsets. Reserve prompt and answer
space separately. No generation occurs here.
