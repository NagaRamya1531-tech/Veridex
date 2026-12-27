# ADR 0017 — Presentation-only evidence reading view

Status: proposed by M30, pending acceptance.

## Context

The verified hosted finance demonstration correctly retrieves the approved
amount from CR-017, but the source inspector displays serialized canonical
cell JSON. The email demonstration renders repeated extracted lines and two
legacy synthetic titles show escaped punctuation. This prevents nontechnical
reviewers from validating the answer quickly. The exact current source text,
identity, digest, grants and locator are authoritative and must not be changed.

## Decision

Use a shared React evidence reader in anonymous and authenticated previews.
A cell grid is a read model, not a spreadsheet evaluator: render only complete
canonical cell lines with valid A1 coordinates, single-cell spans and exactly
matching single-sheet source labels. Do not manufacture values or infer merged
cells, table boundaries, missing cells, or formulas. A missing displayed
intersection is labeled "Not included" and is distinct from an empty or
unknown source cell. Bound serialized size, cell count and grid dimensions.
Ambiguous or mixed text remains exact source text. Preserve the original
canonical text unchanged behind the Exact source control.

Highlight only matching identifier tokens and exact decimal tokens from the
verified answer, using string arithmetic instead of floating-point conversion.
Treat highlights as navigation hints, not proof of semantic relevance or
verified arithmetic operands. Never execute formulas, HTML or URLs. For email
provenance, fold only exact repeated long lines in place, with an accessible
inline disclosure. Retain original ordering, text and the raw view. Whitespace
and distinct lines are not normalized. Repair only the two known display titles
in the reviewed public corpus and preserve original values for search.

We considered introducing structured preview metadata to the API, a full
workbook/PDF viewer, and destructive deduplication in normalized artifacts.
Those would expand access or alter publication contracts. This first vertical
slice makes no server, index, database, authorization, dependency or provider
change. It is not a replacement for a file viewer; unsupported structures remain
verbatim and later redesigned typed APIs require separate scope and tests.
