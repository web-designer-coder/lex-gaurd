import os

from fastembed import TextEmbedding
from fastembed.rerank.cross_encoder import TextCrossEncoder

from app.config import Settings


if __name__ == "__main__":
    # Populate the image cache while build resources are available.
    cache = os.environ["MODEL_CACHE_DIR"]
    for loader, field in (
        (TextEmbedding, "embedding_model"),
        (TextCrossEncoder, "reranker_model"),
    ):
        loader(model_name=Settings.model_fields[field].default, cache_dir=cache, threads=1)
