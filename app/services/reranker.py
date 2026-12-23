"""
Optional second look at the top search results with a cross-encoder: a small
model that reads the question and a chunk together, which is more accurate than
comparing two separately computed embeddings, but much slower.

    uv sync --extra rerank
    uv run python -m app.services.reranker      # downloads the model (23 MB)

then set RERANK_ENABLED=true.
"""

import asyncio
import hashlib
import os
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from app.core.config import settings

# cross-encoder/ms-marco-MiniLM-L-6-v2, converted to ONNX with 8-bit weights.
# Pinned to a commit and checksums, so the model can't change unnoticed.
MODEL = "ms-marco-MiniLM-L-6-v2 (int8)"
_SOURCE = (
    "https://huggingface.co/Xenova/ms-marco-MiniLM-L-6-v2/resolve/"
    "a09144355adeed5f58c8ed011d209bf8ee5a1fec/"
)
_FILES = {
    "model.onnx": (
        "onnx/model_int8.onnx",
        "a13ec391ca99f49886694e12d3e800521f36d4267d7d448c34421c541a2baf50",
    ),
    "tokenizer.json": (
        "tokenizer.json",
        "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66",
    ),
}
_MAX_TOKENS = 512  # the model's limit; chunks are far shorter


class CrossEncoderReranker:
    def __init__(self, model_dir: Path) -> None:
        try:
            import numpy
            import onnxruntime
            from tokenizers import Padding, Tokenizer, Truncation
        except ImportError as e:
            raise RuntimeError("RERANK_ENABLED needs extra packages: uv sync --extra rerank") from e
        if not all((model_dir / name).is_file() for name in _FILES):
            raise RuntimeError(
                f"No reranking model in {model_dir}: run python -m app.services.reranker"
            )
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = settings.RERANK_THREADS
        self._session = onnxruntime.InferenceSession(
            str(model_dir / "model.onnx"), options, providers=["CPUExecutionProvider"]
        )
        self._tokenizer = Tokenizer.from_file(str(model_dir / "tokenizer.json")).compile()
        self._encoding: dict[str, Any] = {
            "padding": Padding(pad_id=0),
            "truncation": Truncation(_MAX_TOKENS, strategy="only_second"),
        }
        self._numpy = numpy
        # One at a time: parallel runs would only compete for the same cores.
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="rerank")

    async def scores(self, query: str, texts: list[str]) -> list[float]:
        """Relevance of each text to the query. Only their order means anything."""
        if not texts:
            return []
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self._executor, self._run, query, texts)

    def _run(self, query: str, texts: list[str]) -> list[float]:
        encoded = self._tokenizer.encode_batch([(query, text) for text in texts], **self._encoding)
        columns = {
            "input_ids": [e.ids for e in encoded],
            "attention_mask": [e.attention_mask for e in encoded],
            "token_type_ids": [e.type_ids for e in encoded],
        }
        inputs = {k: self._numpy.array(v, dtype=self._numpy.int64) for k, v in columns.items()}
        logits = self._session.run(None, inputs)[0]
        return [float(row[0]) for row in logits]


_reranker: CrossEncoderReranker | None = None


def get_reranker() -> CrossEncoderReranker | None:
    """The process-wide reranker, or None when it is switched off."""
    global _reranker
    if not settings.RERANK_ENABLED:
        return None
    if _reranker is None:
        _reranker = CrossEncoderReranker(Path(settings.RERANK_MODEL_DIR))
    return _reranker


def download(model_dir: Path) -> None:
    model_dir.mkdir(parents=True, exist_ok=True)
    for name, (source, checksum) in _FILES.items():
        target = model_dir / name
        if target.is_file() and hashlib.sha256(target.read_bytes()).hexdigest() == checksum:
            print(f"{target} is up to date")
            continue
        with urllib.request.urlopen(_SOURCE + source, timeout=60) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != checksum:
            raise RuntimeError(f"{name}: the download does not match the expected checksum")
        temporary = target.with_suffix(".tmp")
        temporary.write_bytes(data)
        os.replace(temporary, target)
        print(f"Saved {target}")


if __name__ == "__main__":
    download(Path(settings.RERANK_MODEL_DIR))
