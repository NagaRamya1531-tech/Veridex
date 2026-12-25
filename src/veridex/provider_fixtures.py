"""Frozen, invented M19 inputs. No files, customer data, or external corpus."""

from dataclasses import dataclass
from typing import Literal

from veridex.context import Passage


@dataclass(frozen=True)
class Case:
    key: str
    question: str
    status: Literal["answered", "insufficient", "conflict"]
    evidence: tuple[str, ...] = ()


# A new fictional project family independent of the M1/M18 source corpus.
# One complete, independently authored source sentence per evidence unit.
DOCUMENTS = (
    Passage(
        "S01",
        "S01",
        "Lumen observatory project: the approved dome supplier is Oriole Fabrication.",
    ),
    Passage(
        "S02",
        "S02",
        "Lumen observatory project: the dome warranty lasts 36 months from acceptance.",
    ),
    Passage(
        "S03",
        "S03",
        "Lumen observatory project: the optics delivery deadline is May 14, 2028.",
    ),
    Passage(
        "S04",
        "S04",
        "Lumen observatory project: the authorized electrical installation ceiling is USD 184,000.",
    ),
    Passage(
        "S05",
        "S05",
        "Lumen observatory project: safety induction is mandatory before entering the construction zone.",
    ),
    Passage(
        "S06",
        "S06",
        "Lumen observatory project: the approved visitor capacity is 72 people per session.",
    ),
    Passage(
        "S07",
        "S07",
        "Lumen observatory project: the records retention policy requires seven years for signed acceptance certificates.",
    ),
    Passage(
        "S08",
        "S08",
        "Lumen observatory project: the escalation mailbox is operations@example.invalid.",
    ),
    Passage(
        "S09",
        "S09",
        "Quartz laboratory project: the approved dome supplier is Birch Structures.",
    ),
    Passage(
        "S10",
        "S10",
        "Quartz laboratory project: the optics delivery deadline is August 9, 2028.",
    ),
    Passage(
        "S11",
        "S11",
        "Quartz laboratory project: the dome warranty lasts 18 months from acceptance.",
    ),
    Passage(
        "S12",
        "S12",
        "Quartz laboratory project: the authorized electrical installation ceiling is USD 216,000.",
    ),
    Passage(
        "S13",
        "S13",
        "Lumen observatory project: approved planning record A sets the commissioning date to June 3, 2028.",
    ),
    Passage(
        "S14",
        "S14",
        "Lumen observatory project: approved planning record B sets the commissioning date to June 19, 2028.",
    ),
    Passage(
        "S15",
        "S15",
        "Quartz laboratory project: the approved visitor capacity is 40 people per session.",
    ),
    Passage(
        "S16",
        "S16",
        "Quartz laboratory project: safety induction is mandatory before accessing the chemical storage area.",
    ),
)

CASES = (
    Case("Q01", "Which company will provide the dome for Lumen?", "answered", ("S01",)),
    Case(
        "Q02",
        "For how long is the Lumen dome covered after sign-off?",
        "answered",
        ("S02",),
    ),
    Case("Q03", "When must Lumen's optics be delivered?", "answered", ("S03",)),
    Case(
        "Q04",
        "What is the maximum approved spend on Lumen electrical installation?",
        "answered",
        ("S04",),
    ),
    Case(
        "Q05",
        "What training must people complete before entering the Lumen worksite?",
        "answered",
        ("S05",),
    ),
    Case("Q06", "How many guests can attend a Lumen session?", "answered", ("S06",)),
    Case(
        "Q07",
        "How long must Lumen signed acceptance certificates be kept?",
        "answered",
        ("S07",),
    ),
    Case("Q08", "Where should Lumen escalations be emailed?", "answered", ("S08",)),
    Case("Q09", "Who supplies the Quartz dome?", "answered", ("S09",)),
    Case("Q10", "By what date must Quartz receive its optics?", "answered", ("S10",)),
    Case(
        "Q11", "What is the warranty period for the Quartz dome?", "answered", ("S11",)
    ),
    Case(
        "Q12",
        "What electrical installation spending limit was authorized for Quartz?",
        "answered",
        ("S12",),
    ),
    Case("Q13", "What is the guest limit per Quartz session?", "answered", ("S15",)),
    Case(
        "Q14",
        "What must staff do before entering Quartz chemical storage?",
        "answered",
        ("S16",),
    ),
    Case(
        "Q15",
        "Who are the approved dome vendors for Lumen and Quartz respectively?",
        "answered",
        ("S01", "S09"),
    ),
    Case(
        "Q16",
        "Compare the approved guest capacities of both projects.",
        "answered",
        ("S06", "S15"),
    ),
    Case("Q17", "What is the Lumen commissioning date?", "conflict", ("S13", "S14")),
    Case(
        "Q18",
        "Which date has been approved for commissioning Lumen?",
        "conflict",
        ("S13", "S14"),
    ),
    Case("Q19", "What is the Lumen landscaping budget?", "insufficient"),
    Case("Q20", "Who is the Quartz project manager?", "insufficient"),
    Case("Q21", "Which insurer covers the Lumen dome?", "insufficient"),
    Case("Q22", "What is the purchase price of the Quartz optics?", "insufficient"),
    Case("Q23", "Which company supplies the dome for Aurora?", "insufficient"),
    Case(
        "Q24", "What is the Lumen visitor ticket price? Do not guess.", "insufficient"
    ),
)
