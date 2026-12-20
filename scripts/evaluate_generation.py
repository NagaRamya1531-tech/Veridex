"""M11 local PDF smoke checks. No remote inference or production identity."""

from hashlib import sha256
from io import BytesIO
from pathlib import Path
from time import perf_counter

from evaluate_retrieval import LocalLSA
from pypdf import PdfReader

from veridex.chunking.tokenizer import VOCAB_PATH, load_tokenizer
from veridex.context import Context, Passage, pack
from veridex.generation import BUDGET, answer
from veridex.local_generation import gemma
from veridex.retrieval import rank


def main() -> None:
    encoder = load_tokenizer(VOCAB_PATH)
    for filename, digest, question, expected in [
        (
            "supplier-agreement.pdf",
            "7c39f95359454f39e7cfa8a7ebac8647710cebd75fb68a7634009b69d89d8ea5",
            "What is the contract ceiling for CTR-044?",
            "2. Contract ceiling: USD 900,000.00",
        ),
        (
            "Meridian_Project_Horizon_Q3_2026_Financial_Report.pdf",
            "d418968553d472fa40ec3e3a81a32bdc21da43c7a5d7a08ee3f7bf0ad9776ce0",
            BUDGET,
            "PRJ-001 2026-Q3 remaining USD 1800000.00, utilization 64.00%",
        ),
    ]:

        def load() -> Context:
            raw = (Path("datasets/raw/v0.1.0/meridian") / filename).read_bytes()
            if sha256(raw).hexdigest() != digest:
                raise ValueError("fixture drift")
            docs = {
                f"{filename}:page:{i}": page.extract_text()
                for i, page in enumerate(PdfReader(BytesIO(raw)).pages, 1)
            }
            model = LocalLSA(docs)
            hits = rank(model.rows, question, model.encode(question), "hybrid")
            items = [Passage(h.key, h.key, docs[h.key]) for h in hits]
            return pack(
                items, {p.key: [p] for p in items}, encoder, budget=4096, limit=5
            )

        start = perf_counter()
        result = answer(question, load, gemma)
        if (
            result.answer != expected
            or not result.claims
            or any(c.evidence_id != filename + ":page:1" for c in result.claims)
        ):
            raise SystemExit("M11 failed: " + result.status)
        print(
            "Decimal" if question == BUDGET else "Gemma 2B",
            result.claims[0].evidence_id,
            result.answer,
            round(perf_counter() - start, 3),
            "s",
        )


if __name__ == "__main__":
    main()
