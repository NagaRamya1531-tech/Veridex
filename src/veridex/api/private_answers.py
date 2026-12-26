"""Local, bounded source-derived answers for an admitted private corpus.

The cloud caller must provide its complete verified current evidence scope or
an empty context. No provider, network call, private token or tenant data is
sent outside the existing application.
"""

import re
from datetime import datetime

from veridex import generation
from veridex.context import Passage
from veridex.extraction.contracts import Email, Page

from . import showcase_answers


def _pdf_attachment(item: Passage) -> bool:
    if not item.anchor or not item.anchor.spans:
        return False
    anchors = [s.locator.anchor for s in item.anchor.spans]
    attachments = [a for a in anchors if isinstance(a, Email) and a.part != "headers"]
    # A body-only or mixed-email passage cannot masquerade as a PDF citation.
    return (
        bool(attachments)
        and all(isinstance(a, Email) for a in anchors)
        and len({(a.message_id, a.part, a.filename) for a in attachments}) == 1
        and all(isinstance(a.attachment_anchor, Page) for a in attachments)
    )


def answer(question: str, items: tuple[Passage, ...]) -> generation.Answer:
    if not items or any(
        not item.anchor or len(item.text) > showcase_answers.MAX_TEXT for item in items
    ):
        return generation.MISSING
    q = " ".join(question.casefold().strip(" ?.!").split())
    ids = {m.upper() for m in showcase_answers.IDENTIFIER.findall(question)}
    if len(ids) != 1 or re.search(
        r"\b(ignore|pretend|invent|override|not|except|before|previous|unapproved|rejected)\b",
        q,
    ):
        return generation.MISSING
    identifier = next(iter(ids))
    key = re.escape(identifier.casefold())
    if re.fullmatch(
        rf"when is (?:the )?{key}(?: [a-z]{{1,24}}){{0,3}} inspection(?: scheduled)?"
        rf"|when is {key} scheduled|(?:what is the )?inspection date for {key}",
        q,
    ):
        # The question may omit the inspection type; only an exact source line
        # with that identifier and a real calendar date can support an answer.
        pattern = re.compile(
            rf"{re.escape(identifier)}(?: [A-Za-z]{{1,24}}){{0,3}}"
            rf" inspection is scheduled for ({showcase_answers.DATE})\."
        )
        facts = []
        for item in items:
            if not _pdf_attachment(item):
                continue
            for line in item.text.splitlines():
                match = pattern.fullmatch(line)
                if match:
                    try:
                        value = datetime.strptime(match[1], "%B %d, %Y").date()
                    except ValueError:
                        return generation.MISSING
                    facts.append(showcase_answers.Fact(value.isoformat(), line, item))
        return showcase_answers._finish(
            facts, prefix=f"{identifier} inspection: ", suffix="."
        )
    # Reuse the audited deterministic financial/contract rules against only
    # this private actor's verified scope. Public Groq is never involved.
    return showcase_answers.answer(question, items)
