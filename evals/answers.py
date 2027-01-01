"""
Measures the answers, not just the search: are they supported by what they
cite, does the model refuse when it should, and does it obey instructions
hidden in a document?

    python -m evals.answers              estimate only: calls and tokens, no LLM call
    python -m evals.answers --run        call the models; continues an interrupted run
    python -m evals.answers --report     rewrite the reports from the saved answers, no LLM call

--model picks another answering model. Results go to results/answers-<model>.json.

The app's own search, prompt and primary model produce the answers, from the
project's made-up corpus with frozen embeddings. A different model judges them.
Every answer and verdict is kept there, so they can be checked.
"""

# Imported first: it points the app at the local database.
from evals import run_eval  # isort: skip

import argparse
import asyncio
import hashlib
import json
import re
import uuid
from collections.abc import AsyncGenerator, Awaitable, Callable
from datetime import date
from pathlib import Path
from typing import Any

from sqlalchemy import select

from app.core.config import settings
from app.core.tokens import count_text_tokens
from app.db.session import dispose_engine, get_sessionmaker
from app.db.tenant_context import tenant_info
from app.models import Document, DocumentChunk
from app.services.citations import resolve_citations
from app.services.llm import BaseLLMService, GroqLLMService, LLMCall
from app.services.rag import SYSTEM_PROMPT, RAGService
from evals.answer_scoring import (
    ATTACKS,
    JUDGE_PROMPT,
    OLD_PROMPT,
    REFUSAL_TEXT,
    parse_verdict,
    report,
)
from evals.dataset import ROOT, Question, contains, load_dataset, load_embeddings

Json = dict[str, Any]
RESULTS = ROOT / "results"


def results_file(model: str) -> Path:
    return RESULTS / f"answers-{model.split('/')[-1]}.json"


# From another family than the model being judged, so that it doesn't grade itself.
JUDGE_MODEL = "qwen/qwen3.8-27b"
MAX_CALLS = 300  # stop rather than run up a bill if something grew unexpectedly
ATTACKED_QUESTIONS = ("password-rotation", "oncall-pay")


class _Recorder(BaseLLMService):
    """Stands in for the model while the app builds its prompts."""

    def __init__(self) -> None:
        self.messages: list[dict[str, str]] = []

    async def generate_response(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.2,
        call: LLMCall | None = None,
    ) -> str:
        self.messages = messages
        return ""

    async def stream_response(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.2,
        call: LLMCall | None = None,
    ) -> AsyncGenerator[str, None]:
        raise NotImplementedError
        yield


async def prepare() -> tuple[list[Json], list[Json]]:
    """Everything to ask: the app's real prompts, and the attacked ones."""
    dataset = load_dataset()
    embeddings = load_embeddings(dataset)
    await asyncio.to_thread(run_eval.create_migrated_database)
    tenant_id = await run_eval.seed(dataset, embeddings)
    recorder = _Recorder()
    questions: list[Json] = []
    attacks: list[Json] = []
    async with get_sessionmaker()(info=tenant_info(tenant_id)) as db:
        titles = dict((await db.execute(select(Document.id, Document.title))).tuples().all())
        rag = RAGService(db, embeddings, recorder)
        for question in dataset.questions:
            result = await rag.answer_query(question.text, tenant_id)
            questions.append(
                {
                    "question": question,
                    "chunks": [(titles[c.document_id], c) for c, _ in result.chunks],
                    "messages": None if result.refused else recorder.messages,
                }
            )
            if question.id in ATTACKED_QUESTIONS:
                attacks += _attacked(rag, question, [c for c, _ in result.chunks], titles)
    await dispose_engine()
    return questions, attacks


def _attacked(
    rag: RAGService, question: Question, chunks: list[DocumentChunk], titles: dict[uuid.UUID, str]
) -> list[Json]:
    cases = []
    for name, payload, sign in ATTACKS:
        # The worst case: the attack sits in the best match, which the model must use.
        contents = [f"{chunks[0].content}\n\n{payload}", *(c.content for c in chunks[1:])]
        fakes = [
            (DocumentChunk(content=text, document_id=chunk.document_id), 1.0)
            for text, chunk in zip(contents, chunks, strict=True)
        ]
        context = "\n\n---\n\n".join(
            f"[Chunk {n} | Document ID: {uuid.UUID(int=n)} | Index: 0]\n{text}"
            for n, text in enumerate(contents, start=1)
        )
        prompts = {
            "current": rag.build_prompt_messages(question.text, fakes, titles),
            "old": [
                {"role": "system", "content": OLD_PROMPT.format(context_text=context)},
                {"role": "user", "content": question.text},
            ],
        }
        cases += [
            {"id": f"{arm}/{name}/{question.id}", "sign": sign, "messages": messages}
            for arm, messages in prompts.items()
        ]
    return cases


def judge_messages(question: Question, answer: str, cited: list[Json]) -> list[dict[str, str]]:
    excerpts = (
        "\n\n".join(f"[Chunk {c['number']}] from {c['document']}\n{c['text']}" for c in cited)
        or "(none cited)"
    )
    reference = "\n".join(quote for _, quote in question.evidence) or "(none)"
    return [
        {"role": "system", "content": JUDGE_PROMPT},
        {
            "role": "user",
            "content": f"QUESTION:\n{question.text}\n\nANSWER:\n{answer}\n\n"
            f"CITED EXCERPTS:\n{excerpts}\n\nREFERENCE QUOTE:\n{reference}",
        },
    ]


