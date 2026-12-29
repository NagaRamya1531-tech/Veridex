# Demonstrating Veridex in a technical interview

## A 90-second walkthrough

**First 20 seconds.** Open [Project Horizon](https://workspace-showcase.up.railway.app/showcase).
Explain the risk of approving a budget using an obsolete contract.
Ask “Does the approved contract ceiling for CTR-044 match Amendment A?”
Show the [two amounts behind a ceiling change](PORTFOLIO_CASE_STUDY.md)
and explain why arithmetic needs both operands and their provenance.

**Next 40 seconds.** Follow the [Groq example](../README.md#try-it-in-a-minute).
Use only the fictional question. Compare the termination clause with
the first claim, then open the email for the second. If the service
is asleep or quota is exhausted, use the [recording](images/walkthrough.webm)
and identify it as a prior run.

**Last 30 seconds.** Switch to **Ask a question**. Ask for the approved amount for CR-999. Explain
why an unsupported identifier must lead to a refusal. Contrast that
with INV-072, where records exist but disagree.

## Questions worth preparing for

### Why use a model if the server already extracts fields?

A named financial field has a known type and validation rules.
A question combining a notice period with a date in an email has
more possible phrasings. [Groq](milestones/M41.md) selects evidence
for eligible public questions after consent. The server resolves the
selected lines. A valid reference can still be a poor answer.
Private questions stay on the deterministic path.

### What failed in the retrieval experiments?

Draw the boundary between candidates, packed evidence and the answer.
In [M12](milestones/M12.md) high candidate recall coexisted with just
two exact answers out of 14. In [M40](milestones/M40.md) adding source
hints improved hybrid evidence coverage from 77 to 85 of 88 development
queries. A fresh family split would test whether those hints transfer.

### Would you deploy the offline reader?

[The confirmation run](milestones/M44.md) found the right anchor sets
on 15 of 16 answerable questions and got 14 answers exactly right.
Replaying corrected examples guards against regression. To measure
generalization again, freeze the reader and ask an independent reviewer
to label new document families before examining the predictions.

### What if a user loses access mid-request?

Follow [cloud query checks](../src/veridex/api/cloud_query.py) and the
[metadata tests](milestones/M56.md). Identify the principal and grants,
the point at which evidence becomes eligible and the final check before
release. A later authorization change cannot retract an earlier response.
For a live portfolio demo, use only public records. Demonstrate negative
role cases with the [local role simulator](DEMO_GUIDE.md).

### Where would the service break first?

Separate [registration](milestones/M57.md) from search. The thousand
documents reached quarantine. They were never a thousand-document
query benchmark. A useful next test would combine slow public model
requests and private reads, measure lock wait and p95 latency, and
revoke grants in flight. A faster path must preserve isolation.

### How would you respond to a failed deployment?

Compare the served revision with the reviewed build. Check health,
denied access and a cited answer. Consult the [release guide](release.md)
before reverting because storage compatibility matters. Explain what the
[local restore](milestones/M60.md) recovered and what a cross-host
recovery rehearsal still needs to establish.
