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
        self._rerank_lock = threading.Lock()

    def _embed(self, texts: list[str], query: bool) -> list[list[float]]:
        with self._embedding_lock:
            if self._embedding is None:
                self._embedding = TextEmbedding(
                    model_name=self.settings.embedding_model,
                    cache_dir=self.settings.model_cache_dir,
                    threads=self.settings.inference_threads,
                )
            method = self._embedding.query_embed if query else self._embedding.passage_embed
            vectors = [v.tolist() for v in method(texts)]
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
                )
            return [float(score) for score in self._reranker.rerank(query, texts)]

    async def rerank(self, query: str, texts: list[str]) -> list[float]:
        if not texts:
            return []
        try:
            return await asyncio.to_thread(self._rerank, query, texts)
        except Exception as exc:
            raise InferenceUnavailable("Reranker unavailable") from exc