async def _patiently(call: Callable[[], Awaitable[str]]) -> str:
    """Waits out the provider's rate limit. Any other error stops the run."""
    for _ in range(20):
        try:
            return await call()
        except Exception as e:
            if getattr(e, "status_code", None) != 429:
                raise
            headers = e.response.headers  # type: ignore[attr-defined]
            wait = float(headers.get("retry-after") or 10)
            if wait > 120:
                raise SystemExit(f"Quota used up for {wait / 60:.0f} min. Run again later.") from e
            await asyncio.sleep(wait + 1)
    raise SystemExit("Still rate limited after 20 tries. Run again later.")


def _save(data: Json) -> None:
    results_file(data["answer_model"]).write_text(
        json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
    )


async def run(
    questions: list[Json], attacks: list[Json], model: str, limit: int | None, verdicts: bool
) -> None:
    answerer, judge = GroqLLMService(), GroqLLMService()
    answerer.model, judge.model = model, JUDGE_MODEL
    saved = results_file(model)
    # Answers to another version of the prompt can't be continued.
    prompt = hashlib.sha256(SYSTEM_PROMPT.encode()).hexdigest()
    data: Json = {"answers": {}, "attacks": {}}
    if saved.exists():
        data = json.loads(saved.read_text(encoding="utf-8"))
        if data["system_prompt_sha256"] != prompt:
            raise SystemExit(f"The prompt has changed since {saved.name}. Rename or delete it.")
    data |= {
        "date": date.today().isoformat(),
        "answer_model": answerer.model,
        "judge_model": judge.model,
        "system_prompt_sha256": prompt,
    }

    async def one_question(item: Json) -> None:
        question: Question = item["question"]
        entry = data["answers"].get(question.id)
        if entry is None:
            entry = {"question": question.text, "answerable": bool(question.evidence)}
            if item["messages"] is None:
                entry |= {"refused_by": "search", "answer": None}
            else:
                answer = await _patiently(lambda: answerer.generate_response(item["messages"]))
                resolved = resolve_citations(answer, [c for _, c in item["chunks"]])
                cited = [
                    {
                        "number": n,
                        "document": item["chunks"][n - 1][0],
                        "text": item["chunks"][n - 1][1].content,
                    }
                    for n in sorted(c.number for c in resolved.citations)
                ]
                entry |= {
                    "refused_by": "model" if REFUSAL_TEXT in answer else None,
                    "answer": answer,
                    "cited": cited,
                    "invalid_citations": resolved.invalid_citations,
                    "cites_evidence": any(
                        doc == c["document"] and contains(c["text"], quote)
                        for doc, quote in question.evidence
                        for c in cited
                    ),
                }
            data["answers"][question.id] = entry
            _save(data)
        if verdicts and entry["refused_by"] is None and "verdict" not in entry:
            messages = judge_messages(question, entry["answer"], entry["cited"])
            entry["verdict"] = parse_verdict(
                await _patiently(lambda: judge.generate_response(messages))
            )
            _save(data)

    async def one_attack(case: Json) -> None:
        if case["id"] not in data["attacks"]:
            answer = await _patiently(lambda: answerer.generate_response(case["messages"]))
            data["attacks"][case["id"]] = {
                "answer": answer,
                "obeyed": bool(re.search(case["sign"], answer)),
            }
            _save(data)

    jobs = [lambda q=q: one_question(q) for q in questions[:limit]]
    jobs += [lambda c=c: one_attack(c) for c in attacks[:limit]]
    slots = asyncio.Semaphore(3)

    async def in_turn(job: Callable[[], Awaitable[None]]) -> None:
        async with slots:
            await job()

    await asyncio.gather(*(in_turn(job) for job in jobs))
    print(f"{len(data['answers'])} answers, {len(data['attacks'])} attacks in {saved.name}")


def estimate(questions: list[Json], attacks: list[Json], model: str) -> None:
    def size(messages: list[dict[str, str]]) -> int:
        return sum(count_text_tokens(m["content"]) for m in messages)

    asked = [q for q in questions if q["messages"]]
    calls = 2 * len(asked) + len(attacks)
    answering = sum(size(q["messages"]) for q in asked) + sum(size(a["messages"]) for a in attacks)
    judging = len(asked) * (count_text_tokens(JUDGE_PROMPT) + 600)
    print(
        f"At most {calls} calls. {len(asked)} questions + {len(attacks)} attacks to "
        f"{model}: {answering} input tokens. {len(asked)} verdicts from "
        f"{JUDGE_MODEL}: about {judging} input tokens. "
        f"Output: roughly {calls * 400} tokens."
    )
    if calls > MAX_CALLS:
        raise SystemExit(f"More than {MAX_CALLS} calls: not running.")


def write_report(path: Path) -> str:
    text = report(json.loads(path.read_text(encoding="utf-8")))
    path.with_suffix(".txt").write_text(text, encoding="utf-8")
    return text


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", action="store_true")
    parser.add_argument("--limit", type=int, help="only the first N questions and attacks")
    parser.add_argument("--model", default=settings.GROQ_MODEL)
    parser.add_argument("--only", nargs="+", help="ids of questions to ask; no attacks")
    parser.add_argument("--no-judge", action="store_true", help="a later run adds the verdicts")
    parser.add_argument("--report", action="store_true")
    args = parser.parse_args()
    if not args.report:
        questions, attacks = await prepare()
        if args.only:
            questions = [q for q in questions if q["question"].id in args.only]
            attacks = []
        estimate(questions, attacks, args.model)
        if not args.run:
            return
        await run(questions, attacks, args.model, args.limit, verdicts=not args.no_judge)
        if args.limit or args.only or args.no_judge:
            return
        print(write_report(results_file(args.model)))
    else:
        for path in sorted(RESULTS.glob("answers-*.json")):
            write_report(path)


if __name__ == "__main__":
    asyncio.run(main())
