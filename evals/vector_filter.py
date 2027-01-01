"""
Shows how tenant filtering interacts with the HNSW index (takes about a minute):

    python -m evals.vector_filter      writes results/vector-tenant-filter.txt

A tenant with 2,500 chunks sits close to the query; one with 60 sits further
away. The index returns the nearest chunks of ANY tenant and filters afterwards,
so the small tenant can be left with nothing. "forced" rows disable the other
plans, because the planner's choice depends on table statistics.
"""

from tests.local_db import APP_PASSWORD, APP_ROLE, create_migrated_database, use_local_database

use_local_database("ai_engine_hnsw")  # before any app import

import asyncio  # noqa: E402
import os  # noqa: E402
import uuid  # noqa: E402

import asyncpg  # noqa: E402
import numpy as np  # noqa: E402

from evals.dataset import ROOT  # noqa: E402

LARGE, SMALL = uuid.UUID(int=1), uuid.UUID(int=2)
K = 15
QUERY = f"""
    SELECT id FROM document_chunks WHERE tenant_id = $1
    ORDER BY embedding <=> $2::text::vector LIMIT {K}
"""
FORCED = {"enable_seqscan": "off", "enable_bitmapscan": "off", "enable_sort": "off"}
VARIANTS: dict[str, dict[str, str]] = {
    "exact": {"enable_indexscan": "off"},
    "planner's choice": {},
    "forced, ef_search=40 (default)": FORCED,
    "forced, ef_search=200": {**FORCED, "hnsw.ef_search": "200"},
    "forced, iterative strict_order": {**FORCED, "hnsw.iterative_scan": "strict_order"},
    "forced, iterative relaxed_order": {**FORCED, "hnsw.iterative_scan": "relaxed_order"},
}

Vectors = np.ndarray[tuple[int, ...], np.dtype[np.float64]]


def literal(vector: Vectors) -> str:
    return "[" + ",".join(f"{x:.4f}" for x in vector) + "]"


async def connect(user: str, password: str) -> asyncpg.Connection:
    return await asyncpg.connect(
        host=os.environ["POSTGRES_SERVER"],
        port=int(os.environ["POSTGRES_PORT"]),
        database=os.environ["POSTGRES_DB"],
        user=user,
        password=password,
    )


async def seed(admin: asyncpg.Connection, topic: Vectors, rng: np.random.Generator) -> None:
    def around(center: Vectors, count: int) -> Vectors:
        noise = rng.normal(size=(count, 1536)) * 0.9 * np.linalg.norm(center) / np.sqrt(1536)
        return np.asarray(center + noise)

    elsewhere = topic * 0.5 + rng.normal(size=1536)
    await admin.execute("""
        INSERT INTO tenants (id, name, slug, is_active, plan_id, credit_balance,
                             created_at, updated_at)
        SELECT ('00000000-0000-0000-0000-' || lpad(g::text, 12, '0'))::uuid, 't', 't' || g, true,
               (SELECT id FROM plans), 0, now(), now() FROM generate_series(1, 2) g;
        INSERT INTO documents (id, title, file_path, file_type, file_size_bytes, status,
                               tenant_id, created_at, updated_at)
        SELECT id, 'd', 'd', 'text/plain', 1, 'completed', id, now(), now() FROM tenants;
        CREATE TEMP TABLE staged (n int, tenant uuid, embedding text);
        -- Building the index after loading is much faster than row by row.
        DROP INDEX ix_document_chunks_embedding_hnsw;
        SET maintenance_work_mem = '200MB';
    """)
    records = [(i, LARGE, literal(v)) for i, v in enumerate(around(topic, 2500))]
    records += [(i, SMALL, literal(v)) for i, v in enumerate(around(elsewhere, 60))]
    await admin.copy_records_to_table("staged", records=records)
    await admin.execute("""
        INSERT INTO document_chunks (id, chunk_index, content, embedding, document_id, tenant_id,
                                     created_at, updated_at)
        SELECT gen_random_uuid(), n, 'x', embedding::vector, tenant, tenant, now(), now()
        FROM staged;
        CREATE INDEX ix_document_chunks_embedding_hnsw ON document_chunks
            USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64);
        ANALYZE document_chunks;
    """)


async def main() -> None:
    rng = np.random.default_rng(7)
    topic = rng.normal(size=1536)
    admin = await connect("postgres", "postgres")
    await seed(admin, topic, rng)
    version = await admin.fetchval("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
    await admin.close()

    lines = [f"pgvector {version}, k = {K}, app role with row-level security", ""]
    app = await connect(APP_ROLE, APP_PASSWORD)
    for name, tenant in (("60 chunks", SMALL), ("2,500 chunks", LARGE)):
        lines += [f"Tenant with {name}", f"{'':34}{'rows':>5}{'recall':>8}{'ms':>8}  index"]
        exact: set[uuid.UUID] = set()
        for label, options in VARIANTS.items():
            async with app.transaction():
                for key, value in {"app.tenant_id": str(tenant), **options}.items():
                    await app.execute("SELECT set_config($1, $2, true)", key, value)
                found = {row["id"] for row in await app.fetch(QUERY, tenant, literal(topic))}
                explained = await app.fetch(f"EXPLAIN ANALYZE {QUERY}", tenant, literal(topic))
            exact = exact or found
            plan = [row[0] for row in explained]
            index = "hnsw" if any("embedding_hnsw" in line for line in plan) else "tenant/none"
            ms = float(plan[-1].split()[-2])
            recall = len(found & exact) / len(exact)
            lines.append(f"{label:34}{len(found):>5}{recall:>8.2f}{ms:>8.1f}  {index}")
        lines.append("")
    await app.close()

    path = ROOT / "results" / "vector-tenant-filter.txt"
    path.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    print("\n".join(lines))


if __name__ == "__main__":
    create_migrated_database()
    asyncio.run(main())
