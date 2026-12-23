"""
Would keyword search help more if it matched ANY word instead of all of them?

    python -m evals.keyword_or      writes results/keyword-or-experiment.txt

Compares the app's query (all words) with OR variants, over a range of fusion
weights. Picking the best weight on the same questions would overfit, so the
gain is also estimated on held-out halves. Outcome: not adopted, see README.
"""

# Imported first: it points the app at the local database.
from evals import run_eval  # isort: skip

import asyncio
import random
from collections.abc import Callable
from typing import Any

from sqlalchemy import Select, Text, cast, func, select
from sqlalchemy.dialects.postgresql import TSQUERY

from app.db.session import dispose_engine, get_sessionmaker
from app.db.tenant_context import tenant_info
from app.models import Document, DocumentChunk
from app.services.retrieval import HybridSearchService
from evals.dataset import ROOT, load_dataset, load_embeddings
from evals.metrics import KS, Hit, reciprocal_rank, summarize

WEIGHTS = (0.1, 0.2, 0.3, 0.4, 0.5, 0.7, 1.0)
CANDIDATES = 30  # what the app fetches from each side for its top 10
RRF_K = 60
CURRENT = ("all words", 1.0)


def any_word(question: str, limit: int, rank: Callable[..., Any]) -> Select[Any]:
    # Postgres parses, stems, drops stopwords and quotes; only then is AND
    # turned into OR, so nothing in the question can act as an operator.
    all_words = cast(func.plainto_tsquery("english", question), Text)
    query = cast(func.replace(all_words, " & ", " | "), TSQUERY)
    vector = DocumentChunk.search_vector
    return (
        select(DocumentChunk)
        .where(vector.op("@@")(query))
        .order_by(rank(vector, query).desc())
        .limit(limit)
    )


def fuse(vector: list[Hit], keyword: list[Hit], weight: float) -> list[Hit]:
    scores: dict[Hit, float] = {}
    for hits, factor in ((vector, 1.0), (keyword, weight)):
        for rank, hit in enumerate(hits, start=1):
            scores[hit] = scores.get(hit, 0.0) + factor / (RRF_K + rank)
    return sorted(scores, key=lambda hit: -scores[hit])[: max(KS)]


async def main() -> None:
    dataset = load_dataset()
    embeddings = load_embeddings(dataset)
    questions = [q for q in dataset.questions if q.evidence]
    tenant_id = await run_eval.seed(dataset, embeddings)

    vector: list[list[Hit]] = []
    keyword: dict[str, list[list[Hit]]] = {
        "all words": [],
        "any word, ts_rank": [],
        "any word, ts_rank_cd": [],
    }
    async with get_sessionmaker()(info=tenant_info(tenant_id)) as db:
        titles = dict((await db.execute(select(Document.id, Document.title))).tuples().all())
        search = HybridSearchService(db, embeddings)

        def as_hits(chunks: Any) -> list[Hit]:
            return [(titles[c.document_id], c.content) for c in chunks]

        for q in questions:
            query_vector = await embeddings.generate_single_embedding(q.text)
            vector.append(as_hits(await search._vector_search(query_vector, tenant_id, CANDIDATES)))
            statements = (
                search._keyword_statement(q.text, tenant_id, CANDIDATES),
                any_word(q.text, CANDIDATES, func.ts_rank),
                any_word(q.text, CANDIDATES, func.ts_rank_cd),
            )
            for ranked, statement in zip(keyword.values(), statements, strict=True):
                ranked.append(as_hits((await db.execute(statement)).scalars()))
    await dispose_engine()

    header = f"{'':28}" + "".join(f"{name:>8}" for name in (*(f"R@{k}" for k in KS), "MRR"))
    lines = [f"{len(questions)} questions", "", "Keyword search alone", header]

    def row(label: str, ranked: list[list[Hit]]) -> str:
        scores = summarize(questions, ranked).values()
        return f"{label:28}" + "".join(f"{score:8.3f}" for score in scores)

    lines += [row(name, ranked) for name, ranked in keyword.items()]
    lines += ["", "Fused with vector search, by keyword weight", header]
    fused: dict[tuple[str, float], list[list[Hit]]] = {}
    for name, ranked in keyword.items():
        for weight in WEIGHTS:
            fused[name, weight] = [fuse(v, k, weight) for v, k in zip(vector, ranked, strict=True)]
            lines.append(row(f"{name}, {weight}", fused[name, weight]))

    rr = {
        key: [reciprocal_rank(q, hits) for q, hits in zip(questions, ranked, strict=True)]
        for key, ranked in fused.items()
    }
    lines += ["", "Against the current behaviour (all words, weight 1)"]
    rng = random.Random(1)
    for name in list(keyword)[1:]:
        gains = []
        for _ in range(500):
            order = rng.sample(range(len(questions)), len(questions))
            train, test = order[::2], order[1::2]
            best = max(WEIGHTS, key=lambda w: sum(rr[name, w][i] for i in train))
            gains.append(sum(rr[name, best][i] - rr[CURRENT][i] for i in test) / len(test))
        wins = sum(gain > 0 for gain in gains) / len(gains)
        lines.append(
            f"{name}: held-out MRR change {sum(gains) / len(gains):+.3f}, "
            f"better in {wins:.0%} of 500 random splits"
        )
        best = max(WEIGHTS, key=lambda w: sum(rr[name, w]))
        lines.append(f"  rank of the first correct chunk, at its best weight ({best}):")
        for q, old, new in zip(questions, rr[CURRENT], rr[name, best], strict=True):
            if old != new:
                places = [f"{round(1 / r)}" if r else "none" for r in (old, new)]
                verdict = "better" if new > old else "worse"
                lines.append(f"    {verdict:7}{q.id:20}{' -> '.join(places)}")

    path = ROOT / "results" / "keyword-or-experiment.txt"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print("\n".join(lines))


if __name__ == "__main__":
    run_eval.create_migrated_database()
    asyncio.run(main())
