import asyncio
import math
import threading

from fastembed import TextEmbedding
from fastembed.rerank.cross_encoder import TextCrossEncoder

from app.config import Settings


class InferenceUnavailable(RuntimeError):
    pass


class Inference:
    """Lazy, process-local CPU models. Locks also bound concurrent inference."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self._embedding = None
        self._reranker = None
        self._embedding_lock = threading.Lock()
        self._rerank_lock = self._embedding_lock if settings.inference_low_memory else threading.Lock()
        # Limit simultaneous allocations and avoid retaining large ONNX arenas
        # on small instances. The model and candidate count stay the same.
        self._model_options = {"enable_cpu_mem_arena": False} if settings.inference_low_memory else {}
        self._batch_options = {"batch_size": 2} if settings.inference_low_memory else {}

    def _embed(self, texts: list[str], query: bool) -> list[list[float]]:
        with self._embedding_lock:
            if self._embedding is None:
                self._embedding = TextEmbedding(
                    model_name=self.settings.embedding_model,
                    cache_dir=self.settings.model_cache_dir,
                    threads=self.settings.inference_threads,
                    **self._model_options,
                )
            method = self._embedding.query_embed if query else self._embedding.passage_embed
            vectors = [v.tolist() for v in method(texts, **self._batch_options)]
        if len(vectors) != len(texts) or any(
            len(v) != 384 or not all(math.isfinite(x) for x in v) for v in vectors
        ):
            raise ValueError("Embedding model must produce 384 finite values per input")
        return vectors

    async def embed(self, texts: list[str], *, query: bool = False) -> list[list[float]]:
        try:
            return await asyncio.to_thread(self._embed, texts, query)
        except Exception as exc:
            raise InferenceUnavailable("Embedding model unavailable") from exc

    def _rerank(self, query: str, texts: list[str]) -> list[float]:
        with self._rerank_lock:
            if self._reranker is None:
                self._reranker = TextCrossEncoder(
                    model_name=self.settings.reranker_model,
                    cache_dir=self.settings.model_cache_dir,
                    threads=self.settings.inference_threads,
                    **self._model_options,
                )
            return [float(score) for score in self._reranker.rerank(query, texts, **self._batch_options)]

    async def rerank(self, query: str, texts: list[str]) -> list[float]:
        if not texts:
            return []
        try:
            return await asyncio.to_thread(self._rerank, query, texts)
        except Exception as exc:
            raise InferenceUnavailable("Reranker unavailable") from exc
