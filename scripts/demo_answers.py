"""Narrow, deterministic questions over current RLS-visible evidence."""

import os
from threading import Lock
from uuid import UUID

from demo_pipeline import BUDGET, CONTRACT

from veridex import context, generation
from veridex.api.app import Services
from veridex.api.workspace import Question, Result, extract, preview, query
from veridex.ingestion.contracts import Problem
from veridex.local_generation import gemma

MODEL_LOCK = Lock()
CEILING = "What is the contract ceiling for CTR-044?"
VERSION = "Which document version is currently approved?"
INVOICE = "What is the total for invoice INV-072?"
ALIASES = {
    "What is the contract ceiling for supplier CTR-044?": CEILING,
    "What is the remaining budget for project PRJ-001?": generation.BUDGET,
    "What percentage of the approved budget has been used?": generation.BUDGET,
}


def ask(services: Services, user: UUID, q: Question) -> Result:
    index, encoder = services.index, services.encoder
    if index is None or encoder is None:
        raise Problem(503, "index_unavailable")
    question = ALIASES.get(q.question, q.question)
    invoice = question == INVOICE
    title = BUDGET if question == generation.BUDGET else CONTRACT
    search = q.model_copy(
        update={
            "mode": "search",
            "question": "INV-072"
            if invoice
            else "CTR-044"
            if question == VERSION
            else question,
        }
    )
    registry = services.registry

    def retrieve() -> Result:
        return query(registry, user, search, index, encoder)

    found = retrieve()
    sources = []
    passages = []
    with registry.pool.connection() as db, registry.transaction(db, user):
        for source in found.sources:
            if not invoice and source.title != title:
                continue
            doc, key = source.id.split(".")
            item = preview(db, UUID(doc), UUID(key))
            if invoice and not item.text.startswith("Invoice INV-072 total: USD "):
                continue
            sources.append(source)
            passages.append(context.Passage(key, doc, item.text))
    missing = Result(
        status="insufficient", text="Insufficient verified evidence", sources=[]
    )
    if not sources or (not invoice and len({p.group for p in passages}) != 1):
        return missing
    if invoice:
        if len({p.text for p in passages}) < 2:
            return missing
        result = Result(
            status="conflict",
            text="The invoice totals disagree. Compare both records before using a value.",
            sources=sources,
        )
    elif question == VERSION and len({p.group for p in passages}) == 1:
        result = Result(
            status="answered",
            text=f"{title} · {sources[0].locator} is current in the published index.",
            sources=sources[:1],
        )
    else:

        def load() -> context.Context:
            return context.Context(tuple(passages), "", 0)

        label = (
            "Verified calculation"
            if question == generation.BUDGET
            else "Retrieval only · exact clause"
        )
        if (
            question in generation.FIELDS
            and os.getenv("DEMO_GEMMA") == "1"
            and MODEL_LOCK.acquire(blocking=False)
        ):
            try:
                answer = generation.answer(question, load, gemma)
                label = "Local Gemma · validated clause"
                if answer.status == "retrieval_only":
                    label = "Retrieval only · local model unavailable"
                    answer = generation.answer(question, load, extract)
            finally:
                MODEL_LOCK.release()
        else:
            answer = generation.answer(question, load, extract)
        result = Result(
            status=answer.status,
            text=(answer.answer + " · " + label)
            if answer.answer
            else " ".join(answer.limitations),
            sources=[
                s for s, p in zip(sources, passages, strict=True) if p in answer.sources
            ],
        )
    return result if retrieve() == found else missing
