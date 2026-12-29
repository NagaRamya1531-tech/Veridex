# Release assessment against VERIDEX_SPEC.md

The [specification](../VERIDEX_SPEC.md) describes a larger target than
the public demonstration. This assessment separates behavior available
in an identified environment from experiments. A passing regression
gate does not override a missed quality target.

## Functional coverage

| Requirement | Status | Evidence and boundary |
| --- | --- | --- |
| FR-01 Knowledge base | Implemented | [Persistent indexing](milestones/M8.md) and private uploads. Public records are read-only. |
| FR-02 Formats | Implemented for fixtures | [Extraction](milestones/M4.md) covers PDF, scans, XLSX, PPTX and DOCX. |
| FR-03 Layout and tables | Partial | [Grid parser](milestones/M45.md) measured one aligned grid in two forms. No unrestricted layout or table coverage. |
| FR-04 Provenance | Partial | [Source inspection](milestones/M52.md) exposes supported locators. [Ingestion metadata](../src/veridex/ingestion/contracts.py) permits optional project and period but lacks department. Full business metadata preservation remains open. |
| FR-05 Versions | Partial | [Controlled publication](milestones/M53.md) and [archive comparison](milestones/M48.md) are supported. Same-key replays are idempotent. [New request keys](../tests/test_ingestion.py) can create distinct revisions for identical bytes. |
| FR-06 Reprocessing | Partial | [PDF retries](milestones/M46.md) rebuild dependent chunks. Arbitrary element repair across formats remains open. |
| FR-07 Retrieval | Implemented for evaluation and limited public search | [Lexical, dense and fusion comparison](milestones/M39.md). No general private neural retrieval service. |
| FR-08 Ranking and context | Implemented within bounds | [Source-aware ranking](milestones/M40.md) and [whole-group limits](ARCHITECTURE.md). Development gains need fresh validation. |
| FR-09 Answers | Partial | [Grounded selection](milestones/M41.md) and refusals are demonstrable. General correctness and citation support remain unqualified. |
| FR-10 Access control | Implemented for tested roles | [Grant revocation](milestones/M56.md) and authenticated workspace controls. Confidential tenant assurance remains open. |
| FR-11 Jobs | Implemented | [Durable processing](milestones/M3.md) with bounded recovery. Operator admission remains necessary for hosted processing. |
| FR-12 Evaluation | Partial | [Question set](milestones/M37.md) and [inventory](milestones/M49.md) are separate. No end-to-end quality result across the complete inventory. |
| FR-13 UI and API | Implemented within role limits | [Workspace](milestones/M13.md), [session history](milestones/M54.md) and [accessibility checks](milestones/M55.md). No durable personal history. |
| FR-14 Finance | Partial | [Controlled calculations](milestones/M50.md) support specific comparisons. Open-ended financial analysis remains outside scope. |
| FR-15 Operations | Partial | [Release verification](milestones/M58.md), [session metrics](milestones/M59.md) and [local restore](milestones/M60.md). Hosted disaster recovery remains unverified. |

## Measurements that constrain deployment

- The [original evaluation](milestones/M12.md) exceeded 90% Recall@10
  but yielded two exact answers in 14. The [offline confirmation](milestones/M44.md)
  produced 14/16 exact answers and 15/16 correct anchor sets. The latter
  falls short of 95%. Neither experiment estimates live Groq accuracy.
- The [inventory](milestones/M49.md) reached 100 public and 150 synthetic
  files plus 100 layout pages. A count of verified files cannot establish
  the proposed 95% processing success rate. The [thousand-file test](milestones/M57.md)
  ends at quarantine.
- [Local query timings](milestones/M35.md) do not establish a five-second
  hosted p95 across models, cold starts and concurrent readers. Free quota,
  a shared lock and single-host storage constrain availability.

## Release decision

Suitable for a public synthetic portfolio and a technical walkthrough.
Keep confidential production workloads out of this deployment. Prioritize
fresh, independently labeled answer evaluation, representative ingestion
and mixed query load, then hosted restore and isolation review.

Check [the release PR](https://github.com/NagaRamya1531-tech/Veridex/pull/68)
and [release verification runs](https://github.com/NagaRamya1531-tech/Veridex/actions/workflows/verify-release.yml)
for post-merge evidence. Match the served revision to the reviewed merge.
A green build alone does not confirm deployment or a working provider.
