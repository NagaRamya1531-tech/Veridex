# Why finding the contract was only half the job

A reviewer wants to know how much the approved ceiling for CTR-044 changed.
A search hit for USD 850,000 is relevant. Quoting it as the current ceiling
would still be wrong. The [public workspace](https://workspace-showcase.up.railway.app/showcase)
must connect a prior amount to the approved USD 900,000 ceiling, compute
the USD 50,000 increase and give the reviewer both sources.

## Publication determines which facts can be used

```mermaid
flowchart LR
    A[Original and digest] --> B[Quarantine]
    B --> C{Admitted for processing?}
    C -->|Yes| D[Parse and preserve locators]
    D --> I{Operator approval and canonical publication}
    I -->|Pass| E[Prepare chunks and index artifacts]
    E --> F{Index publication checks}
    F -->|Pass| G[Approved snapshot]
    C -->|No| H[Withhold]
    F -->|Fail| H
    I -->|Fail| H
```

This simplified lifecycle omits retries and intermediate stage clearances.
[Operator review](milestones/M53.md) binds a decision to an input digest
and predecessor. The public corpus is pinned separately. A successful
upload cannot by itself add a source to the demonstration. Replacing
an input also requires rebuilding dependent artifacts, even when a
[parser retry](milestones/M46.md) only concerns one page.

## What happens when a reader asks

```mermaid
flowchart TD
    A[Request] --> B{Scope}
    B -->|Public| C[Pinned synthetic principal]
    B -->|Private| D[Authenticated principal]
    C --> E[Check grants and publications]
    D --> E
    E --> F[Rank verified sources]
    F --> G{Request and evidence}
    G -->|Search| H[Source references]
    G -->|Recognized fields| I[Validate and compute]
    G -->|Eligible public AI with consent| J[Groq selects lines]
    J --> K[Resolve claims from evidence]
    H --> L[Recheck access]
    I --> L
    K --> L
    L -->|Allowed| M[Release]
    L -->|Revoked| N[Withhold]
    G -->|Missing support| N
```

The diagram shows successful upstream checks. Invalid scope or publication
can stop the request earlier. A citation starts another authorized read.
The [release check](../src/veridex/api/cloud_query.py) narrows the revocation window,
although it cannot recall an answer already on screen.

## Decisions supported by experiments

| Alternative | Observation | Decision |
| --- | --- | --- |
| Enlarge the candidate set | [M12](milestones/M12.md) measured 95.24% Recall@10, 42.86% final evidence coverage and two exact answers on 14 answerable questions. | Measure candidate retrieval, packing and answer quality separately. |
| Run corrective retrieval | At 512 tokens [M15](milestones/M15.md) spent 25 searches against 14 for hybrid while coverage fell from 56.25% to 25%. | Keep corrective routing offline. |
| Prefer hybrid everywhere | [M40](milestones/M40.md) found complete evidence for 77/88 development queries with hybrid, 83 with lexical and 85 with source-aware hybrid. | Offer the latter as an option while retaining BM25 by default. |

These experiments used different inputs. None estimates the probability
that Groq answers a new question correctly. For an open question such as
a notice period paired with an inspection date, [Groq](milestones/M41.md)
can select separate contract and email lines. Reconstructing those lines
prevents invented quotations. A real quotation can still be irrelevant.

## Where the design reaches its limits

The [shared index lock](ARCHITECTURE.md) protects a coherent snapshot
but can make a private read wait for public inference. Before moving
inference outside that lock, test snapshot replacement and grant
revocation during dispatch, then measure queue delay under mixed traffic.
[Registration throughput](milestones/M57.md) cannot answer that question.
Nor does [local recovery](milestones/M60.md) establish a hosted recovery
objective. Both issues matter before accepting confidential tenants.
