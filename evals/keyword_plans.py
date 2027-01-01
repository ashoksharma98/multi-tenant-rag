"""
Records how Postgres runs the app's keyword search on 60,000 synthetic chunks:

    python -m evals.keyword_plans after            writes results/keyword-search-after.txt
    python -m evals.keyword_plans after --reuse    same, without seeding again

One tenant owns 40,000 chunks and twenty own 1,000 each. Every plan is taken as
the app's own role; the superuser plan shows what row-level security costs.
"""

from tests.local_db import create_migrated_database, use_local_database

use_local_database("ai_engine_plans")  # before any app import

import argparse  # noqa: E402
import asyncio  # noqa: E402
import uuid  # noqa: E402

from sqlalchemy import text  # noqa: E402
from sqlalchemy.dialects.postgresql import asyncpg  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.db.tenant_context import tenant_info  # noqa: E402
from app.services.retrieval import HybridSearchService  # noqa: E402
from evals.dataset import ROOT  # noqa: E402

# Word frequencies are skewed, as in real text: w0 is common, w4999 is rare.
SEED = """
SELECT setseed(0.42);
INSERT INTO tenants (id, name, slug, is_active, plan_id, credit_balance, created_at, updated_at)
SELECT ('00000000-0000-0000-0000-' || lpad(g::text, 12, '0'))::uuid, 'T' || g, 't' || g, true,
       (SELECT id FROM plans), 0, now(), now()
FROM generate_series(1, 21) g;
INSERT INTO documents (id, title, file_path, file_type, file_size_bytes, status, tenant_id,
                       created_at, updated_at)
SELECT id, 'd', 'd', 'text/plain', 1, 'completed', id, now(), now() FROM tenants;
INSERT INTO document_chunks (id, chunk_index, content, document_id, tenant_id,
                             created_at, updated_at)
SELECT gen_random_uuid(), n, content, tenant, tenant, now(), now() FROM (
    SELECT n,
           ('00000000-0000-0000-0000-' || lpad(
               (CASE WHEN n <= 40000 THEN 1 ELSE 2 + n % 20 END)::text, 12, '0'))::uuid AS tenant,
           (SELECT string_agg('w' || floor(5000 * power(random(), 2))::int, ' ')
            FROM generate_series(1, 60) WHERE n > 0) AS content
    FROM generate_series(1, 60000) n
) chunks
"""
LARGE, SMALL = uuid.UUID(int=1), uuid.UUID(int=2)
QUERY = "w2500 w3500"


async def explain(uri: str, tenant_id: uuid.UUID) -> str:
    statement = HybridSearchService._keyword_statement(QUERY, tenant_id, limit=15)
    compiled = statement.compile(dialect=asyncpg.dialect())
    parameters = tuple(compiled.params[name] for name in compiled.positiontup or ())
    sql = compiled.string
    # Only the ids: the column list (with embeddings) would drown the plan.
    sql = "SELECT document_chunks.id " + sql[sql.index("\nFROM") :]
    engine = create_async_engine(uri)
    async with AsyncSession(engine, info=tenant_info(tenant_id)) as db:
        connection = await db.connection()
        explained = f"EXPLAIN (ANALYZE, BUFFERS) {sql}"
        await connection.exec_driver_sql(explained, parameters)  # warm the cache first
        plan = (await connection.exec_driver_sql(explained, parameters)).scalars().all()
    await engine.dispose()
    return f"{sql.strip()}\n-- parameters: {[str(p) for p in parameters]}\n\n" + "\n".join(plan)


async def main(label: str, reuse: bool) -> None:
    if not reuse:
        engine = create_async_engine(settings.MIGRATION_DATABASE_URI, isolation_level="AUTOCOMMIT")
        async with engine.connect() as connection:
            for statement in SEED.split(";\n"):
                await connection.execute(text(statement.replace("::", "\\:\\:")))
            await connection.execute(text("VACUUM ANALYZE document_chunks"))
        await engine.dispose()

    sections = [
        ("App role, tenant with 40,000 chunks", settings.ASYNC_DATABASE_URI, LARGE),
        ("App role, tenant with 1,000 chunks", settings.ASYNC_DATABASE_URI, SMALL),
        ("Superuser (no RLS), 40,000 chunks", settings.MIGRATION_DATABASE_URI, LARGE),
    ]
    output = [f"== {title} ==\n{await explain(uri, tenant)}\n" for title, uri, tenant in sections]
    path = ROOT / "results" / f"keyword-search-{label}.txt"
    path.write_text("\n".join(output), encoding="utf-8", newline="\n")
    for section in output:
        lines = section.splitlines()
        print(lines[0], next(line for line in lines if line.startswith("Execution Time")))
    print(f"Saved {path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("label", choices=["before", "after"])
    parser.add_argument("--reuse", action="store_true", help="keep the seeded database")
    args = parser.parse_args()
    if not args.reuse:
        create_migrated_database()
    asyncio.run(main(args.label, args.reuse))
