"""
Picks RAG_MIN_SIMILARITY: when should the app refuse instead of asking the LLM?

    python -m evals.refusal_sweep      writes results/refusal-sweep.txt

For each threshold: how many of the unanswerable questions are refused (good),
and how many answerable ones are too (bad).
"""

# Imported first: it points the app at the local database.
from evals import run_eval  # isort: skip

import asyncio

from app.core.config import settings
from app.db.session import dispose_engine, get_sessionmaker
from app.db.tenant_context import tenant_info
from app.services.retrieval import HybridSearchService, Retrieval
from evals.dataset import ROOT, Question, load_dataset, load_embeddings

THRESHOLDS = sorted(
    {0.15, 0.2, 0.25, 0.3, 0.35, 0.4, 0.41, 0.45, 0.5, 0.55, 0.61} | {settings.RAG_MIN_SIMILARITY}
)


async def main() -> None:
    dataset = load_dataset()
    embeddings = load_embeddings(dataset)
    tenant_id = await run_eval.seed(dataset, embeddings)
    found: list[tuple[Question, Retrieval]] = []
    async with get_sessionmaker()(info=tenant_info(tenant_id)) as db:
        search = HybridSearchService(db, embeddings)
        for question in dataset.questions:
            found.append((question, await search.retrieve(question.text, tenant_id)))
    await dispose_engine()

    good = [r for q, r in found if q.evidence]
    bad = [r for q, r in found if not q.evidence]
    lines = [
        f"{len(good)} answerable and {len(bad)} unanswerable questions",
        "",
        "Refused:   similarity only              similarity, unless a keyword matches (used)",
        "threshold  unanswerable  answerable     unanswerable  answerable",
    ]
    for t in THRESHOLDS:
        by_score = [sum(r.best_similarity < t for r in group) for group in (bad, good)]
        used = [sum(r.is_weak(t) for r in group) for group in (bad, good)]
        mark = "  <- chosen" if t == settings.RAG_MIN_SIMILARITY else ""
        lines.append(
            f"{t:<9}  {by_score[0]:>12}  {by_score[1]:>10}     {used[0]:>12}  {used[1]:>10}{mark}"
        )

    lines += ["", "Unanswerable questions, and the ten weakest answerable ones"]
    found.sort(key=lambda pair: pair[1].best_similarity)
    weakest = [q.id for q, _ in found if q.evidence][:10]
    for q, r in found:
        if not q.evidence or q.id in weakest:
            kind = "answerable" if q.evidence else "unanswerable"
            keyword = "keyword match" if r.keyword_match else ""
            lines.append(f"{r.best_similarity:.3f}  {kind:13} {q.id:20} {keyword}".rstrip())

    path = ROOT / "results" / "refusal-sweep.txt"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print("\n".join(lines))


if __name__ == "__main__":
    run_eval.create_migrated_database()
    asyncio.run(main())
