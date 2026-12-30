"""Negative controls for the evidence screen."""

from benchmark67 import CASES
from score67 import observed, terms_present


def main() -> None:
    assert len(set(q for q, _ in CASES)) == 8
    assert not terms_present("130 calendar days", ("30 calendar days",))
    assert not terms_present("USD 1,800,000.01", ("1800000",))
    assert terms_present("USD 1,800,000.00 and 64.00%", CASES[6][1])
    assert not observed({"status": "insufficient", "reason": "quota"}, {}, ())
    assert not terms_present("-1,800,000", ("1800000",))
    text = "30 calendar days"
    claim = {"source_id": "A", "focus": text, "support": text}
    d = {
        "status": "answered",
        "text": text,
        "sources": [{"id": "A"}],
        "method": "model",
        "reason": "selected",
        "claims": [claim],
    }
    terms = CASES[1][1]
    assert observed(d, {"A": text}, terms)
    assert not observed(d, {"B": text}, terms)
    assert not observed(d, {"A": "something else"}, terms)
    assert not observed(dict(d, text=text + " plus fabrication"), {"A": text}, terms)
    assert not observed(dict(d, claims=[]), {"A": text}, terms)
    assert not observed(dict(d, reason="invalid_response"), {"A": text}, terms)
    print("M67 evidence controls passed")


if __name__ == "__main__":
    main()
