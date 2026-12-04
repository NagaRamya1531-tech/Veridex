# ADR 0005 · Local extraction artifacts

Accepted for local M4. Managed extraction requires separate authorization.

Preserve the parser's source-specific evidence using typed PDF, sheet, slide
and Word locators. The artifact records parser and toolchain versions,
configuration revision, immutable source identity and SHA-256, ordered
elements and coverage. The PostgreSQL artifact row has its own immutable ID
and stores the checksum of the exact serialized payload. M5 will map
source-specific evidence into a canonical document contract.

Use pypdf and pdfplumber for native PDF text and geometry. Use PDFium and
Tesseract selectively when the text layer is missing or visibly corrupt.
Use native Office structures for Excel, PowerPoint and Word. Docling stays
outside worker and CI environments. The measured development comparison
shows why it can help with unruled financial tables and why its memory
cost matters on the development Mac.

Keep the first artifact store in local PostgreSQL to make artifact
publication and job completion one transaction. Each parser attempt
writes into a private temporary directory. The parent validates the
artifact and sends bounded JSON to a guarded database function. A
current, unexpired claim and valid clearance are needed. SQL checks
the source identity, revision, completeness and checksum, and stores
one artifact per asset and configuration. An expired or revoked claim
cannot commit after the last guarded update. A repeated completion
returns the existing outcome. Larger artifacts may eventually justify
a private object store and an atomic database pointer.

The new extraction stage has its own clearance. Existing metadata-only
grants, managed storage mode, and external-processing permissions do
not grant local byte access. The stage preserves quarantine. The worker
can request the original key only for an eligible claim. Its subprocess
inherits no database credentials and receives a trusted local path.
Process limits and an isolated working directory reduce operational
risk. A hardened sandbox, malware policy, and production role review
are future requirements.
