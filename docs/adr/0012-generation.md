# 0012 · Bound local generation to verifiable source fields

M11 uses a local experiment under the owner's restriction on external
document processing. The specification's OpenAI production candidate
remains unevaluated. No weights or model licenses are redistributed.

Free-form synthesis could cover more questions but checking citation IDs
alone cannot establish entailment. For three exact CTR-044 questions,
Gemma selects a numbered line or abstains. The backend accepts one
strictly typed claim only when its ID, entire quote, approved contract
heading and requested label match. Distinct values conflict. Quoting an
approved source cannot establish its factual accuracy or detect every
exception. Present returned source text as untrusted data.

Use generation.query with a trusted actor and corpus. Rebuilding M10
context three times costs latency but checks the complete passage and
anchor before provider use and again before release, even on provider
failure. A change discards the response. A revocation after the final
read remains possible. A later source preview must authorize again.
The lower-level answer loader is a trusted dependency, never client input.

The Horizon calculation bypasses inference. Require at least one complete labeled
USD table for the approved period and version. Check Q2 plus Q3 against
cumulative spend, subtract spend from budget and divide spend by budget
for utilization. Use Decimal precision 40 and half-up rounding to 0.01
percentage points. Verify reported totals and cite both operand lines.
This parser requires the specific page layout. Split tables, canonical
cell JSON and arbitrary spreadsheets need separate validated adapters.

A passage may contain several contracts or reports. Reject mixed sections
instead of inferring ownership from the nearest matching line. Accept one
ordered CTR-044 clause sequence, with the optional known title. For finance,
require the period, document and table in sequence, either as a compact
extract or with the known page title and executive summary structure.
This sacrifices recall on reformatted pages. Require a plain USD ceiling and reject embedded contract or project IDs.
The executive summary must match all four table amounts
for the full page. Only the table supplies operands and reconciliation.

Check the end of the financial section too. Allow an empty suffix or,
on the full page, the exact two-line qualification about commitments
and posted expenditure. Unexpected text may override a verified number.
Before selecting a contract quote, abstain if any unsupported passage
mentions CTR-044 or the requested field. This may reject unrelated
mentions but avoids silently dropping a competing clause. Only distinct
values from supported sections establish an explicit conflict.

A provider can decline to choose a clause. Its conflict status alone cannot
establish a disagreement. Require competing values in validated source
clauses before declaring a contract conflict. Screen every clause for
change language and restrict supplier and notice syntax so an embedded
amount or nested field cannot silently revise a ceiling. This conservative
English fixture grammar rejects some legitimate names and notice formats.
It cannot interpret arbitrary amendments or guarantee paraphrase detection.

## Companion evidence after M11-09

Keyword screening missed contradictory currency metadata and withdrawals.
Supersede the earlier mention filter and supplier grammar. Require the
verified CTR-044 supplier when present. Every companion must parse under
the supported contract grammar or belong to the reviewed supplier PDF.
For Horizon, allow a bare report ID, which asserts no value. Reconcile multiple
tables as described below. Any other companion requires a reviewed set of pages.

Reproduce the page fingerprints by verifying each PDF against the file
digest in scripts/evaluate_generation.py, then hashing each pypdf
page.extract_text() encoded as UTF-8 with SHA-256. Require page one and
allow any subset of the same fixture's reviewed later pages. This binds
the repeated totals on Horizon page two to the corresponding primary
table. A changed page or unrelated passage may suppress a valid answer.
The fingerprints cover text only. Trusted loading, source anchors and
fresh access checks remain necessary. Production support for new reports
would require structured version and amendment reconciliation.

## Numeric agreement after M11-10

Compare validated USD ceilings as Decimal while retaining the exact
evidence ID and line for quote validation. For each complete Horizon table,
validate the summary and utilization numerically. Compare all five
amounts across tables because different quarterly inputs can yield
the same balance. Cite the first agreeing table in retrieval order.
An incomplete section or duplicate row leaves the structure uncertain,
so abstain. A failed numeric reconciliation or disagreement between
complete tables establishes a conflict. Never splice rows across passages.
