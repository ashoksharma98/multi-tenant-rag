"""
Measures retrieval quality on the labelled corpus, with frozen embeddings:

    make eval                                   print and save a dated result
    python -m evals.run_eval --check            fail on a regression (used by CI)
    python -m evals.run_eval --save-baseline    accept the current numbers

Runs the app's real search code against the disposable local Postgres, as the
restricted database role with row-level security on.
"""

from tests.local_db import create_migrated_database, use_local_database

use_local_database("ai_engine_eval")  # before any app import

import argparse  # noqa: E402
import asyncio  # noqa: E402
import json  # noqa: E402
import sys  # noqa: E402
import uuid  # noqa: E402
from datetime import date  # noqa: E402
from typing import Any  # noqa: E402

from sqlalchemy import select  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.db.session import dispose_engine, get_sessionmaker  # noqa: E402
from app.db.tenant_context import tenant_info  # noqa: E402
from app.models import Document, DocumentChunk, Plan, Tenant  # noqa: E402
from app.models.document import DocumentStatus  # noqa: E402
from app.services.retrieval import HybridSearchService  # noqa: E402
from evals.dataset import (  # noqa: E402
    ROOT,
    Dataset,
    FrozenEmbeddings,
    StaleEmbeddingsError,
    load_dataset,
    load_embeddings,
    load_manifest,
)
from evals.metrics import KS, Hit, reciprocal_rank, regressions, summarize  # noqa: E402

RESULTS = ROOT / "results"
BASELINE = RESULTS / "baseline.json"
README = ROOT.parent / "README.md"
TOP_K = max(KS)
# With 50 questions, losing one answer costs 0.02 of recall, so this allows
# small rank shuffles but not a lost answer.
TOLERANCE = 0.015


async def seed(dataset: Dataset, embeddings: FrozenEmbeddings) -> uuid.UUID:
    engine = create_async_engine(settings.MIGRATION_DATABASE_URI)
    async with AsyncSession(engine, expire_on_commit=False) as db:
        plan_id = (await db.execute(select(Plan.id))).scalar_one()
        tenant = Tenant(id=uuid.uuid4(), name="Eval", slug="eval", plan_id=plan_id)
        db.add(tenant)
        await db.flush()
        for name, texts in dataset.chunks.items():
            document = Document(
                id=uuid.uuid4(),
                title=name,
                file_path=name,
                file_type="text/markdown",
                file_size_bytes=0,
                status=DocumentStatus.COMPLETED,
                tenant_id=tenant.id,
            )
            db.add(document)
            await db.flush()
            vectors = await embeddings.generate_embeddings(texts)
            for index, (content, vector) in enumerate(zip(texts, vectors, strict=True)):
                db.add(
                    DocumentChunk(
                        chunk_index=index,
                        content=content,
                        embedding=vector,
                        document_id=document.id,
                        tenant_id=tenant.id,
                    )
                )
        await db.commit()
        tenant_id = tenant.id
    await engine.dispose()
    return tenant_id


async def evaluate(dataset: Dataset, embeddings: FrozenEmbeddings) -> dict[str, Any]:
    tenant_id = await seed(dataset, embeddings)
    answerable = [q for q in dataset.questions if q.evidence]
    ranked: dict[str, list[list[Hit]]] = {"vector": [], "keyword": [], "fused": []}

    async with get_sessionmaker()(info=tenant_info(tenant_id)) as db:
        titles = dict((await db.execute(select(Document.id, Document.title))).tuples().all())
        search = HybridSearchService(db, embeddings)
        for question in answerable:
            vector = await embeddings.generate_single_embedding(question.text)
            found = {
                "vector": await search._vector_search(vector, tenant_id, TOP_K),
                "keyword": await search._keyword_search(question.text, tenant_id, TOP_K),
                "fused": [
                    chunk for chunk, _ in await search.search(question.text, tenant_id, TOP_K)
                ],
            }
            for mode, chunks in found.items():
                ranked[mode].append([(titles[c.document_id], c.content) for c in chunks])
    await dispose_engine()

    manifest = load_manifest()
    return {
        "questions": len(answerable),
        "chunks": len(dataset.chunk_texts),
        "embedding_model": manifest["model"],
        "chunking": dataset.chunking,
        "metrics": {mode: summarize(answerable, hits) for mode, hits in ranked.items()},
        # Per question, so a changed number can be explained: the rank of the
        # first correct chunk (0 = not in the top 10).
        "ranks": {
            q.id: {
                mode: round(1 / rr) if (rr := reciprocal_rank(q, hits[i])) else 0
                for mode, hits in ranked.items()
            }
            for i, q in enumerate(answerable)
        },
        "missed_at_5": {
            mode: [
                q.id
                for q, h in zip(answerable, hits, strict=True)
                if summarize([q], [h])["recall@5"] < 1
            ]
            for mode, hits in ranked.items()
        },
    }


def markdown_table(result: dict[str, Any]) -> str:
    names = [f"recall@{k}" for k in KS] + ["mrr"]
    lines = [
        "| Retrieval | " + " | ".join([*(f"Recall@{k}" for k in KS), "MRR"]) + " |",
        "|---" * (len(names) + 1) + "|",
    ]
    for mode, scores in result["metrics"].items():
        lines.append(f"| {mode} | " + " | ".join(f"{scores[n]:.3f}" for n in names) + " |")
    return "\n".join(lines)


def update_readme(table: str) -> None:
    start, end = "<!-- eval-table:start -->", "<!-- eval-table:end -->"
    text = README.read_text(encoding="utf-8")
    before, rest = text.split(start)
    README.write_text(f"{before}{start}\n{table}\n{end}{rest.split(end)[1]}", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="fail on a regression; write nothing")
    mode.add_argument("--save-baseline", action="store_true", help="also update the README table")
    mode.add_argument("--save-as", metavar="NAME", help="save to results/NAME.json instead")
    args = parser.parse_args()

    dataset = load_dataset()
    try:
        embeddings = load_embeddings(dataset)
    except StaleEmbeddingsError as e:
        print(e, file=sys.stderr)
        return 1

    create_migrated_database()
    result = asyncio.run(evaluate(dataset, embeddings))
    print(markdown_table(result))

    if args.check:
        baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
        failures = regressions(baseline["metrics"], result["metrics"], TOLERANCE)
        for failure in failures:
            print(f"REGRESSION {failure}", file=sys.stderr)
        return 1 if failures else 0

    RESULTS.mkdir(exist_ok=True)
    name = args.save_as or f"eval-{date.today()}"
    path = BASELINE if args.save_baseline else RESULTS / f"{name}.json"
    path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"Saved {path}")
    if args.save_baseline:
        update_readme(markdown_table(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
