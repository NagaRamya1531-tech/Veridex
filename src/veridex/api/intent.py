"""Advisory public intent. Neither instructions nor a source of authority."""

import re
from dataclasses import dataclass

from .question import understand

FIELDS = {
    "supplier": r"who supplies|supplier name|who is the supplier|which (?:vendor|supplier)",
    "notice": r"notice|advance warning|how far ahead of termination",
    "ceiling": r"ceiling|contract limit",
    "inspection_date": r"(?:when|which day|what date).{0,72}inspection|inspection date",
    "remaining": r"unspent|remaining|headroom|money left",
    "utilization": r"utili[sz]ation|(?:percentage|fraction).{0,32}(?:spent|used)",
}


@dataclass(frozen=True)
class Intent:
    fields: tuple[str, ...]
    entity_hints: tuple[str, ...]
    proposed_days: tuple[str, ...]


def interpret(text: str, evidence: tuple[str, ...]) -> Intent:
    """Never assign a new record to a question containing a different ID."""
    q = " ".join(text.casefold().split())
    fields = tuple(
        field
        for field, pattern in FIELDS.items()
        if re.search(rf"\b(?:{pattern})\b", q)
    )
    proposed = (
        tuple(re.findall(r"(?<![.\w+-])(\d{1,4}) (?:calendar )?days?\b", q))
        if "notice" in fields
        else ()
    )
    explicit = understand(q).references
    hints = set(explicit)
    if not explicit:
        aliases = (
            (r"\bsupplier agreement\b", r"^Contract (CTR-\d{2,6}) \|"),
            (r"\bproject horizon\b", r"\b(PRJ-\d{2,6})\b"),
        )
        for alias, identifier in aliases:
            if re.search(alias, q):
                candidates = {
                    ref for item in evidence for ref in re.findall(identifier, item)
                }
                if len(candidates) == 1:
                    hints.update(candidates)
    return Intent(fields, tuple(sorted(hints)), proposed)
