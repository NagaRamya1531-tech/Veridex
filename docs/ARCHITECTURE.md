# Veridex component guide

```mermaid
flowchart LR
    Browser[React and TypeScript] --> API[Loopback FastAPI]
    API --> Identity[Demo identity map]
    Identity --> Registry[PostgreSQL app role and RLS]
    API --> Store[Private local originals]
    Registry --> Jobs[Leased jobs]
    Jobs --> Worker[Local worker]
    Store --> Worker
    Worker --> Index[Embedded Qdrant]
    API --> Reports[Versioned offline results]
```

The demo entry point injects local services into the existing application. It rejects non-loopback peers, wrong server addresses, untrusted Host and cross-origin requests. A selectable identity is suitable only on a trusted machine. The operator owns migrations, fixture grants and clearance records. User reads and writes use the restricted registry transaction. The normal release never imports the operator.

## Data pipeline

```mermaid
flowchart LR
    Inspect[Inspect and hash] --> Register[Quarantine and register]
    Register --> Extract[Isolated parser and OCR]
    Extract --> Normalize[Canonical elements and locators]
    Normalize --> Consent[Owner approval bound to digest]
    Consent --> Publish[Current publication]
    Publish --> Chunk[Token windows and source spans]
    Chunk --> Embed[Offline fake vectors]
    Embed --> Verify[Stage and verify index]
    Verify --> Switch[Active index pointer]
```

The idempotency key binds an upload to its request. Worker claims expire and stale tokens cannot commit results. Approvals name the artifact and previous publication. This protects concurrent revisions. The demo generates fixtures from reviewed Meridian inputs and records SHA-256 values in .veridex/demo/fixtures/manifest.json. New uploads require local processing consent and a separate publication action.

## Retrieval

```mermaid
flowchart LR
    Query --> Scope[Authorized current versions]
    Scope --> BM25[Lexical candidates]
    BM25 --> Rank[Word and adjacent pair matches]
    Rank --> Pack[Pack complete source groups]
    Pack --> Validate[Clause validation or Decimal reconciliation]
    Validate --> Recheck[Recheck active evidence]
    Recheck --> Cite[Preview by document and chunk ID]
    Recheck --> Abstain[Withhold unsupported claims]
```

RLS limits the accessible publications. Source previews reconstruct a digest-checked chunk set. Version and locator labels come from its anchors. The financial adapter checks table headings, period, subtotals and reported utilization. Contract generation accepts a verbatim supported clause. The local model can propose a line but cannot authorize evidence.

The experiment lab reads frozen rankings and final keys. M09 compares BM25, LSA and reciprocal rank fusion. M10 evaluates reranking and context limits. M12 separates retrieval, packing and answer failures. M15 adds a bounded corrective retry and adaptive routing. None changes serving. Health probes inspect the live app connection, index and worker. Queue totals reflect the visible workspace snapshot.
