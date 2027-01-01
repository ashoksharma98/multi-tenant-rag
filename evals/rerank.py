"""
Does the cross-encoder improve ranking, and what does it cost?

    uv sync --extra rerank && uv run python -m app.services.reranker
    python -m evals.rerank      writes results/rerank.txt

Runs the app's own search with reranking off and on. Not part of CI, which has
neither the model nor stable timings.
"""

# Imported first: it points the app at the local database.
from evals import run_eval  # isort: skip

import asyncio
import statistics
import time

from sqlalchemy import select

from app.core.config import settings
from app.db.session import dispose_engine, get_sessionmaker
from app.db.tenant_context import tenant_info
from app.models import Document
from app.services.reranker import MODEL, get_reranker
from app.services.retrieval import HybridSearchService
from evals.dataset import ROOT, load_dataset, load_embeddings
from evals.metrics import KS, Hit, reciprocal_rank, summarize

TOP_K = max(KS)


async def main() -> None:
    dataset = load_dataset()
    embeddings = load_embeddings(dataset)
    questions = [q for q in dataset.questions if q.evidence]
    tenant_id = await run_eval.seed(dataset, embeddings)
    ranked: dict[bool, list[list[Hit]]] = {False: [], True: []}
    millis: dict[bool, list[float]] = {False: [], True: []}

    async with get_sessionmaker()(info=tenant_info(tenant_id)) as db:
        titles = dict((await db.execute(select(Document.id, Document.title))).tuples().all())
        search = HybridSearchService(db, embeddings)
        for enabled in ranked:
            settings.RERANK_ENABLED = enabled
            get_reranker()
            for question in questions:
                start = time.perf_counter()
                found = await search.search(question.text, tenant_id, TOP_K)
                millis[enabled].append((time.perf_counter() - start) * 1000)
                ranked[enabled].append([(titles[c.document_id], c.content) for c, _ in found])
    await dispose_engine()

    lines = [
        f"{MODEL}, top {settings.RERANK_CANDIDATES} fused results, "
        f"{settings.RERANK_THREADS} CPU threads, {len(questions)} questions",
        "",
        f"{'':12}"
        + "".join(f"{n:>8}" for n in (*(f"R@{k}" for k in KS), "MRR"))
        + "    search time, median / p95 (ms)",
    ]
    for enabled, label in ((False, "fused"), (True, "reranked")):
        scores = "".join(f"{s:8.3f}" for s in summarize(questions, ranked[enabled]).values())
        times = millis[enabled]
        p95 = statistics.quantiles(times, n=20)[-1]
        lines.append(f"{label:12}{scores}    {statistics.median(times):.0f} / {p95:.0f}")

    lines += ["", "Rank of the first correct chunk, where it changed:"]
    for q, before, after in zip(questions, ranked[False], ranked[True], strict=True):
        old, new = reciprocal_rank(q, before), reciprocal_rank(q, after)
        if old != new:
            places = [f"{round(1 / r)}" if r else "none" for r in (old, new)]
            lines.append(f"  {'better' if new > old else 'worse':7}{q.id:20}{' -> '.join(places)}")

    path = ROOT / "results" / "rerank.txt"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print("\n".join(lines))


if __name__ == "__main__":
    run_eval.create_migrated_database()
    asyncio.run(main())
