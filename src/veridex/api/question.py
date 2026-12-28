"""Interpret a public question without changing the user's words or access scope."""

import re
from dataclasses import dataclass
from datetime import date

REFERENCE = re.compile(r"\b[A-Z][A-Z0-9]{1,15}-[0-9]{2,6}\b", re.I)
MONTHS = "january february march april may june july august september october november december".split()
MONTH = "(?:" + "|".join(m + "|" + m[:3] for m in MONTHS) + ")"
DATE = re.compile(
    rf"\b(?:({MONTH}) (\d{{1,2}})|([0-9]{{1,2}}) ({MONTH})),? (20\d{{2}})\b", re.I
)
WORDS = ("first", "second", "third", "fourth")
QUARTER = re.compile(r"\b(?:(20\d\d)[ -]?Q([1-4])|Q([1-4])[ -]?(20\d\d))\b", re.I)
TOPICS = {
    "termination": r"\b(?:terminate|termination|notice|cancel|cancellation)\b",
    "inspection": r"\b(?:inspection|inspect|site check)\b",
    "handover": r"\b(?:handover|hand over|transfer)\b",
    "approval": r"\b(?:approved|approval|authorized|authorised)\b",
    "finance": r"\b(?:balance|budget|spend|spent|expenditure|utilization|unspent)\b",
}


@dataclass(frozen=True)
class Constraints:
    references: tuple[str, ...]
    periods: tuple[str, ...]
    topics: tuple[str, ...]

    def supported_by(self, text: str) -> bool:
        # Never combine an identifier from one citation and a date from another.
        excerpts = [understand(part) for part in text.split("\n\n")]

        def matches(part: Constraints) -> bool:
            if self.periods and self.references:
                # A second record may own the date even if it has a different type.
                if set(part.references) - set(self.references):
                    return False
            available = set(part.periods)
            for value in part.periods:
                if "-Q" in value:
                    available.update(value.split("-"))
                if re.fullmatch(r"20\d\d-\d\d(?:-\d\d)?", value):
                    available.add(value[:7])
                    available.add(value[:4])
            return set(self.periods) <= available

        if not self.references:
            return not self.periods or all(matches(part) for part in excerpts)
        return all(
            any(ref in part.references for part in excerpts) for ref in self.references
        ) and all(
            bool(set(self.references) & set(part.references)) and matches(part)
            for part in excerpts
        )


def understand(text: str) -> Constraints:
    normalized = text.casefold()
    for index, word in enumerate(WORDS, 1):
        normalized = re.sub(rf"\b{word}[ -]quarter(?: of)?\b", f"q{index}", normalized)
    periods = {f"{a or d}-Q{b or c}" for a, b, c, d in QUARTER.findall(normalized)}
    rest = QUARTER.sub(" ", normalized)
    refs = tuple(sorted({ref.upper() for ref in REFERENCE.findall(rest)}))
    rest = REFERENCE.sub(" ", rest)
    for m, d, day, month, year in DATE.findall(rest):
        number = next(
            i for i, name in enumerate(MONTHS, 1) if name.startswith(m or month)
        )
        try:
            periods.add(date(int(year), number, int(d or day)).isoformat())
        except ValueError:
            periods.add("invalid-date")
    rest = DATE.sub(" ", rest)
    for name, year in re.findall(rf"\b({MONTH}) (20\d{{2}})\b", rest):
        number = next(i for i, month in enumerate(MONTHS, 1) if month.startswith(name))
        periods.add(f"{year}-{number:02}")
    rest = re.sub(rf"\b{MONTH} 20\d{{2}}\b", " ", rest)
    periods.update(
        v.upper()
        for v in re.findall(r"\b(?:20\d{2}-\d{2}(?:-\d{2})?|20\d{2}|q[1-4])\b", rest)
    )
    for period in tuple(periods):
        if len(period) in {7, 10} and "-Q" not in period:
            try:
                date.fromisoformat(period + "-01" if len(period) == 7 else period)
            except ValueError:
                periods.add("invalid-date")
    topics = tuple(
        key for key, pattern in TOPICS.items() if re.search(pattern, text, re.I)
    )
    return Constraints(refs, tuple(sorted(periods)), topics)


def horizon_balance(question: str) -> bool:
    """Resolve the sole Horizon Q3 report in the pinned showcase only."""
    q = " ".join(question.casefold().strip(" ?.!").split())
    if re.search(r"\bperiod\b", q):
        return False
    # Consume complete entities before matching the requested operation.
    q, n = re.subn(r"\b(?:prj-001|(?:project )?horizon)\b", "project", q)
    if n != 1:
        return False
    q, n = re.subn(
        r"\b(?:2026[ -]?q3|q3(?:[ -]?2026)?|(?:the )?third quarter(?: of 2026)?)\b",
        "period",
        q,
    )
    if n != 1:
        return False
    scope = r"(?:project (?:in |for )?period|period (?:for )?project)"
    return any(
        re.fullmatch(pattern, q)
        for pattern in (
            rf"how much (?:budget|money|funding) (?:is left|remains|is unspent|is remaining) (?:for|in) (?:the )?{scope}",
            rf"how much of (?:the )?{scope} budget (?:is left|remains|is unspent|is remaining)",
            rf"(?:what is|what's|show me) (?:the )?(?:remaining budget|unspent budget|budget balance|budget utilization|remaining budget and utilization) (?:for|of|in) (?:the )?{scope}",
            rf"(?:what is|what's) (?:the )?{scope} (?:budget balance|remaining budget|budget utilization)",
            rf"what percentage of (?:the )?{scope} budget (?:has been spent|has been used)",
        )
    )
