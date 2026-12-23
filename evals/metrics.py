"""Retrieval metrics over ranked chunk texts."""

from collections.abc import Sequence

from evals.dataset import Question, contains

KS = (1, 3, 5, 10)

# One retrieved chunk: (document name, chunk text).
Hit = tuple[str, str]


def _matches(hit: Hit, evidence: tuple[str, str]) -> bool:
    return hit[0] == evidence[0] and contains(hit[1], evidence[1])


def recall_at_k(question: Question, hits: Sequence[Hit], k: int) -> float:
    """Share of the question's evidence quotes found in the top k chunks."""
    found = sum(any(_matches(hit, e) for hit in hits[:k]) for e in question.evidence)
    return found / len(question.evidence)


def reciprocal_rank(question: Question, hits: Sequence[Hit]) -> float:
    """1/rank of the first chunk holding any evidence, or 0 if none was retrieved."""
    for rank, hit in enumerate(hits, start=1):
        if any(_matches(hit, e) for e in question.evidence):
            return 1 / rank
    return 0.0


def summarize(questions: Sequence[Question], ranked: Sequence[Sequence[Hit]]) -> dict[str, float]:
    pairs = list(zip(questions, ranked, strict=True))
    scores = {f"recall@{k}": sum(recall_at_k(q, h, k) for q, h in pairs) for k in KS}
    scores["mrr"] = sum(reciprocal_rank(q, h) for q, h in pairs)
    return {name: round(total / len(pairs), 4) for name, total in scores.items()}


def regressions(
    baseline: dict[str, dict[str, float]],
    current: dict[str, dict[str, float]],
    tolerance: float,
) -> list[str]:
    """Recall@5 and MRR drops beyond the tolerance, for each retrieval mode."""
    return [
        f"{mode} {metric}: {scores[metric]:.4f} -> {current[mode][metric]:.4f}"
        for mode, scores in baseline.items()
        for metric in ("recall@5", "mrr")
        if current[mode][metric] < scores[metric] - tolerance
    ]
